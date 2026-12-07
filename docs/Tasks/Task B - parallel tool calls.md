---
status: done
owner: Lenos
tags: [task]
---
# Task B: run a batch of tool calls in parallel

> [!done] Done 2026-12-07, on branch `task-b-parallel-tools`, waiting for review.
> [Spec](../superpowers/specs/2026-12-07-parallel-tool-calls-design.md), [plan](../superpowers/plans/2026-12-07-parallel-tool-calls.md), [review note with the proof](../Reviews/2026-12-07%20Parallel%20tool%20calls.md).

**Why.** A model can ask for several tools in one reply, and the harness runs them **one after another** (`modules/agent.py`, the loop after "Execute requested tools"). That's fine for file reads (about 1 ms each), but slow for anything that waits: web fetches in part 2, long tools, other MCP servers.

## Do

- Run a batch **together**, at most 8 at a time (`asyncio.Semaphore`).
- **Count the 50-call limit before running:** in a batch that crosses it, only the calls under the limit run, and the rest get `error: stopped, job limit reached`.
- Send each result to the UI **as it finishes**, but put them in the history **in the model's order**.
- One tool failing mustn't stop the others; each gets its own `error:` reply.

The sandbox side is ready: one MCP session is shared safely between tasks, and `test_parallel_calls_start_one_sandbox` (`tests/test_jobs.py`) checks that parallel calls start only one sandbox.

## Tests

In `tests/test_agent_limits.py`:
- two slow tools in one reply take about as long as one;
- the replies are in the model's order;
- a failing tool doesn't stop the others;
- a batch crossing the limit runs only the calls under it.
