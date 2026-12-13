# Parallel tool calls

**Status:** done 2026-12-07, reviewed and merged into `main` (PR #2); the proof is in the [review note](../../Reviews/2026-12-07%20Parallel%20tool%20calls.md). Task B in the [roadmap](../../Roadmap.md).

When the model asks for several tools in one reply, they will run at the same time, without breaking what Axol promises today.

## Why
Today `run_agent` in [modules/agent.py](../../../modules/agent.py) runs the tool calls one after another: the loop after `# Execute requested tools` starts a call, waits for it to finish, then starts the next.
For example, three web fetches of 2 seconds each take 6 seconds one after the other, instead of about 2 seconds together.
For local file tools that's not a problem: each takes about 1 ms. But web fetches come with the next piece on the roadmap (job sandboxes part 2, internet jobs), and each one would wait for the one before it.
It's cheap to do now: `SandboxFiles` in [modules/jobs.py](../../../modules/jobs.py) already shares one sandbox safely between calls that arrive together (`test_parallel_calls_start_one_sandbox`), so only the loop in `agent.py` changes.

## Goals
- The tool calls in one reply run together.
- At most 8 calls run at the same time.
- A job still never runs more than 50 tool calls, even in a batch that crosses the limit.
- Every tool call gets exactly one reply in the history.
- A failing tool shows as an error, and the other calls still finish.
- The history keeps the results in the model's order.
- The person sees each result as soon as it finishes.
- Stop (the button, or the 10-minute limit) stops every running call: none keeps running after the job ends.

## Non-goals
- Making the local file tools faster: they take about 1 ms each, so there's nothing to gain. They stay as they are.
- Changing the UI: it already matches each result to its card by the id each call gets (`frontend_id`), so results can arrive in any order.

## Anti-goals
- A tool call left without a reply in the history.
- A failure that's hidden, or that stops the other calls.
- A tool still running after the job has stopped.

## Constraints
- Tools never raise: they return text starting with `error:` when something fails ([docs/Development.md](../../Development.md)).
- The chat format the model uses: every tool call id must get one `tool` message back, or the model's next request is rejected.
- The UI's events stay as they are: `tool_call` and `tool_result`, each carrying the same `id` for one call ([web/src/contract.ts](../../../web/src/contract.ts)).
- Python 3.11 or newer ([pyproject.toml](../../../pyproject.toml)), so the newer asyncio tools are allowed.

## Approaches considered

**How the calls in a batch run, and how their results come back:**

1. *One after another (today):* the simplest, but the waits add up: three 2-second fetches take 6 seconds instead of about 2.
2. *`asyncio.gather`:* if one tool raises, the error comes straight out and every other result is lost, while the other calls keep running with nobody waiting for them. It also returns only when all the calls are done, so the person can't see a result as soon as it finishes.
3. *A `TaskGroup`, yielding results inside it:* `run_agent` is an async generator, which can stay paused at a `yield` for as long as the consumer likes. A `TaskGroup` expects its block to keep running until it leaves, so pausing inside it makes it unclear what gets cancelled and when. Python's docs warn against it.
4. *A queue the tasks put their results into:* it works, but it has more parts (the queue, knowing when the last result has arrived) for nothing this batch needs.
5. **Plain tasks, collected with `as_completed`, and cleanup in a `finally`** *(chosen)*. Each result is handed back the moment its call finishes, so it can go to the UI at once. Each task returns its place in the batch, so the history can still be written in the model's order. The `finally` cancels and waits for any unfinished task, which gives the same "no tool left running" promise as a `TaskGroup`.

**The cap on calls running at once:**
- **8, as a constant in `agent.py`** *(chosen)*: enough for a batch of web fetches, small enough not to flood the sandbox or a website. It can become a setting later if a real need shows up.
- *No cap:* a model asking for 50 fetches at once would open 50 connections.

## The design

Only the block after `# Execute requested tools` in `run_agent` changes. For each reply that asks for tools:

1. **Split** the batch at the job's limit: allowed calls and refused calls (see The limit).
2. **Announce** every allowed call to the UI with a `tool_call` event, in the model's order.
3. **Run** the allowed calls together, at most 8 at once, each through a safe call (see Running together and Failures).
4. **Stream** each `tool_result` to the UI as its call finishes.
5. **Write the history** in the model's order: the allowed calls' replies, then the refusals (see Order).
6. **Stop the turn** with the limit message if any calls were refused; otherwise ask the model again, as today.

If the turn is cancelled during step 3 or 4, a `finally` cleans up (see Stop and time limits).

```mermaid
flowchart LR
    R[model reply<br/>with N tool calls] --> S{split at<br/>the limit}
    S -- allowed --> T[tool_call events<br/>model order]
    T --> P[run together<br/>max 8, safe call each]
    P -- as each finishes --> U[tool_result events<br/>finish order]
    P --> H[history<br/>model order]
    S -- refused --> H
    H --> E{any refused?}
    E -- yes --> X[limit error, turn ends]
    E -- no --> M[ask the model again]
```

### The limit
The batch is split **before anything runs**, into the calls that fit under the limit (allowed) and the rest (refused), keeping the model's order. `calls_run` goes up by the number of allowed calls before they start, so a batch can never push the job past 50, even while its calls are still running. The allowed calls run together. Each refused call gets the reply `error: stopped, job limit reached` and is never run. Once the allowed calls have finished, if any were refused, the turn sends the same error as today, `stopped: this job reached its limit of 50 tool calls`, and ends. When the job has no limit (`max_tool_calls` is `None`), every call is allowed.

### Running together
Each allowed call runs in its own task, and a semaphore lets at most 8 run at the same time; the others wait for a free place. Each task goes through a safe call that wraps `call_tool`, so it always returns a result and never raises (see Failures). The local file tools are plain functions: they still block the loop while they run, as today. They take about 1 ms, so that's accepted; moving them to a thread (`asyncio.to_thread`) would be a separate change.

### Order
There are two orders, one for the person and one for the model:
- **The UI:** first a `tool_call` event for every allowed call, in the model's order, so all the cards appear at once. Then a `tool_result` event as each call finishes, in the order they finish. Each call keeps its own `frontend_id`, so the UI matches each result to its card whatever the order.
- **The history:** each task returns its place in the batch along with its result, and the result is kept in that place. When the batch is done, the replies go into the history in the model's order: the allowed calls first, then the refusals. That is still the model's order, because the allowed calls are the first part of the batch.

### Failures
The safe call turns every failure into an `error:` reply that the model can read:
- **Broken arguments:** `json.loads` moves inside the safe call. Today it sits outside the `try`, so a model writing bad JSON ends the whole turn with "Agent error". Now that call gets `error: …` and the others run normally. Its `tool_call` event shows `{}` as its arguments, because the UI expects an object.
- **A tool that raises:** the exception becomes `error: <kind>: <message>`, marked as an error.
- **A tool that returns text starting with `error:`:** marked as an error, as today.

Only `Exception` is caught. Cancellation (`CancelledError`, a `BaseException`) is never caught, or the Stop button would stop working.

### Stop and time limits
Stop and the 10-minute limit both cancel the turn while the batch is running. In a `finally`, every unfinished task is cancelled, and the loop waits until they have all really stopped, so no tool keeps running after the job ends. Calls that had already finished keep their real result in the history; the others get `error: stopped before it finished`. The cancellation is not swallowed: it still reaches `run_turn`, which marks the job `stopped` as today. This matters because `run_turn` saves the history even after a Stop, so the next message in the conversation would be rejected if any call had no reply.

## What must not change
- When a job reaches 50 tool calls, the 51st is not run and the turn stops with the message "this job reached its limit of 50 tool calls".
- When a job has no limit, the tools run until the model answers, and the turn ends normally.
- A tool answer that starts with `error:` shows as an error (a red card); a normal answer doesn't.
- The job record still counts only the tool calls that really ran, not the refused ones.
- The UI still gets the same events: a `tool_call` and a `tool_result` for each tool, with the same fields.

## Done when
1. Two tools of 0.5 s each in one reply finish in under 0.8 s.
2. A batch of 20 slow calls never has more than 8 running at once (a test counts the peak).
3. The UI gets results in the order they finish; the history has them in the model's order.
4. A failing tool, or a call with broken arguments, gets an `error:` reply; the other calls get their real results.
5. A batch that crosses the 50-call limit runs only the calls under it; each refused call gets an `error:` reply; the turn stops with the limit message.
6. Pressing Stop, or reaching the time limit, in the middle of a batch: no tool finishes after the job has stopped, and calls that had already finished keep their real result.
7. All the existing tests still pass: Python, UI and end-to-end.
8. In the real containers, a batch of file reads starts only one sandbox for the job.

## Left to the builder
- Whether the batch code stays inline in `run_agent` or moves into a helper (a method or a small function), as long as the events and the history are the same.