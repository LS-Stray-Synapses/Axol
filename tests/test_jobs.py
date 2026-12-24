"""The job runner: file tools go to a sandbox through the launcher, opened only when needed.

These run a real launcher (deploy/launcher) with a fake spawn: instead of podman, it starts
the sandbox tool server as a plain program on the user's folder. Everything between the
harness and the sandbox is the real thing: the start line, the launcher's checks, MCP.
"""

import asyncio
import os
import sys
import tempfile
from pathlib import Path

import pytest

from deploy.launcher.launcher import Launcher, serve
from modules.file_tools import FILE_TOOL_SCHEMAS, FileTools
from modules.jobs import JobTools, SandboxFiles, launcher_session, new_job_id
from modules.memory_tools import MemoryTools

REPO = Path(__file__).parent.parent
USER = "3f9a0c1d2e3b4a59"
PROFILES = {"files": {"image": "x", "network": "none", "workspace": "rw", "memory": "512m",
                      "cpus": "1", "pids": 64, "seconds": 30}}
TIME = {"image": "localhost/axol-time:latest", "network": "none", "workspace": None,
        "memory": "128m", "cpus": "0.5", "pids": 32, "seconds": 30}
BOTH = {"files": PROFILES["files"], "time": TIME}


class SandboxSpawn:
    """Starts modules.sandbox_server on the folder the launcher chose (the -v argument)."""
    def __init__(self, program=None):
        self.count = 0
        self.program = program

    async def __call__(self, args):
        self.count += 1
        folder = args[args.index("-v") + 1].split(":")[0]
        cmd = self.program or [sys.executable, "-m", "modules.sandbox_server"]
        return await asyncio.create_subprocess_exec(
            *cmd, cwd=REPO, env={**os.environ, "AXOL_SANDBOX_WORKSPACE": folder},
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)


class SpawnBoth(SandboxSpawn):
    """A files sandbox as today. A profile with no -v starts the clock server."""
    def __init__(self):
        super().__init__()
        self.calls = []

    async def __call__(self, args):
        self.calls.append(args)
        if "-v" not in args:
            self.count += 1
            return await asyncio.create_subprocess_exec(
                sys.executable, "-m", "mcp_server_time", "--local-timezone", "UTC",
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
        return await super().__call__(args)

async def _quiet(args):
    return ""


@pytest.fixture
def place():
    root = Path(tempfile.mkdtemp(prefix="axj"))
    (root / "ws" / USER).mkdir(parents=True)
    return root


async def launcher_on(place, spawn, profiles=PROFILES):
    launcher = Launcher(profiles, place / "ws", spawn=spawn, run=_quiet)
    return await serve(place / "run" / "l.sock", launcher)


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=20))


def test_new_job_ids_are_what_the_launcher_accepts():
    import re
    assert re.fullmatch(r"[0-9a-f]{16}", new_job_id())
    assert new_job_id() != new_job_id()


def test_sandbox_files_write_and_read(place):
    async def body():
        server = await launcher_on(place, SandboxSpawn())
        files = SandboxFiles(place / "run" / "l.sock", new_job_id(), USER)
        try:
            assert await files.call("write_file", {"filename": "a.md", "content": "hi"}) == "wrote a.md"
            assert await files.call("read_file", {"filename": "a.md"}) == "hi"
        finally:
            await files.aclose()
            server.close()
            await server.wait_closed()
        assert (place / "ws" / USER / "a.md").read_text() == "hi"
    run(body())


def test_no_sandbox_until_a_file_tool_is_called(place):
    async def body():
        spawn = SandboxSpawn()
        server = await launcher_on(place, spawn)
        files = SandboxFiles(place / "run" / "l.sock", new_job_id(), USER)
        tools = JobTools(MemoryTools(place / "memory.md"), files)
        tools.tool_registry()["save_memory"](fact="likes tea")
        await tools.aclose()
        server.close()
        assert spawn.count == 0
        assert tools.tool_calls == 1
    run(body())


def test_a_time_call_opens_only_the_time_sandbox(place):
    async def body():
        spawn = SpawnBoth()
        server = await launcher_on(place, spawn, BOTH)
        files = SandboxFiles(place / "run" / "l.sock", new_job_id(), USER)
        tools = JobTools(MemoryTools(place / "memory.md"), files)
        try:
            text = await tools.tool_registry()["get_current_time"](timezone="UTC")
        finally:
            await tools.aclose()
            server.close()
            await server.wait_closed()
        assert [args[-1] for args in spawn.calls] == ["localhost/axol-time:latest"]
        assert all("-v" not in args for args in spawn.calls)
        assert not text.startswith("error:")
    run(body())


