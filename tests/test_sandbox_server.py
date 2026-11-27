"""The tool server that runs inside a sandbox: the file tools, spoken over MCP."""

import asyncio
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from modules.file_tools import FILE_TOOL_NAMES

REPO = Path(__file__).parent.parent


async def _with_server(ws: Path, body):
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "modules.sandbox_server"],
        env={**os.environ, "AXOL_SANDBOX_WORKSPACE": str(ws)},
        cwd=REPO,
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return await body(session)


def text(result) -> str:
    return "\n".join(c.text for c in result.content if hasattr(c, "text"))


def run(ws, body):
    return asyncio.run(_with_server(ws, body))


def test_server_lists_exactly_the_file_tools(tmp_path):
    async def body(s):
        return {t.name for t in (await s.list_tools()).tools}

    assert run(tmp_path, body) == set(FILE_TOOL_NAMES)


def test_write_then_read_round_trip(tmp_path):
    async def body(s):
        await s.call_tool("write_file", {"filename": "a/b.md", "content": "hi"})
        return text(await s.call_tool("read_file", {"filename": "a/b.md"}))

    assert run(tmp_path, body) == "hi"
    assert (tmp_path / "a" / "b.md").read_text() == "hi"


def test_paths_outside_are_refused(tmp_path):
    async def body(s):
        return text(await s.call_tool("read_file", {"filename": "../x"}))

    assert run(tmp_path, body).startswith("error:")
