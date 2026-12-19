from openai import AsyncOpenAI
import asyncio
import json
import uuid
import inspect

from .models import fetch_context_window


MAX_PARALLEL_TOOLS = 8  # a batch's calls running at the same time
STOPPED = "error: stopped before it finished"


def card_args(arguments: str) -> dict:
    """The arguments to show on a tool's card: always an object, even when the model's JSON is broken."""
    try:
        args = json.loads(arguments or "{}")
    except ValueError:
        return {}
    return args if isinstance(args, dict) else {}


class Agent():
    def __init__(self, local_tools, model_name: str, models: dict, messages: list[dict] | None = None):
        self.local_tools = local_tools
        self.model_name = model_name
        self.models = models
        self.messages = messages if messages is not None else []
        self._windows: dict[str, int] = {}  # model name → its context window, once known

    # `tools` is the turn's own LocalTools (one person's workspace and memory, see
    # modules/userspace.py). The shared self.local_tools is only the fallback.

    def all_tool_schemas(self, tools=None) -> list[dict]:
        return (tools or self.local_tools).tool_schemas()

    async def call_tool(self, name: str, args: dict, tools=None) -> str:
        local_registry = (tools or self.local_tools).tool_registry()
        if name in local_registry:
            result = local_registry[name](**args)

            if inspect.isawaitable(result):
                result = await result
                
            return str(result)
        return f"error: unknown tool {name}"

    async def safe_call(self, call: dict, tools=None) -> tuple[str, bool]:
        """Run one tool call. Any failure comes back as `error:` text; only cancellation escapes."""
        try:
            args = json.loads(call["arguments"] or "{}")
            result = await self.call_tool(call["name"], args, tools)
        except Exception as error:
            return f"error: {type(error).__name__}: {error}", True
        return result, result.startswith("error:")

    async def context_window(self, model_name: str) -> int | None:
        if model_name not in self._windows:
            window = await fetch_context_window(self.models[model_name].host)
            if window is None:
                return None  # ask again next turn (the model may still be loading)
            self._windows[model_name] = window
        return self._windows[model_name]

    async def split_request(self, user_message: str, model_name: str | None = None) -> str:
        """One model call, with no tools, that asks for the two halves of a mixed request."""
        cfg = self.models[model_name or self.model_name]
        client = AsyncOpenAI(base_url=cfg.host, api_key=cfg.api_key)
        try:
            reply = await client.chat.completions.create(
                model=cfg.model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "Split the user's request into JSON. "
                            "Use the field research for the web part, and the field files "
                            "for the part that uses their files. "
                            "Omit a field when that half is not needed. "
                            "Reply with JSON only."
                        ),
                    },
                    {"role": "user", "content": user_message},
                ],
                stream=False,
            )
            return reply.choices[0].message.content or ""
        finally:
            await client.close()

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

                # Execute requested tools. The batch is split at the job's limit before any
                # of it runs: the first calls that fit are allowed, the rest are refused.
                allowed = tool_calls
                if max_tool_calls is not None:
                    allowed = tool_calls[:max(0, max_tool_calls - calls_run)]
                refused = tool_calls[len(allowed):]
                calls_run += len(allowed)

                frontend_ids = [str(uuid.uuid4()) for _ in allowed]
                replies = [STOPPED] * len(allowed)
                tasks = []
                try:
                    # Announce every allowed call first, so all the cards appear at once
                    for call, frontend_id in zip(allowed, frontend_ids):
                        yield {"type": "tool_call", "id": frontend_id, "name": call["name"],
                               "args": card_args(call["arguments"])}

                    # Run them together, at most MAX_PARALLEL_TOOLS at once
                    gate = asyncio.Semaphore(MAX_PARALLEL_TOOLS)

                    async def run_one(i, call):
                        async with gate:
                            return i, *await self.safe_call(call, tools)

                    tasks = [asyncio.create_task(run_one(i, call)) for i, call in enumerate(allowed)]

                    # Send each result to the frontend as it finishes, and keep it in its slot
                    for next_done in asyncio.as_completed(tasks):
                        i, result, is_error = await next_done
                        replies[i] = result
                        yield {"type": "tool_result", "id": frontend_ids[i], "name": allowed[i]["name"],
                               "result": result, "is_error": is_error}
                finally:
                    # Done, stopped or timed out: no tool outlives the batch, and every call
                    # the model asked for gets exactly one reply, or the next turn's history
                    # would be malformed (run_turn saves it even after a Stop).
                    for task in tasks:
                        task.cancel()  # does nothing to a task that already finished
                    await asyncio.gather(*tasks, return_exceptions=True)
                    for task in tasks:
                        if not task.cancelled() and task.exception() is None:
                            i, result, _ = task.result()  # finished in the same instant as the Stop
                            replies[i] = result

                    # Save results for llama.cpp (OpenAI format), in the model's order
                    for call, result in zip(allowed, replies):
                        history.append({"role": "tool", "tool_call_id": call["id"], "content": result})
                    for call in refused:
                        history.append({"role": "tool", "tool_call_id": call["id"],
                                        "content": "error: stopped, job limit reached"})

                if refused:
                    yield {"type": "error",
                           "message": f"stopped: this job reached its limit of {max_tool_calls} tool calls"}
                    return
        finally:
            await client.close()