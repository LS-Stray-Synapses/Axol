"""A turn reports what the model read and wrote, and how full its context window got."""

import asyncio
from types import SimpleNamespace as NS

import modules.agent as agent_module
from modules.agent import Agent
from modules.models import ModelConfig, props_url, window_from_props


def chunk(content=None, tool=None, n=0):
    calls = [NS(index=0, id=f"call-{n}", function=NS(name=tool, arguments="{}"))] if tool else None
    return NS(choices=[NS(delta=NS(content=content, tool_calls=calls, reasoning_content=None, reasoning=None))])


def usage_chunk(prompt, completion):
    # llama.cpp sends usage in a last chunk with no choices, when asked to.
    return NS(choices=[], usage=NS(prompt_tokens=prompt, completion_tokens=completion))


class Stream:
    def __init__(self, chunks):
        self.chunks = chunks

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for c in self.chunks:
            yield c


class ScriptedClient:
    """Replies in order from `script`; records what each request asked for."""
    script: list = []
    requests: list = []

    def __init__(self, **_):
        self.chat = NS(completions=NS(create=self.create))

    async def create(self, **kwargs):
        ScriptedClient.requests.append(kwargs)
        return Stream(ScriptedClient.script.pop(0))

    async def close(self):
        pass


class Tools:
    def tool_schemas(self):
        return []

    def tool_registry(self):
        return {"list_files": lambda **_: "notes.md"}


class NoMCP:
    sessions = {}

    def schemas(self):
        return []


def run_turn(monkeypatch, script, window=8192):
    ScriptedClient.script, ScriptedClient.requests = list(script), []
    monkeypatch.setattr(agent_module, "AsyncOpenAI", ScriptedClient)

    async def fake_window(host):
        return window
    monkeypatch.setattr(agent_module, "fetch_context_window", fake_window)
    agent = Agent(Tools(), NoMCP(), "m", {"m": ModelConfig(host="http://llama:8080/v1", model="m")})

    async def collect():
        return [e async for e in agent.run_agent("go", [{"role": "system", "content": "s"}], tools=Tools())]
    return asyncio.run(collect())


TOOL_THEN_ANSWER = [
    [chunk(tool="list_files", n=1), usage_chunk(100, 20)],
    [chunk(content="you have notes.md"), usage_chunk(150, 30)],
]


def test_done_says_what_the_model_read_and_wrote_and_how_full_it_got(monkeypatch):
    events = run_turn(monkeypatch, TOOL_THEN_ANSWER)

    assert events[-1] == {"type": "done", "usage": {
        "input_tokens": 250,       # read over both calls
        "output_tokens": 50,       # written over both calls (thinking included)
        "context_tokens": 180,     # the fullest the window got: 150 in + 30 out
        "context_window": 8192,
    }}


def test_every_request_asks_for_usage(monkeypatch):
    run_turn(monkeypatch, TOOL_THEN_ANSWER)
    assert all(r["stream_options"] == {"include_usage": True} for r in ScriptedClient.requests)


def test_the_window_is_left_out_when_the_server_doesnt_say(monkeypatch):
    events = run_turn(monkeypatch, TOOL_THEN_ANSWER, window=None)
    assert "context_window" not in events[-1]["usage"]
    assert events[-1]["usage"]["context_tokens"] == 180


def test_without_usage_from_the_server_done_carries_none(monkeypatch):
    events = run_turn(monkeypatch, [[chunk(content="hi")]])
    assert events[-1] == {"type": "done"}


def test_the_props_address_comes_from_the_model_address():
    assert props_url("http://axol-llama:8080/v1") == "http://axol-llama:8080/props"
    assert props_url("http://localhost:8080/v1/") == "http://localhost:8080/props"


def test_the_window_is_read_from_llama_cpp_props():
    assert window_from_props({"default_generation_settings": {"n_ctx": 8192}, "total_slots": 1}) == 8192
    assert window_from_props({"default_generation_settings": {"n_ctx": 0}}) is None
    assert window_from_props({"something": "else"}) is None
    assert window_from_props([]) is None
