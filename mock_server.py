"""Fake back end for building and testing the UI without a model or API key.

It speaks the same event contract as the real server will (see
web/src/contract.ts). Each message picks a scripted scenario:

    /scenario tools        unknown text runs `basic`

Run it:
    .venv/bin/uvicorn mock_server:app --port 8000 --reload     (from the repo root)
"""

import asyncio
import contextlib
import json
import logging
import random
import shutil
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from modules import LocalTools, ModelConfig, Agent
from modules.sessions import SessionStore
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
from modules.settings import load_settings
from modules.origins import origin_allowed
from modules.paths import confined
from modules.model_status import READY, UNREACHABLE, classify_health, health_url, probe
from modules.accounts import Accounts, User
from modules.ratelimit import LoginLimiter
from modules.auth import Auth, RedactLinkTokens, router as auth_router
from modules.userspace import UserSpace, migrate_legacy
from modules.file_tools import FileTools
from modules.jobs import JobTools, SandboxFiles, new_job_id
from modules.job_records import JobRecords
from types import SimpleNamespace
from modules.handoff import RESEARCH_PROMPT, begin_mixed, split_request as parse_split, start_checked

SETTINGS = load_settings()

ROOT = Path(__file__).parent
WORKSPACE = SETTINGS.workspace_dir
MEMORY_FILE = SETTINGS.data_dir / "memory.md"  # before accounts; moved to the first admin (userspace.py)
PLUGINS_DIR = ROOT / "plugins"
DIST_DIR = ROOT / "web" / "dist"

# Accounts (project 2): every socket, operation and plugin file needs a session.
# Each person's memory, chats and files live in their own UserSpace.
ACCOUNTS = Accounts(SETTINGS.data_dir / "axol.db")
LIMITER = LoginLimiter()
# Project 3: each turn is a job, with a record, limits, and its file tools in a sandbox.
JOBS = JobRecords(SETTINGS.data_dir / "axol.db")
JOB_SECONDS = 600
JOB_TOOL_CALLS = 50
AUTH = Auth(ACCOUNTS, LIMITER, SETTINGS.allowed_origins)
logging.getLogger("uvicorn.access").addFilter(RedactLinkTokens())  # no invite tokens in the log


def space_for(user: User) -> UserSpace:
    return UserSpace(SETTINGS.data_dir, WORKSPACE, user.id)


def on_new_user(user: User, first_admin: bool) -> None:
    space = space_for(user)
    space.ensure()
    if first_admin:
        moved = migrate_legacy(SETTINGS.data_dir, WORKSPACE, space)
        if moved:
            print(f"  [accounts] moved the earlier single-user data to {user.username}: {', '.join(moved)}")

WORKSPACE.mkdir(exist_ok=True, parents=True)

LLAMA_MODEL = "bonsai-2:27b"  # the model served by llama.cpp at SETTINGS.llama_url
MODELS: dict[str, ModelConfig] = {
    LLAMA_MODEL: ModelConfig(host=SETTINGS.llama_url, model=LLAMA_MODEL),
}
if SETTINGS.ollama_url:
    MODELS["qwen3.5:4b"] = ModelConfig(host=SETTINGS.ollama_url, api_key="ollama", model="qwen3.5:4b")
    MODELS["qwen3.5:2b"] = ModelConfig(host=SETTINGS.ollama_url, api_key="ollama", model="qwen3.5:2b")

SYSTEM_PROMPT = """You are a helpful personal assistant running inside a \
custom harness named Axol. Be concise.

The user's workspace folder holds their personal files: notes, todo lists, \
ideas. You have tools to list, read and write those files. Never claim you \
lack access to user's files or tasks - use your tools to look.

Here is what you remember about the user from previous sessions:
{memory}

Memory management:
- When you learn a new, potentially useful and lasting fact about the user, \
check the existing memory above first.
- Save the fact using save_memory only if it is not already present.
- Do not save duplicate or redundant information.
- If a new fact updates or corrects an existing fact, update the memory \
rather than creating a duplicate.
- Prefer concise, standalone facts that will be useful in future sessions.
- Do not save temporary information, assumptions, or information that \
has no long-term value.
"""


def build_agent() -> Agent:
    # One agent for everyone, but nothing per-person lives in it: each turn passes
    # that person's tools and model (run_turn). The local_tools here are only the
    # agent's fallback, pointed at an empty folder so they can't reach anyone's data.
    nobody = SETTINGS.data_dir / "users" / "_none"
    return Agent(
        local_tools=LocalTools(workspace=nobody, memory_file=nobody / "memory.md"),
        models=MODELS,
        model_name=LLAMA_MODEL,
        messages=[],
    )

