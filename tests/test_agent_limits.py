"""The agent loop stops a job at its tool-call limit, and marks failed tools as errors."""

import asyncio
from types import SimpleNamespace as NS

import modules.agent as agent_module
from modules.agent import Agent
from modules.models import ModelConfig


class FakeStream:
    """One model reply: a single tool call, or plain text when `text` is given."""
    def __init__(self, n, tool="list_files", text=None):
        if text is not None:
            delta = NS(content=text, tool_calls=None, reasoning_content=None, reasoning=None)
        else:
            call = NS(index=0, id=f"call-{n}", function=NS(name=tool, arguments="{}"))
            delta = NS(content=None, tool_calls=[call], reasoning_content=None, reasoning=None)
        self.chunks = [NS(choices=[NS(delta=delta)])]

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for c in self.chunks:
            yield c


class FakeClient:
    """A model that asks for a tool every time (or answers with text once `answer_after` is reached)."""
    replies = 0
    answer_after = None
    tool = "list_files"

    def __init__(self, **_):
        self.chat = NS(completions=NS(create=self.create))

    async def create(self, **_):
        FakeClient.replies += 1
        if FakeClient.answer_after is not None and FakeClient.replies > FakeClient.answer_after:
            return FakeStream(FakeClient.replies, text="done")
        return FakeStream(FakeClient.replies, tool=FakeClient.tool)

    async def close(self):
        pass


class Tools:
    def __init__(self, result="ok"):
        self.calls = 0
        self.result = result

    def tool_schemas(self):
        return []

    def tool_registry(self):
        def tool(**_):
            self.calls += 1
            return self.result
        return {"list_files": tool}


class NoMCP:
    sessions = {}

    def schemas(self):
        return []


def run_turn(monkeypatch, tools, **kwargs):
    FakeClient.replies = 0
    monkeypatch.setattr(agent_module, "AsyncOpenAI", FakeClient)
    agent = Agent(tools, NoMCP(), "m", {"m": ModelConfig(host="http://x", model="m")})
    history = [{"role": "system", "content": "s"}]

    async def collect():
        return [e async for e in agent.run_agent("go", history, tools=tools, **kwargs)]
    return asyncio.run(collect()), history


def test_the_51st_call_is_not_run(monkeypatch):
    FakeClient.answer_after, FakeClient.tool = None, "list_files"
    tools = Tools()
    events, history = run_turn(monkeypatch, tools, max_tool_calls=50)

    assert tools.calls == 50
    assert events[-1] == {"type": "error", "message": "stopped: this job reached its limit of 50 tool calls"}
    asked = [c["id"] for m in history if m["role"] == "assistant" for c in m.get("tool_calls", [])]
    answered = [m["tool_call_id"] for m in history if m["role"] == "tool"]
    assert asked == answered                     # every call the model made got a reply
    assert history[-1]["content"] == "error: stopped, job limit reached"


def test_without_a_limit_the_turn_ends_normally(monkeypatch):
    FakeClient.answer_after, FakeClient.tool = 3, "list_files"
    tools = Tools()
    events, _ = run_turn(monkeypatch, tools)
    assert tools.calls == 3
    assert events[-1] == {"type": "done"}


def test_a_tool_answer_starting_with_error_is_marked_as_an_error(monkeypatch):
    FakeClient.answer_after, FakeClient.tool = 1, "list_files"
    events, _ = run_turn(monkeypatch, Tools(result="error: no file named x"))
    result = next(e for e in events if e["type"] == "tool_result")
    assert result["is_error"] is True


def test_a_normal_tool_answer_is_not_an_error(monkeypatch):
    FakeClient.answer_after, FakeClient.tool = 1, "list_files"
    events, _ = run_turn(monkeypatch, Tools(result="notes.md"))
    assert next(e for e in events if e["type"] == "tool_result")["is_error"] is False
