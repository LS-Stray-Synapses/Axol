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


REFUSED = "error: stopped, job limit reached"
STOPPED = "error: stopped before it finished"


def tool_replies(history):
    """The text of every tool reply, in history order."""
    return [m["content"] for m in history if m["role"] == "tool"]


def every_call_answered(history):
    """Each call the model asked for has one reply, in the same order."""
    asked = [c["id"] for m in history if m["role"] == "assistant" for c in m.get("tool_calls", [])]
    answered = [m["tool_call_id"] for m in history if m["role"] == "tool"]
    return asked == answered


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


def test_two_slow_tools_take_about_as_long_as_one(monkeypatch):
    FakeClient.answer_after, FakeClient.batch = 1, sleeps(0.5, 0.5)
    start = time.perf_counter()
    events, history = run_turn(monkeypatch, SlowTools())
    took = time.perf_counter() - start

    assert tool_replies(history) == ["slept 0.5", "slept 0.5"]
    assert took < 0.8, f"took {took:.2f}s; one after the other is 1.0s"


def test_never_more_than_8_at_once(monkeypatch):
    FakeClient.answer_after, FakeClient.batch = 1, sleeps(*[0.1] * 20)
    tools = SlowTools()
    run_turn(monkeypatch, tools)

    assert tools.peak == 8
    assert len(tools.finished) == 20


def test_the_history_keeps_the_models_order(monkeypatch):
    FakeClient.answer_after, FakeClient.batch = 1, sleeps(0.3, 0.1, 0.2)
    _, history = run_turn(monkeypatch, SlowTools())

    assert tool_replies(history) == ["slept 0.3", "slept 0.1", "slept 0.2"]
    assert every_call_answered(history)


def test_results_reach_the_ui_as_they_finish(monkeypatch):
    FakeClient.answer_after, FakeClient.batch = 1, sleeps(0.3, 0.1, 0.2)
    events, _ = run_turn(monkeypatch, SlowTools())
    tool_events = [e for e in events if e["type"] in ("tool_call", "tool_result")]

    assert [e["type"] for e in tool_events] == ["tool_call"] * 3 + ["tool_result"] * 3
    assert [e["result"] for e in tool_events[3:]] == ["slept 0.1", "slept 0.2", "slept 0.3"]
    assert {e["id"] for e in tool_events[:3]} == {e["id"] for e in tool_events[3:]}
    assert len({e["id"] for e in tool_events[:3]}) == 3


def test_a_failing_tool_does_not_stop_the_others(monkeypatch):
    FakeClient.answer_after = 1
    FakeClient.batch = [("sleep", '{"seconds": 0.1}'), ("boom", "{}"), ("sleep", '{"seconds": 0.1}')]
    events, history = run_turn(monkeypatch, SlowTools())
    boom = next(e for e in events if e["type"] == "tool_result" and e["name"] == "boom")

    assert boom["is_error"] is True
    assert boom["result"].startswith("error:") and "boom broke" in boom["result"]
    assert tool_replies(history)[0] == tool_replies(history)[2] == "slept 0.1"
    assert events[-1] == {"type": "done"}


def test_broken_arguments_become_an_error_result(monkeypatch):
    FakeClient.answer_after = 1
    FakeClient.batch = [("sleep", '{"seconds": 0.1'), ("sleep", '{"seconds": 0.1}')]
    events, history = run_turn(monkeypatch, SlowTools())
    calls = [e for e in events if e["type"] == "tool_call"]

    assert calls[0]["args"] == {} and calls[1]["args"] == {"seconds": 0.1}
    assert tool_replies(history)[0].startswith("error:")
    assert tool_replies(history)[1] == "slept 0.1"
    assert events[-1] == {"type": "done"}


def test_a_batch_crossing_the_limit_runs_only_the_calls_under_it(monkeypatch):
    FakeClient.batch = sleeps(*[0.05] * 5)
    tools = SlowTools()
    events, history = run_turn(monkeypatch, tools, max_tool_calls=3)

    assert tools.started == 3
    assert len([e for e in events if e["type"] == "tool_call"]) == 3
    assert tool_replies(history) == ["slept 0.05"] * 3 + [REFUSED] * 2
    assert every_call_answered(history)
    assert events[-1] == {"type": "error", "message": "stopped: this job reached its limit of 3 tool calls"}


def test_stop_mid_batch_stops_every_tool(monkeypatch):
    FakeClient.answer_after, FakeClient.batch = 1, sleeps(0.05, 1, 1)
    tools = SlowTools()
    agent = new_agent(monkeypatch, tools)
    history = [{"role": "system", "content": "s"}]

    async def consume():
        async for _ in agent.run_agent("go", history, tools=tools):
            pass

    async def main():
        turn = asyncio.create_task(consume())
        await asyncio.sleep(0.2)              # the 0.05 call has finished; the two 1 s calls run
        turn.cancel()                         # the person presses Stop
        with pytest.raises(asyncio.CancelledError):
            await turn
        left = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        await asyncio.sleep(1.2)              # long enough for an orphan to finish, if there were one
        return left

    left = asyncio.run(main())
    assert left == [], "tool tasks were left running after Stop"
    assert tools.finished == [0.05], "a cancelled tool kept running"
    assert tool_replies(history) == ["slept 0.05", STOPPED, STOPPED]
    assert every_call_answered(history)


def test_a_time_limit_cleans_up_the_same_way(monkeypatch):
    FakeClient.answer_after, FakeClient.batch = 1, sleeps(1, 0.05)
    tools = SlowTools()
    agent = new_agent(monkeypatch, tools)
    history = [{"role": "system", "content": "s"}]

    async def main():
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.2):  # like run_turn's 10 minutes, made short
                async for _ in agent.run_agent("go", history, tools=tools):
                    pass
        await asyncio.sleep(1.0)

    asyncio.run(main())
    assert tools.finished == [0.05]
    assert tool_replies(history) == [STOPPED, "slept 0.05"]