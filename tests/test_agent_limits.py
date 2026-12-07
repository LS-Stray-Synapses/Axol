"""The agent loop: the tool-call limit, errors, and batches of tools run together."""

import asyncio
import json
import time
from types import SimpleNamespace as NS

import pytest

import modules.agent as agent_module
from modules.agent import Agent
from modules.models import ModelConfig


class FakeStream:
    """One model reply: tool calls (one, or the batch in `calls`), or plain text when `text` is given."""
    def __init__(self, n, tool="list_files", text=None, calls=None):
        if text is not None:
            delta = NS(content=text, tool_calls=None, reasoning_content=None, reasoning=None)
        else:
            calls = calls or [(tool, "{}")]
            tool_calls = [NS(index=i, id=f"call-{n}-{i}", function=NS(name=name, arguments=arguments)) for i, (name, arguments) in enumerate(calls)]
            delta = NS(content=None, tool_calls=tool_calls, reasoning_content=None, reasoning=None)
        self.chunks = [NS(choices=[NS(delta=delta)])]

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for c in self.chunks:
            yield c


class FakeClient:
    """A model that asks for `tool` (or the whole `batch`) every time, or answers with text once `answer_after` is reached."""
    replies = 0
    answer_after = None
    tool = "list_files"
    batch = None

    def __init__(self, **_):
        self.chat = NS(completions=NS(create=self.create))

    async def create(self, **_):
        FakeClient.replies += 1
        if FakeClient.answer_after is not None and FakeClient.replies > FakeClient.answer_after:
            return FakeStream(FakeClient.replies, text="done")
        return FakeStream(FakeClient.replies, tool=FakeClient.tool, calls=FakeClient.batch)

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


class SlowTools:
    """Async tools that take time, counting how many run at once and which finished."""
    def __init__(self):
        self.started = self.running = self.peak = 0
        self.finished = []
    
    def tool_schemas(self):
        return []

    def tool_registry(self):
        async def sleep(seconds):
            self.started += 1
            self.running += 1
            self.peak = max(self.peak, self.running)
            try:
                await asyncio.sleep(seconds)
            finally:
                self.running -= 1
            self.finished.append(seconds)
            return f"slept {seconds}"
        
        async def boom():
            raise Exception("boom broke")
        
        return {"sleep": sleep, "boom": boom}


def sleeps(*seconds):
    """A batch of `sleep` calls, one per duration."""
    return [("sleep", json.dumps({"seconds": s})) for s in seconds]


class NoMCP:
    sessions = {}

    def schemas(self):
        return []


@pytest.fixture(autouse=True)
def fresh_fake_model():
    FakeClient.replies, FakeClient.answer_after = 0, None
    FakeClient.tool, FakeClient.batch = "list_files", None


def new_agent(monkeypatch, tools):
    monkeypatch.setattr(agent_module, "AsyncOpenAI", FakeClient)
    return Agent(tools, NoMCP(), "m", {"m": ModelConfig(host="http://x", model="m")})


def run_turn(monkeypatch, tools, **kwargs):
    agent = new_agent(monkeypatch, tools)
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