# Every connected browser, so a change in the model's readiness reaches all of them.
CLIENTS: set["Turn"] = set()


def model_status_event() -> dict:
    return {"type": "model_status", "model": LLAMA_MODEL, "state": app.state.model_state}


async def watch_model(interval: float = 2.0) -> None:
    """Ask llama.cpp's /health every few seconds; tell the browsers when it changes."""
    url = health_url(SETTINGS.llama_url)
    while True:
        state = classify_health(await probe(url))
        if state != app.state.model_state:
            print(f"  [model] {LLAMA_MODEL}: {app.state.model_state} -> {state}")
            app.state.model_state = state
            for t in list(CLIENTS):
                with contextlib.suppress(Exception):
                    await t.send(model_status_event())
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.exit_stack = AsyncExitStack()
    if interrupted := JOBS.interrupt_running():
        print(f"  [jobs] {interrupted} job(s) were still running at the last stop: marked interrupted")
    if SETTINGS.jobs == "local":
        print("  [jobs] local mode: tools run without a sandbox (AXOL_JOBS=local, for development)")
    await app.state.exit_stack.__aenter__()
    # In scenario mode (UI tests) there's no model to wait for: it counts as ready.
    app.state.model_state = READY if SETTINGS.scenarios else UNREACHABLE
    watcher = asyncio.create_task(asyncio.sleep(0) if SETTINGS.scenarios else watch_model())
    try:
        app.state.agent = build_agent()
        app.state.local_tools = app.state.agent.local_tools
        token = ACCOUNTS.setup_token()  # None once anyone has an account
        if token:
            print(f"  [accounts] no accounts yet. Create the first admin (link works once, for 24 h):")
            print(f"  [accounts] setup link: {SETTINGS.public_url}/?setup={token}")
        yield
    finally:
        watcher.cancel()
        if hasattr(app.state, "exit_stack"):
            await app.state.exit_stack.__aexit__(None, None, None)

app = FastAPI(lifespan=lifespan)


class Turn:
    """Per-connection state: the running scenario and approvals it waits on."""

    def __init__(self, ws: WebSocket, user: User, token: str, model_name: str):
        self.ws = ws
        self.user = user
        self.token = token  # re-checked on every message: a revoked session stops at once
        self.space = space_for(user)
        self.model_name = model_name  # this connection's (conversation's) model, not everyone's
        self.task: asyncio.Task | None = None
        self.approvals: dict[str, asyncio.Future[bool]] = {}
        self.handoffs: dict[str, asyncio.Future[str | None]] = {}
        self.plugin_errors: list[dict] = []
        self.loaded: set[str] = set()  # plugins this browser has been told to load

    async def load_plugin(self, name: str) -> None:
        if name not in available_plugins():
            raise KeyError(f"no plugin '{name}' in plugins/")
        self.loaded.add(name)
        await self.send({"type": "plugin_loaded", "name": name, "ui_url": f"/plugins/{name}/ui.js"})

    async def unload_plugin(self, name: str) -> None:
        self.loaded.discard(name)
        await self.send({"type": "plugin_unloaded", "name": name})

    async def send(self, event: dict) -> None:
        await self.ws.send_text(json.dumps(event))

    async def send_raw(self, frame: str) -> None:
        await self.ws.send_text(frame)

    async def stream(self, kind: str, text: str, chunk: int = 4, delay: float = 0.02) -> None:
        """Send `text` as many small deltas, like a model streaming tokens."""
        for i in range(0, len(text), chunk):
            await self.send({"type": kind, "text": text[i : i + chunk]})
            await asyncio.sleep(delay)

    async def ask(self, call_id: str, tool: str, args: dict, reason: str) -> bool:
        """Send approval_request and wait for the user's answer.

        The contract doesn't say how an approval relates to its tool_call, so
        we reuse the tool call's id: that lets the UI mark the right card as
        "waiting for approval". (Worth making explicit in the contract.)
        """
        future = asyncio.get_running_loop().create_future()
        self.approvals[call_id] = future
        await self.send({"type": "approval_request", "id": call_id, "tool": tool, "args": args, "reason": reason})
        try:
            return await future
        finally:
            self.approvals.pop(call_id, None)

    async def ask_handoff(self, handoff_id: str, text: str) -> str | None:
        """Show the Send card and wait for Send (the edited text) or Cancel (None)."""
        future = asyncio.get_running_loop().create_future()
        self.handoffs[handoff_id] = future
        await self.send({"type": "handoff", "id": handoff_id, "text": text})
        try:
            return await future
        finally:
            self.handoffs.pop(handoff_id, None)