def test_a_file_call_does_not_open_the_time_sandbox(place):
    async def body():
        (place / "ws" / USER / "a.md").write_text("hi")
        spawn = SpawnBoth()
        server = await launcher_on(place, spawn, BOTH)
        files = SandboxFiles(place / "run" / "l.sock", new_job_id(), USER)
        tools = JobTools(MemoryTools(place / "memory.md"), files)
        try:
            text = await tools.tool_registry()["read_file"](filename="a.md")
        finally:
            await tools.aclose()
            server.close()
            await server.wait_closed()
        assert text == "hi"
        assert [args[-1] for args in spawn.calls] == ["x"]
    run(body())


def test_a_time_sandbox_that_cannot_start_returns_an_error(place):
    async def body():
        files = SandboxFiles(place / "nothing.sock", new_job_id(), USER)
        tools = JobTools(MemoryTools(place / "memory.md"), files)
        text = await tools.tool_registry()["get_current_time"](timezone="UTC")
        await tools.aclose()
        return text
    assert run(body()).startswith("error: the sandbox couldn't start:")
    

def test_parallel_calls_start_one_sandbox(place):
    async def body():
        (place / "ws" / USER / "a.md").write_text("A")
        (place / "ws" / USER / "b.md").write_text("B")
        spawn = SandboxSpawn()
        server = await launcher_on(place, spawn)
        files = SandboxFiles(place / "run" / "l.sock", new_job_id(), USER)
        try:
            results = await asyncio.gather(files.call("read_file", {"filename": "a.md"}),
                                           files.call("read_file", {"filename": "b.md"}))
        finally:
            await files.aclose()
            server.close()
            await server.wait_closed()
        assert results == ["A", "B"]
        assert spawn.count == 1
    run(body())


def test_unreachable_launcher_gives_a_readable_error(place):
    async def body():
        files = SandboxFiles(place / "nothing.sock", new_job_id(), USER)
        text = await files.call("list_files", {})
        await files.aclose()
        return text
    assert run(body()).startswith("error: the sandbox couldn't start:")


def test_refusal_text_reaches_the_model(place):
    async def body():
        server = await launcher_on(place, SandboxSpawn())
        files = SandboxFiles(place / "run" / "l.sock", new_job_id(), "0" * 16)   # no folder
        text = await files.call("list_files", {})
        await files.aclose()
        server.close()
        await server.wait_closed()
        return text
    assert run(body()) == "error: the sandbox couldn't start: no workspace for this user"


def test_tool_names_match_the_sandbox(place):
    async def body():
        server = await launcher_on(place, SandboxSpawn())
        try:
            async with launcher_session(place / "run" / "l.sock", new_job_id(), USER) as (session, _):
                return {t.name for t in (await session.list_tools()).tools}
        finally:
            server.close()
    assert run(body()) == {s["function"]["name"] for s in FILE_TOOL_SCHEMAS}


def test_a_failed_sandbox_call_is_marked_as_an_error(place):
    async def body():
        server = await launcher_on(place, SandboxSpawn())
        files = SandboxFiles(place / "run" / "l.sock", new_job_id(), USER)
        try:
            return await files.call("read_file", {})          # no filename: the sandbox flags is_error
        finally:
            await files.aclose()
            server.close()
            await server.wait_closed()
    assert run(body()).startswith("error:")


BIG = ("import sys\nsys.stdin.readline()\n"                      # wait for the first message, then
       "sys.stdout.write('x' * 2_000_000 + '\\n'); sys.stdout.flush()\n"
       "sys.stdin.read()\n")                                   # answer with 2 MB on one line


def test_an_oversized_sandbox_message_ends_the_job(place):
    async def body():
        server = await launcher_on(place, SandboxSpawn(program=[sys.executable, "-c", BIG]))
        files = SandboxFiles(place / "run" / "l.sock", new_job_id(), USER)
        first = await files.call("list_files", {})
        again = await files.call("list_files", {})
        await files.aclose()
        server.close()
        await server.wait_closed()
        return first, again
    first, again = run(body())
    assert first == "error: the sandbox couldn't start: it sent a message over 1 MB"
    assert again == first                                       # the job's sandbox stays closed


def test_local_mode_uses_the_same_tools(tmp_path):
    tools = JobTools(MemoryTools(tmp_path / "memory.md"), FileTools(tmp_path))

    async def body():
        await tools.tool_registry()["write_file"](filename="a.md", content="hi")
        return await tools.tool_registry()["read_file"](filename="a.md")
    assert asyncio.run(body()) == "hi"
    assert [s["function"]["name"] for s in tools.tool_schemas()] == [
        "list_files", "read_file", "write_file", "delete_file", "save_memory"]
    assert tools.tool_calls == 2


def test_a_research_job_has_only_research(place):
    files = SandboxFiles(place / "run" / "l.sock", new_job_id(), USER, profile="internet")
    tools = JobTools(MemoryTools(place / "memory.md"), files)
    assert set(tools.tool_registry()) == {"research"}
    assert [s["function"]["name"] for s in tools.tool_schemas()] == ["research"]