"""The job runner: where a job's file tools run.

In sandbox mode (AXOL_JOBS=sandbox, what compose sets) they run in a throwaway container
that the launcher starts (deploy/launcher/launcher.py); in local mode (development and
tests) they run right here, as before. Memory always stays in the harness: it's core data.

The sandbox is opened lazily, at the job's first file-tool call, so a turn that uses no
file tool costs nothing. The harness talks to it in MCP, through the launcher's socket.
"""

import asyncio
import json
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
from mcp import ClientSession, types
from mcp.shared.message import SessionMessage

from .file_tools import FILE_TOOL_SCHEMAS, FileTools
from .memory_tools import MemoryTools
from .research import research_reply

# One message from a sandbox may be at most this big. A bigger one ends the job, so a
# broken or hostile sandbox can't fill the shared harness's memory (1 GB for everyone).
MAX_MESSAGE = 1024 * 1024
START_SECONDS = 30
TIME_TOOLS = json.loads(
    (Path(__file__).resolve().parent.parent / "deploy" / "time" / "tools.json").read_text(encoding="utf-8"))
INTERNET_TOOLS = json.loads(
    (Path(__file__).resolve().parent.parent / "deploy" / "internet" / "tools.json").read_text(encoding="utf-8"))


class LauncherError(RuntimeError):
    pass


def new_job_id() -> str:
    return secrets.token_hex(8)