# ---------------------------------------------------------------------------
# Scenarios. Each one is just a sequence of contract events with delays.
# ---------------------------------------------------------------------------

BASIC_ANSWER = """## A streamed answer

This is the **basic** scenario. Text arrives in small deltas and is
rendered as markdown as it streams.

- a list item
- another one, with `inline code`
- and a [link](https://example.com)

| model | where | cost |
|---|---|---|
| qwen3.5:4b | local (ollama) | free |
| deepseek-chat | cloud | cheap |

```python
def run_agent(message: str) -> str:
    messages.append({"role": "user", "content": message})
    while True:
        reply = model(messages, tools=TOOLS)
        if not reply.tool_calls:
            return reply.content
```

Try `/scenario tools`, `approval`, `error`, `long`, `xss`, `malformed`,
`cancel`, `plugin`, `unplug`, `plugin_crash` or `plugin_healthy`.
"""


async def basic(t: Turn, _: str) -> None:
    await t.stream("thinking", "The user said something. I'll answer with a bit of every markdown feature.", chunk=6)
    await asyncio.sleep(0.2)
    await t.stream("text", BASIC_ANSWER)
    await t.send({"type": "done", "usage": {"input_tokens": 812, "output_tokens": 164,
                                             "context_tokens": 976, "context_window": 8192}})


async def tools(t: Turn, _: str) -> None:
    await t.stream("thinking", "I should look at the workspace first, then read the notes file.", chunk=6)
    await t.send({"type": "tool_call", "id": "call_1", "name": "list_files", "args": {}})
    await asyncio.sleep(0.6)
    await t.send(
        {"type": "tool_result", "id": "call_1", "name": "list_files", "result": "notes.md\ntodo.txt", "is_error": False}
    )
    await t.send({"type": "tool_call", "id": "call_2", "name": "read_file", "args": {"filename": "secret.txt"}})
    await asyncio.sleep(0.6)
    await t.send(
        {"type": "tool_result", "id": "call_2", "name": "read_file", "result": "error: no secret.txt", "is_error": True}
    )
    await t.stream("text", "I found `notes.md` and `todo.txt`, but there is no `secret.txt`.")
    await t.send({"type": "done", "usage": {"input_tokens": 1430, "output_tokens": 61}})


async def approval(t: Turn, _: str) -> None:
    await t.stream("thinking", "Writing a file changes the user's workspace, so I need permission.", chunk=6)
    args = {"filename": "todo.txt", "content": "- buy milk\n- learn harnesses\n"}
    # Same order the real server should use: the card appears, then the question.
    await t.send({"type": "tool_call", "id": "call_w", "name": "write_file", "args": args})
    if await t.ask("call_w", "write_file", args, "Writes to todo.txt in your workspace."):
        await asyncio.sleep(0.3)
        await t.send({"type": "tool_result", "id": "call_w", "name": "write_file", "result": "wrote todo.txt", "is_error": False})
        await t.stream("text", "Done. I wrote `todo.txt`.")
    else:
        await t.send(
            {"type": "tool_result", "id": "call_w", "name": "write_file", "result": "user denied this action", "is_error": True}
        )
        await t.stream("text", "Okay, denied. I did not write the file.")
    await t.send({"type": "done"})


async def error(t: Turn, _: str) -> None:
    await t.stream("text", "Let me check that for you. The answer is")
    await asyncio.sleep(0.3)
    await t.send({"type": "error", "message": "model API returned HTTP 500 (simulated)"})


WORDS = "agent loop tool call stream token model memory harness context prompt result plugin slot event socket".split()


async def long(t: Turn, _: str) -> None:
    rng = random.Random(42)
    paragraphs = []
    for p in range(40):
        words = " ".join(rng.choice(WORDS) for _ in range(50))
        paragraphs.append(f"**{p + 1}.** {words.capitalize()}.")
    await t.stream("text", "# A long answer\n\n" + "\n\n".join(paragraphs), chunk=12, delay=0.002)
    await t.send({"type": "done", "usage": {"input_tokens": 300, "output_tokens": 2600}})


XSS = """Here are some payloads; none of them should run.

<script>window.__harnessXss = "script"</script>

<img src=x onerror="window.__harnessXss='img'">

[click me](javascript:window.__harnessXss='link')

<a href="javascript:window.__harnessXss='a'">raw anchor</a>

![tracking pixel](https://example.com/pixel.png?q=secret)
"""


async def xss(t: Turn, _: str) -> None:
    await t.stream("text", XSS, chunk=16)
    payload = "<img src=x onerror=\"window.__harnessXss='tool'\"><script>window.__harnessXss='tool'</script>"
    await t.send({"type": "tool_call", "id": "call_x", "name": "read_file", "args": {"filename": payload}})
    await t.send({"type": "tool_result", "id": "call_x", "name": "read_file", "result": payload, "is_error": False})
    await t.send({"type": "done"})


