from openai import AsyncOpenAI
import json
import uuid
import inspect

from .models import fetch_context_window

class Agent():
    def __init__(self, local_tools, mcp_tools, model_name: str, models: dict, messages: list[dict] | None = None):
        self.local_tools = local_tools
        self.mcp_tools = mcp_tools
        self.model_name = model_name
        self.models = models
        self.messages = messages if messages is not None else []
        self._windows: dict[str, int] = {}  # model name → its context window, once known

    # `tools` is the turn's own LocalTools (one person's workspace and memory, see
    # modules/userspace.py). The shared self.local_tools is only the fallback.

    def all_tool_schemas(self, tools=None) -> list[dict]:
        return (tools or self.local_tools).tool_schemas() + self.mcp_tools.schemas()

    async def call_tool(self, name: str, args: dict, tools=None) -> str:
        local_registry = (tools or self.local_tools).tool_registry()
        if name in local_registry:
            result = local_registry[name](**args)

            if inspect.isawaitable(result):
                result = await result
                
            return str(result)
        if name in self.mcp_tools.sessions:
            result = await  self.mcp_tools.sessions[name].call_tool(name, args)
            return "\n".join(c.text for c in result.content if hasattr(c, "text"))
        return f"error: unknown tool {name}"

    async def context_window(self, model_name: str) -> int | None:
        if model_name not in self._windows:
            window = await fetch_context_window(self.models[model_name].host)
            if window is None:
                return None  # ask again next turn (the model may still be loading)
            self._windows[model_name] = window
        return self._windows[model_name]

    async def run_agent(self, user_message: str, messages: list[dict] | None = None,
                        model_name: str | None = None, tools=None, max_tool_calls: int | None = None):
        """Run one turn. `messages` is the conversation's history (system prompt
        first); it is appended to in place. `model_name` and `tools` belong to the
        turn (the person and their conversation); without them the agent's own
        defaults are used. After `max_tool_calls` tool calls the turn stops."""
        history = messages if messages is not None else self.messages
        cfg = self.models[model_name or self.model_name]
        client = AsyncOpenAI(base_url=cfg.host, api_key=cfg.api_key)
        history.append({"role": "user", "content": user_message})
        calls_run = 0
        # What this turn cost the model: tokens read and written over all its calls, and the
        # fullest its context window got in any one call (what's sent plus what it wrote).
        read = written = fullest = 0
        reported = False

        try:
            while True:
                thinking = ""
                content = ""
                tool_calls = {}

                stream = await client.chat.completions.create(
                    model=cfg.model,
                    messages=history,
                    tools=self.all_tool_schemas(tools),
                    stream=True,
                    stream_options={"include_usage": True},
                    reasoning_effort="xhigh"
                )

                async for chunk in stream:
                    usage = getattr(chunk, "usage", None)  # in the last chunk, which has no choices
                    if usage:
                        reported = True
                        read += usage.prompt_tokens
                        written += usage.completion_tokens
                        fullest = max(fullest, usage.prompt_tokens + usage.completion_tokens)
                    if not chunk.choices:
                        continue
                    delta = chunk.choices[0].delta
                    # Thinking
                    reasoning = (getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None))
                    if reasoning:
                        thinking += reasoning
                        yield {"type": "thinking", "text": reasoning}
                    # Answer
                    if delta.content:
                        content += delta.content
                        yield {"type": "text", "text": delta.content}
                    # Tool Calls
                    if delta.tool_calls:
                        for tc in delta.tool_calls:
                            index = tc.index
                            if index not in tool_calls:
                                tool_calls[index] = {
                                    "id": "",
                                    "name": "",
                                    "arguments": ""
                                }
                            if tc.id:
                                tool_calls[index]["id"] = tc.id
                            if tc.function.name:
                                tool_calls[index]["name"] += tc.function.name
                            if tc.function.arguments:
                                tool_calls[index]["arguments"] += tc.function.arguments

                # Reconstruct complete tool calls
                tool_calls = [tool_calls[i] for i in sorted(tool_calls)]

                # Save assistant message in OpenAI format
                assistant_message = {"role": "assistant", "content": content or None}
                if tool_calls:
                    assistant_message["tool_calls"] = [
                        {
                            "id": call["id"],
                            "type": "function",
                            "function": {
                                "name": call["name"],
                                "arguments": call["arguments"]
                            }
                        }
                        for call in tool_calls
                    ]

                history.append(assistant_message)

                # No tools requested: finish
                if not tool_calls:
                    if not reported:
                        yield {"type": "done"}
                        return
                    totals = {"input_tokens": read, "output_tokens": written, "context_tokens": fullest}
                    window = await self.context_window(model_name or self.model_name)
                    if window:
                        totals["context_window"] = window
                    yield {"type": "done", "usage": totals}
                    return

                # Execute requested tools
                for n, call in enumerate(tool_calls):
                    if max_tool_calls is not None and calls_run >= max_tool_calls:
                        # Every call the model asked for still gets a reply, or the next
                        # turn's history would be malformed.
                        for unrun in tool_calls[n:]:
                            history.append({"role": "tool", "tool_call_id": unrun["id"],
                                            "content": "error: stopped, job limit reached"})
                        yield {"type": "error",
                               "message": f"stopped: this job reached its limit of {max_tool_calls} tool calls"}
                        return
                    calls_run += 1
                    name = call["name"]
                    args = json.loads(call["arguments"] or "{}")
                    model_call_id = call["id"]
                    frontend_id = str(uuid.uuid4())

                    yield {"type": "tool_call", "id": frontend_id, "name": name, "args": args}

                    try:
                        result = await self.call_tool(name, args, tools)
                        is_error = str(result).startswith("error:")  # tools explain failures as text
                    except Exception as error:
                        result = str(error)
                        is_error = True

                    # Save result for llama.cpp (OpenAI format)
                    history.append({"role": "tool", "tool_call_id": model_call_id, "content": str(result)})

                    # Send result to frontend
                    yield {"type": "tool_result", "id": frontend_id, "name": name, "result": str(result), "is_error": is_error}

        finally:
            await client.close()