class Link:
    """What went wrong with the connection, if anything, in words the model can read.
    `broken` is set the moment the sandbox's side ends, so no request waits forever."""
    def __init__(self):
        self.problem: str | None = None
        self.broken = asyncio.Event()

    async def race(self, request):
        """Await the request, unless the link breaks first (then LauncherError)."""
        work = asyncio.ensure_future(request)
        broken = asyncio.ensure_future(self.broken.wait())
        try:
            done, _ = await asyncio.wait({work, broken}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            broken.cancel()
        if work in done:
            return work.result()
        work.cancel()
        raise LauncherError(self.problem or "the sandbox stopped")


@asynccontextmanager
async def launcher_session(socket_path: Path, job: str, user: str, profile: str = "files"):
    """Ask the launcher for a sandbox, then speak MCP to it through the same socket.
    Yields (session, link). Raises LauncherError if the launcher refuses or can't be reached."""
    try:
        reader, writer = await asyncio.open_unix_connection(socket_path, limit=MAX_MESSAGE)
    except OSError as e:
        raise LauncherError(f"launcher not reachable ({e.strerror or e})")
    link = Link()
    try:
        writer.write(json.dumps({"start": {"job": job, "user": user, "profile": profile}}).encode() + b"\n")
        await writer.drain()
        answer = await reader.readline()
        if not answer:
            raise LauncherError("the launcher hung up")
        reply = json.loads(answer)
        if "error" in reply:
            raise LauncherError(reply["error"])

        to_session, from_socket = anyio.create_memory_object_stream[SessionMessage | Exception](0)
        to_socket, from_session = anyio.create_memory_object_stream[SessionMessage](0)

        async def socket_to_session() -> None:
            async with to_session:
                try:
                    await read_messages()
                finally:
                    link.broken.set()

        async def read_messages() -> None:
            while True:
                try:
                    line = await reader.readline()
                except ValueError:
                    link.problem = "it sent a message over 1 MB"
                    return
                if not line:
                    link.problem = link.problem or "the sandbox stopped"
                    return
                try:
                    message = types.jsonrpc_message_adapter.validate_json(line, by_name=False)
                except ValueError as e:
                    await to_session.send(e)
                    continue
                await to_session.send(SessionMessage(message))

        async def session_to_socket() -> None:
            async with from_session:
                async for message in from_session:
                    writer.write(message.message.model_dump_json(by_alias=True, exclude_unset=True).encode() + b"\n")
                    await writer.drain()

        async with anyio.create_task_group() as tg:
            tg.start_soon(socket_to_session)
            tg.start_soon(session_to_socket)
            async with ClientSession(from_socket, to_socket) as session:
                try:
                    await link.race(session.initialize())
                except Exception as e:
                    raise LauncherError(link.problem or _reason(e)) from e
                yield session, link
            tg.cancel_scope.cancel()
    finally:
        writer.close()


def _reason(error: BaseException) -> str:
    while isinstance(error, BaseExceptionGroup) and error.exceptions:
        error = error.exceptions[0]
    return str(error) or type(error).__name__

    
def _fetch_body(text: str) -> tuple[str, bytes]:
    """The type and body inside mcp-server-fetch's text wrapper."""
    content_type = "text/markdown"
    rest = text
    raw_mark = " cannot be simplified to markdown, but here is the raw content:\n"
    if rest.startswith("Content type ") and raw_mark in rest:
        head, _, rest = rest.partition(raw_mark)
        content_type = head.removeprefix("Content type ")
        if content_type == "(not declared)":
            content_type = ""
    if rest.startswith("Contents of "):
        _, _, rest = rest.partition(":\n")
    return content_type, rest.encode("utf-8")


class SandboxFiles:
    """The file tools of one job, in its sandbox. The session lives in a task of its own,
    so tool calls from any task (the model may call tools in parallel) can share it."""

    def __init__(self, socket_path: Path, job: str, user: str, profile: str = "files"):
        self.socket_path, self.job, self.user, self.profile = Path(socket_path), job, user, profile
        self._lock = asyncio.Lock()
        self._ready = asyncio.Event()
        self._closing = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._session: ClientSession | None = None
        self._link: Link | None = None
        self._failed: str | None = None

    async def _hold(self) -> None:
        """Open the sandbox, keep it open until the job ends, then close it, all in this one task."""
        try:
            async with asyncio.timeout(START_SECONDS) as deadline:
                async with launcher_session(self.socket_path, self.job, self.user, self.profile) as (session, link):
                    deadline.reschedule(None)  # started: the job's own limits apply from here
                    self._session, self._link = session, link
                    self._ready.set()
                    await self._closing.wait()
        except Exception as e:
            if not self._ready.is_set():
                self._failed = "it didn't start in time" if isinstance(e, TimeoutError) else _reason(e)
        finally:
            self._ready.set()

    async def _open(self) -> str | None:
        async with self._lock:
            if self._task is None:
                self._task = asyncio.create_task(self._hold())
        await self._ready.wait()
        return self._failed

    async def call(self, name: str, args: dict) -> str:
        if failed := await self._open():
            return f"error: the sandbox couldn't start: {failed}"
        if self._link.problem:
            return f"error: the sandbox stopped: {self._link.problem}"
        try:
            result = await self._link.race(self._session.call_tool(name, args))
        except Exception as e:
            await asyncio.sleep(0)  # let the reader record why the link broke, if it did
            self._link.problem = self._link.problem or _reason(e)
            return f"error: the sandbox stopped: {self._link.problem}"
        text = "\n".join(c.text for c in result.content if hasattr(c, "text"))
        if result.is_error and not text.startswith("error:"):
            text = f"error: {text or 'the tool failed'}"
        return text

    async def aclose(self) -> None:
        self._closing.set()
        if self._task is not None:
            try:
                await self._task
            except BaseException:
                pass


class JobTools:
    """The tools one job may use: the file tools (in a sandbox, or local) plus memory.
    Shaped like LocalTools (tool_schemas, tool_registry) so the agent loop needs no change."""

    def __init__(self, memory: MemoryTools, files: FileTools | SandboxFiles, allow_memory: bool = True):
        self.memory = memory
        self.files = files
        self.allow_memory = allow_memory
        self.tool_calls = 0
        self.research = isinstance(files, SandboxFiles) and files.profile == "internet"
        self.time = None
        if isinstance(files, SandboxFiles) and not self.research:
            self.time = SandboxFiles(files.socket_path, files.job, files.user, profile="time")

    def tool_schemas(self) -> list[dict]:
        if self.research:
            return list(INTERNET_TOOLS)
        schemas = [*FILE_TOOL_SCHEMAS]
        if self.allow_memory:
            schemas += self.memory.schemas()
        if self.time is not None:
            schemas += TIME_TOOLS
        return schemas

    def tool_registry(self) -> dict:
        if self.research:
            return {"research": self._research_tool()}
        registry = {s["function"]["name"]: self._file_tool(s["function"]["name"]) for s in FILE_TOOL_SCHEMAS}
        if self.allow_memory:
            for name, tool in self.memory.registry().items():
                registry[name] = self._counted(tool)
        if self.time is not None:
            for schema in TIME_TOOLS:
                name = schema["function"]["name"]
                registry[name] = self._time_tool(name)
        return registry

    def _counted(self, tool):
        def call(**args):
            self.tool_calls += 1
            return tool(**args)
        return call

    def _file_tool(self, name: str):
        async def call(**args):
            self.tool_calls += 1
            if isinstance(self.files, SandboxFiles):
                return await self.files.call(name, args)
            return self.files.registry()[name](**args)
        return call

    def _time_tool(self, name):
        async def call(**args):
            self.tool_calls += 1
            return await self.time.call(name, args)
        return call
    
    def _research_tool(self):
        async def call(url: str):
            self.tool_calls += 1
            text = await self.files.call("fetch", {
                "url": url,
                "raw": True,
                "max_length": 999999,
            })
            if text.startswith("error:"):
                return text
            content_type, body = _fetch_body(text)
            return research_reply(url, 200, content_type, body)
        return call

    async def aclose(self) -> None:
        if isinstance(self.files, SandboxFiles):
            await self.files.aclose()
        if self.time is not None:
            await self.time.aclose()