async def malformed(t: Turn, _: str) -> None:
    await t.send({"type": "no_such_event", "text": "?"})  # unknown type
    await t.send({"type": "text"})  # missing field
    await t.send({"type": "tool_result", "id": 7, "name": "x"})  # wrong types, missing fields
    await t.send_raw("{this is not json")
    await t.send_raw("[1, 2, 3]")
    await t.send_raw("null")
    await t.send({"type": "status", "state": "sleeping"})  # value not in the enum
    await t.stream("text", "Seven bad frames went by. The UI should still be standing.")
    await t.send({"type": "done"})


async def cancel(t: Turn, _: str) -> None:
    # Slow, endless-feeling stream; the cancel handler cancels this task.
    for i in range(1, 600):
        await t.send({"type": "text", "text": f"chunk {i}. "})
        await asyncio.sleep(0.05)
    await t.send({"type": "done"})


async def plugin(t: Turn, _: str) -> None:
    await t.load_plugin("example-tab")
    await t.stream("text", "Loaded the **example-tab** plugin. Look for a new sidebar tab and header button. "
                   "`/scenario unplug` removes it again.")
    await t.send({"type": "done"})


async def unplug(t: Turn, _: str) -> None:
    await t.unload_plugin("example-tab")
    await t.stream("text", "Unloaded **example-tab**.")
    await t.send({"type": "done"})


async def plugin_crash(t: Turn, _: str) -> None:
    await t.load_plugin("crash-tab")
    await t.stream("text", "Loaded **crash-tab**: open its sidebar tab, it throws while rendering. "
                   "The rest of the UI should keep working. Compare with `/scenario plugin_healthy`.")
    await t.send({"type": "done"})


async def plugin_healthy(t: Turn, _: str) -> None:
    await t.load_plugin("healthy-tab")
    await t.stream("text", "Loaded **healthy-tab**: same shape as crash-tab (a sidebar tab + a header entry), "
                   "but its tab works. Use the **💥 break tab** button in the header to crash it on purpose, "
                   "then **🔧 fix tab** and *retry* to bring it back. Unload plugins from the **Plugins** tab.")
    await t.send({"type": "done"})


async def handoff(t: Turn, _: str) -> None:
    await t.stream("text", "I found this on the web.")
    sent = await t.ask_handoff("h1", "Example Domain. This domain is for use in examples.")
    if sent is None:
        await t.stream("text", "Cancelled. Nothing was written.")
    else:
        await t.stream("text", "Sent.")
    await t.send({"type": "done"})


SCENARIOS = {
    f.__name__: f
    for f in (basic, tools, approval, error, long, xss, malformed, cancel, plugin, unplug, plugin_crash, plugin_healthy, handoff)
}


def pick_scenario(text: str):
    if text.startswith("/scenario"):
        name = text.removeprefix("/scenario").strip()
        return SCENARIOS.get(name, basic)
    return basic


async def run_research_only(t: Turn, research_task: str, conversation_id: str) -> None:
    """A web-only turn: one research job, no Send card."""
    job = new_job_id()
    tools = None
    try:
        files = SandboxFiles(SETTINGS.launcher_socket, job, t.user.id, profile="internet")
        tools = JobTools(t.space.memory(source=f"chat {conversation_id}"), files)
        start_checked(
            SimpleNamespace(tools=set(tools.tool_registry())),
            lambda: JOBS.start(job, t.user.id, conversation_id, "internet"),
        )
        history = [{"role": "system", "content": RESEARCH_PROMPT}]
        turn = app.state.agent.run_agent(
            research_task, history, model_name=t.model_name, tools=tools, max_tool_calls=JOB_TOOL_CALLS)
        async with asyncio.timeout(JOB_SECONDS), contextlib.aclosing(turn) as events:
            async for event in events:
                await t.send(event)
        await t.send({"type": "done"})
    finally:
        if tools is not None:
            with contextlib.suppress(Exception):
                await tools.aclose()
        if JOBS.get(job):
            JOBS.finish(job, "done", tool_calls=tools.tool_calls if tools else 0, error="")


async def run_mixed(t: Turn, halves: dict, conversation_id: str) -> None:
    """Research first. The files job waits for Send."""
    files_job = None
    handoff, research_job = begin_mixed(halves["research"], halves["files"])
    job = new_job_id()
    tools = None
    answer = ""
    try:
        files = SandboxFiles(SETTINGS.launcher_socket, job, t.user.id, profile="internet")
        tools = JobTools(t.space.memory(source=f"chat {conversation_id}"), files)
        start_checked(
            SimpleNamespace(tools=set(tools.tool_registry())),
            lambda: JOBS.start(job, t.user.id, conversation_id, "internet"),
        )
        history = [research_job.messages[0]]
        turn = app.state.agent.run_agent(
            halves["research"], history, model_name=t.model_name, tools=tools, max_tool_calls=JOB_TOOL_CALLS)
        async with asyncio.timeout(JOB_SECONDS), contextlib.aclosing(turn) as events:
            async for event in events:
                if event.get("type") == "text":
                    answer += event["text"]
                await t.send(event)
        card = handoff.research_done(answer)
        sent = await t.ask_handoff(job, card["text"])
        if sent is None:
            handoff.cancel()
            await t.send({"type": "text", "text": "Cancelled. Nothing was written."})
            await t.send({"type": "done"})
            return
        files_job = handoff.send(sent)
    finally:
        if tools is not None:
            with contextlib.suppress(Exception):
                await tools.aclose()
        if JOBS.get(job):
            JOBS.finish(job, "done", tool_calls=tools.tool_calls if tools else 0, error="")

    if files_job is None:
        return

    job = new_job_id()
    tools = None
    try:
        files = (SandboxFiles(SETTINGS.launcher_socket, job, t.user.id) if SETTINGS.jobs == "sandbox"
                 else FileTools(t.space.workspace))
        tools = JobTools(t.space.memory(source=f"chat {conversation_id}"), files, allow_memory=False)
        start_checked(
            SimpleNamespace(tools=set(tools.tool_registry())),
            lambda: JOBS.start(job, t.user.id, conversation_id, "files"),
        )
        history = [files_job.messages[0]]
        turn = app.state.agent.run_agent(
            files_job.messages[1]["content"], history, model_name=t.model_name,
            tools=tools, max_tool_calls=JOB_TOOL_CALLS)
        async with asyncio.timeout(JOB_SECONDS), contextlib.aclosing(turn) as events:
            async for event in events:
                await t.send(event)
        await t.send({"type": "done"})
    finally:
        if tools is not None:
            with contextlib.suppress(Exception):
                await tools.aclose()
        if JOBS.get(job):
            JOBS.finish(job, "done", tool_calls=tools.tool_calls if tools else 0, error="")


async def run_turn(t: Turn, text: str, conversation_id: str | None = None) -> None:
    """Run an agent turn and forward its events to the frontend.

    With a conversation_id, the model sees only that conversation's history
    (from sessions/<id>.jsonl) and what the turn adds is appended to it, even
    if the turn is cancelled or fails part-way.

    Each turn is a job (project 3): it gets a record, a limit of JOB_TOOL_CALLS tool
    calls and JOB_SECONDS of time, and file tools that run in a sandbox (AXOL_JOBS=sandbox)
    or in this process (AXOL_JOBS=local). Memory stays here either way.
    """
    await t.send({"type": "status", "state": "running"})
    if SETTINGS.scenarios and text.startswith("/scenario"):
        # End-to-end UI tests (AXOL_SCENARIOS=1): a scripted turn, no model.
        try:
            await pick_scenario(text)(t, text)
        except asyncio.CancelledError:
            with contextlib.suppress(Exception):
                await t.send({"type": "done"})
        finally:
            with contextlib.suppress(Exception):
                await t.send({"type": "status", "state": "idle"})
        return
    history: list[dict] | None = None
    logged = 0
    sessions = t.space.sessions  # this person's chats only, whatever id the browser sends
    job = new_job_id()
    tools: JobTools | None = None
    state, error = "failed", ""
    try:
        agent = app.state.agent
        if conversation_id is None or not sessions.valid(conversation_id):
            raise ValueError(f"invalid conversation id {conversation_id!r}")
        try:
            raw = await agent.split_request(text, t.model_name)
            halves = parse_split(raw)
        except Exception:
            halves = None
        if halves is not None and "research" in halves and "files" in halves:
            await run_mixed(t, halves, conversation_id)
            await t.send({"type": "status", "state": "idle"})
            return
        if halves is not None and "research" in halves:
            await run_research_only(t, halves["research"], conversation_id)
            await t.send({"type": "status", "state": "idle"})
            return
        files = (SandboxFiles(SETTINGS.launcher_socket, job, t.user.id) if SETTINGS.jobs == "sandbox"
                 else FileTools(t.space.workspace))
        tools = JobTools(t.space.memory(source=f"chat {conversation_id}"), files)
        start_checked(
            SimpleNamespace(tools=set(tools.tool_registry())),
            lambda: JOBS.start(job, t.user.id, conversation_id, "files"),
        )
        # Fresh system prompt each turn, so memory saved in any chat reaches every chat.
        system = {"role": "system", "content": SYSTEM_PROMPT.format(memory=tools.memory.load_memory())}
        history = [system, *sessions.load(conversation_id)]
        logged = len(history)
        state = "done"
        turn = agent.run_agent(text, history, model_name=t.model_name, tools=tools, max_tool_calls=JOB_TOOL_CALLS)
        # Closed on the way out, even when Stop lands while an event is being sent, so its
        # tools are stopped and every call answered before the finally below saves the turn.
        async with asyncio.timeout(JOB_SECONDS), contextlib.aclosing(turn) as events:
            async for event in events:
                if event.get("type") == "error":
                    state, error = ("stopped" if event["message"].startswith("stopped:") else "failed"), event["message"]
                await t.send(event)
    except TimeoutError:
        state, error = "stopped", "stopped: this job reached its time limit of 10 minutes"
        with contextlib.suppress(Exception):
            await t.send({"type": "error", "message": error})
    except asyncio.CancelledError:
        state, error = "stopped", "cancelled"
        with contextlib.suppress(Exception):
            await t.send({"type": "done"})
    except Exception as e:
        state, error = "failed", f"Agent error: {e!r}"
        with contextlib.suppress(Exception):
            await t.send({"type": "error", "message": error})
    finally:
        if tools is not None:
            with contextlib.suppress(Exception):
                await tools.aclose()
        if JOBS.get(job):
            JOBS.finish(job, state, tool_calls=tools.tool_calls if tools else 0, error=error)
        if history is not None and conversation_id is not None:
            try:
                sessions.append(conversation_id, history[logged:])
            except Exception as e:
                print(f"  [sessions] could not save {conversation_id}: {e!r}")
        with contextlib.suppress(Exception):
            await t.send({"type": "status", "state": "idle"})


# ---------------------------------------------------------------------------
# Operations: request/response calls from the UI (call_operation).
# ---------------------------------------------------------------------------

def workspace_snapshot(root: Path) -> list[str]:
    return sorted(
        str(p.relative_to(root))
        for p in root.rglob("*")
        if p.is_file()
    )

def available_plugins() -> list[str]:
    """Every plugins/<name>/ui.js. Folders starting with _ or . are scratch space."""
    return sorted(p.parent.name for p in PLUGINS_DIR.glob("*/ui.js") if not p.parent.name.startswith(("_", ".")))


# Who may call each operation. The check runs here, once, before the operation:
# the UI hiding a button is only cosmetic. Anything not listed doesn't exist.
OPERATION_ROLES = {
    "memory.read": "user",
    "tools.list": "user",
    "workspace.list": "user",
    "workspace.read": "user",
    "plugins.list": "user",
    "plugins.load": "user",
    "plugins.unload": "user",
    "plugins.approve": "admin",
    "plugins.unapprove": "admin",
    "sessions.delete": "user",
    "people.list": "admin",
    "people.invite": "admin",
    "people.reset": "admin",
    "people.disable": "admin",
    "people.enable": "admin",
    "people.delete": "admin",
    "people.role": "admin",
    "debug.fail": "admin",
    "debug.plugin_errors": "admin",
    "debug.echo": "admin",
}


async def operation(t: Turn, name: str, args: dict):
    needed = OPERATION_ROLES.get(name)
    if needed is None:
        raise KeyError(f"unknown operation '{name}'")
    if needed == "admin" and t.user.role != "admin":
        raise PermissionError("forbidden: only admins can do that")

    if name == "memory.read":
        return t.space.tools().load_memory()

    if name == "tools.list":
        return app.state.agent.all_tool_schemas(t.space.tools())

    if name == "workspace.list":
        return workspace_snapshot(t.space.workspace)

    if name == "workspace.read":
        path = confined(t.space.workspace, str(args.get("path", "")))
        if not path.exists() or not path.is_file():
            return None
        return path.read_text()
    
    if name == "plugins.list":
        # Users see the approved plugins; admins see all of them, marked.
        approved = ACCOUNTS.approved_plugins()
        return [
            {"name": n, "ui_url": f"/plugins/{n}/ui.js", "loaded": n in t.loaded, "approved": n in approved}
            for n in available_plugins()
            if t.user.role == "admin" or n in approved
        ]

    if name == "plugins.load":
        plugin = str(args.get("name"))
        if t.user.role != "admin" and plugin not in ACCOUNTS.approved_plugins():
            raise PermissionError(f"'{plugin}' isn't approved: ask an admin")
        await t.load_plugin(plugin)
        return True

    if name in ("plugins.approve", "plugins.unapprove"):
        plugin = str(args.get("name"))
        if plugin not in available_plugins():
            raise KeyError(f"no plugin '{plugin}' in plugins/")
        (ACCOUNTS.approve_plugin if name == "plugins.approve" else ACCOUNTS.unapprove_plugin)(plugin)
        return True

    if name == "plugins.unload":
        await t.unload_plugin(str(args.get("name")))
        return True

    if name == "sessions.delete":
        return t.space.sessions.delete(str(args.get("id", "")))

    if name.startswith("people."):
        return await people_operation(t, name, args)

    if name == "debug.fail":
        raise RuntimeError("this operation always fails (on purpose)")

    if name == "debug.plugin_errors":
        return t.plugin_errors

    if name == "debug.echo":
        return args

    raise KeyError(f"unknown operation '{name}'")

# ---------------------------------------------------------------------------
# People (admins only, checked in operation())
# ---------------------------------------------------------------------------


async def disconnect_user(user_id: str) -> None:
    """Close every open tab of this person right away (code 4401 = logged out)."""
    for other in [c for c in CLIENTS if c.user.id == user_id]:
        if other.task and not other.task.done():
            other.task.cancel()
        with contextlib.suppress(Exception):
            await other.ws.close(code=4401)
        CLIENTS.discard(other)


def link_for(t: Turn, kind: str, token: str) -> str:
    # The admin's own address (they pass the link on); the public URL if unknown.
    base = t.ws.headers.get("origin") or SETTINGS.public_url
    return f"{base.rstrip('/')}/?{kind}={token}"


def known_user(args: dict) -> User:
    user = ACCOUNTS.get(str(args.get("id", "")))
    if user is None:
        raise ValueError("no such person")
    return user


async def people_operation(t: Turn, name: str, args: dict):
    if name == "people.list":
        online = {c.user.id for c in CLIENTS}
        return [p | {"online": p["id"] in online, "you": p["id"] == t.user.id} for p in ACCOUNTS.list_users()]

    if name == "people.invite":
        role = str(args.get("role", "user"))
        user = ACCOUNTS.create_user(str(args.get("username", "")), None, role)
        print(f"  [accounts] {t.user.username} invited {user.username} ({role})")
        return {"username": user.username, "link": link_for(t, "invite", ACCOUNTS.create_invite(user.id, "join"))}

    user = known_user(args)
    if name == "people.reset":
        purpose = "reset" if next(p for p in ACCOUNTS.list_users() if p["id"] == user.id)["active"] else "join"
        return {"username": user.username, "link": link_for(t, "invite", ACCOUNTS.create_invite(user.id, purpose))}

    if name == "people.disable":
        ACCOUNTS.set_disabled(user.id, True)  # ends their sessions
        await disconnect_user(user.id)
        print(f"  [accounts] {t.user.username} disabled {user.username}")
        return True

    if name == "people.enable":
        ACCOUNTS.set_disabled(user.id, False)
        return True

    if name == "people.role":
        ACCOUNTS.set_role(user.id, str(args.get("role", "")))
        print(f"  [accounts] {t.user.username} made {user.username} {args.get('role')}")
        return True

    if name == "people.delete":
        ACCOUNTS.delete_user(user.id)  # refuses the last admin before anything else happens
        await disconnect_user(user.id)
        space = space_for(user)
        shutil.rmtree(space.root, ignore_errors=True)
        shutil.rmtree(space.workspace, ignore_errors=True)
        print(f"  [accounts] {t.user.username} deleted {user.username} and their data")
        return True

    raise KeyError(f"unknown operation '{name}'")


# ---------------------------------------------------------------------------
# The socket
# ---------------------------------------------------------------------------


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    # Refuse web pages from other sites before accepting (modules/origins.py).
    origin = ws.headers.get("origin")
    if not origin_allowed(origin, SETTINGS.allowed_origins):
        print(f"  [ws] refused connection from origin {origin!r}")
        await ws.close(code=1008)  # policy violation
        return
    # And refuse anyone without a session (modules/auth.py).
    user = AUTH.current_user(ws)
    if user is None:
        await ws.close(code=1008)
        return
    await ws.accept()

    t = Turn(ws, user, AUTH.token(ws), app.state.agent.model_name)
    t.space.ensure()
    await ws.send_json({
        "type": "model_list",
        "models": [
            {"name": name, "label": cfg.model}
            for name, cfg in app.state.agent.models.items()
        ],
        "selected": t.model_name,
    })
    await t.send(model_status_event())
    CLIENTS.add(t)
    try:
        while True:
            try:
                msg = json.loads(await ws.receive_text())
            except json.JSONDecodeError:
                continue
            kind = msg.get("type") if isinstance(msg, dict) else None
            current = ACCOUNTS.session_user(t.token)
            if current is None:  # logged out, expired or disabled meanwhile
                await ws.close(code=4401)
                break
            t.user = current  # a role change counts from the next message

            if kind == "user_message":
                if t.task and not t.task.done():
                    continue  # one turn at a time; the UI disables input anyway
                cid = msg.get("conversation_id")
                t.task = asyncio.create_task(
                    run_turn(t, str(msg.get("text", "")), cid if isinstance(cid, str) else None)
                )

            elif kind == "model_change":
                # Only this connection (the conversation open in it) changes model.
                selected_model_name = str(msg.get("model"))
                if selected_model_name in app.state.agent.models:
                    t.model_name = selected_model_name

            elif kind == "approval_reply":
                future = t.approvals.get(msg.get("id"))
                if future and not future.done():
                    future.set_result(bool(msg.get("approved")))
            
            elif kind == "handoff_send":
                future = t.handoffs.get(msg.get("id"))
                if future and not future.done():
                    future.set_result(str(msg.get("text", "")))

            elif kind == "handoff_cancel":
                future = t.handoffs.get(msg.get("id"))
                if future and not future.done():
                    future.set_result(None)

            elif kind == "cancel":
                if t.task and not t.task.done():
                    t.task.cancel()

            elif kind == "call_operation":
                # Run as a task so a slow operation never blocks this read loop.
                asyncio.create_task(answer_operation(t, msg))

            elif kind == "plugin_error":
                t.plugin_errors.append(msg)
                print(f"  [plugin_error] {msg.get('name')} in {msg.get('slot')}: {msg.get('error')}")

    except WebSocketDisconnect:
        pass
    finally:
        CLIENTS.discard(t)
        if t.task and not t.task.done():
            t.task.cancel()


async def answer_operation(t: Turn, msg: dict) -> None:
    request_id = msg.get("request_id")
    try:
        result = await operation(t, str(msg.get("name")), msg.get("args") or {})
        await t.send({"type": "operation_result", "request_id": request_id, "ok": True, "result": result})
    except Exception as e:
        await t.send({"type": "operation_result", "request_id": request_id, "ok": False, "error": str(e)})


@app.get("/health")
async def health() -> dict:
    """Liveness for the container health check: the harness is up. Whether the
    model is ready is a separate question, answered by the model_status event."""
    return {"ok": True}


app.include_router(auth_router(AUTH, on_new_user))

MAX_STATE_BYTES = 50 * 1024 * 1024


@app.get("/api/state/conversations")
async def get_conversations(request: Request):
    """The chat list and what's on screen in each chat (what the browser used to keep in
    localStorage), stored in the person's own folder: users/<id>/conversations.json."""
    user = AUTH.current_user(request)
    if user is None:
        return JSONResponse({"error": "not logged in"}, status_code=401)
    path = space_for(user).root / "conversations.json"
    return {"value": path.read_text(encoding="utf-8") if path.is_file() else None}


@app.put("/api/state/conversations")
async def put_conversations(request: Request):
    if not origin_allowed(request.headers.get("origin"), SETTINGS.allowed_origins):
        return JSONResponse({"error": "requests from other sites are refused"}, status_code=403)
    user = AUTH.current_user(request)
    if user is None:
        return JSONResponse({"error": "not logged in"}, status_code=401)
    body = await request.body()
    if len(body) > MAX_STATE_BYTES:
        return JSONResponse({"error": "too large"}, status_code=413)
    try:
        value = json.loads(body).get("value")
    except Exception:
        value = None
    if not isinstance(value, str):
        return JSONResponse({"error": "expected {\"value\": \"...\"}"}, status_code=400)
    space = space_for(user)
    space.ensure()
    tmp = space.root / "conversations.json.tmp"
    tmp.write_text(value, encoding="utf-8")
    tmp.replace(space.root / "conversations.json")  # all or nothing, even if the harness stops mid-write
    return {"ok": True}


class SessionStaticFiles(StaticFiles):
    """Plugin files are code that runs in the page: only for logged-in people."""

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and AUTH.current_user(Request(scope)) is None:
            await JSONResponse({"error": "not logged in"}, status_code=401)(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


# Plugins: plain JS files the browser import()s.
app.mount("/plugins", SessionStaticFiles(directory=PLUGINS_DIR), name="plugins")

# The built UI (npm run build). Mounted last so /ws and /plugins win.
if DIST_DIR.is_dir():
    app.mount("/", StaticFiles(directory=DIST_DIR, html=True), name="ui")
