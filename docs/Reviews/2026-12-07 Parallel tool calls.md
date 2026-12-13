---
status: accepted
owner: Lenos
author: Stefanos
reviewer: Lenos
date: 2026-12-07
branch: task-b-parallel-tools
tags: [review]
---
# Review: parallel tool calls (Task B)
> [!done] Reviewed by Lenos and merged into `main` (PR #2).

**Author:** Stefanos. **Reviewer:** Lenos.
Branch `task-b-parallel-tools`, based on `main` at `3d431a2` ("Updated gitignore"). `main` has moved on by one line in `deploy/axolctl.py` since; it merges cleanly.

When the model asks for several tools in one reply, they now run together, at most 8 at once, instead of one after another. The 50-call limit, the history the model reads, the UI's events and the Stop button all keep working. Spec: [parallel tool calls](../superpowers/specs/2026-12-07-parallel-tool-calls-design.md). Plan: [the plan](../superpowers/plans/2026-12-07-parallel-tool-calls.md).

## TL;DR for review

1. **`modules/agent.py` (please read closely):** the block after `# Execute requested tools` is rewritten, and each behaviour in it has its own test in `tests/test_agent_limits.py` (9 new tests).
2. **`mock_server.py`, one small change:** `run_turn` closes the agent's turn with `contextlib.aclosing`. It's not covered by a unit test; the reasoning is in section 2.
3. **Two bugs fixed on the way:** bad JSON from the model no longer ends the turn with "Agent error", and a tool that raises now replies with `error: …` like every other failure.
4. **Nothing changes for the UI:** same events, same fields. The cards now all appear at once, then fill in.

## 1. The batch, in `run_agent`

**Before:** for each call, check the limit, announce it, run it, wait, save it, send the result, then go to the next call.

**Now**, for each reply that asks for tools:
1. **Split** the batch at the job's limit, before anything runs: the first calls that fit are allowed, the rest are refused. `calls_run` goes up by the number allowed.
2. **Announce** every allowed call (`tool_call`), in the model's order, each with its own `frontend_id`.
3. **Run** them as tasks, at most `MAX_PARALLEL_TOOLS = 8` at once (`asyncio.Semaphore`), each through `Agent.safe_call`.
4. **Stream** each `tool_result` as it finishes (`asyncio.as_completed`). Each task returns its place in the batch, so its result goes into its own slot.
5. In a **`finally`**: cancel the unfinished tasks and wait for them, keep any result that finished in the same instant, then write one reply per call to the history, in the model's order (the allowed calls' replies, then the refusals).
6. If any calls were refused, send the same limit error as before and end the turn.

New helpers:
- `card_args(arguments)`: the arguments shown on a card. It returns `{}` when the model's JSON is broken or isn't an object, because `contract.ts` wants an object.
- `Agent.safe_call(call, tools)`: `json.loads` is now inside the `try`, and any `Exception` becomes `error: <kind>: <message>`. Cancellation is never caught.

**Please check:**
- [x] The stopped text, `error: stopped before it finished`. It's used for Stop and for the 10-minute limit alike, because inside the loop the two look the same.
- [x] The cap of 8 is a constant, not a setting. It's enough for a batch of web fetches, and it can become a setting when there's a real need.
- [x] Local mode's `FileTools` are plain functions, so they still block the loop while they run (about 1 ms each). Moving them to `asyncio.to_thread` is left for later (a non-goal in the spec).

## 2. `run_turn` closes the turn before saving it

`run_turn` waits in two places: inside `run_agent` (usually on tools), and on `t.send(event)`. If Stop lands on `t.send`, the cancellation hits `run_turn`, and `run_agent` is left paused at a `yield` with its `finally` not run yet. `run_turn`'s own `finally` would then close the sandbox and save the history before the tools were stopped and before every call had its reply. It's a short window, but a batch sends several events, so it's real.

`contextlib.aclosing(turn)` closes `run_agent` as soon as the block ends (normally, by Stop or by timeout), so its cleanup always runs first.

**Please check:**
- [x] The reasoning. Making Stop land exactly on `t.send` in a test needs the whole server, so this is checked by reading, plus `test_cancelling_a_turn_marks_the_job_stopped` and the e2e tests.

## 3. Proof: the spec's "Done when"

| # | Done when | How it was shown | Result |
|---|---|---|---|
| 1 | Two 0.5 s tools finish in under 0.8 s | `test_two_slow_tools_take_about_as_long_as_one` | **0.50 s** (1.00 s before) |
| 2 | 20 slow calls, never more than 8 at once | `test_never_more_than_8_at_once` | peak exactly **8**; 0.31 s (2.37 s before) |
| 3 | UI in finish order, history in the model's order | `test_results_reach_the_ui_as_they_finish`, `test_the_history_keeps_the_models_order` | pass |
| 4 | A failing tool or broken arguments get `error:`, the others run | `test_a_failing_tool_does_not_stop_the_others`, `test_broken_arguments_become_an_error_result` | pass (before: no `error:` prefix, and a `JSONDecodeError` crash) |
| 5 | A batch crossing the limit runs only the calls under it | `test_a_batch_crossing_the_limit_runs_only_the_calls_under_it`, `test_the_51st_call_is_not_run` | pass |
| 6 | Stop or the time limit mid-batch: nothing left running, finished calls keep their result | `test_stop_mid_batch_stops_every_tool`, `test_a_time_limit_cleans_up_the_same_way` | pass (before: one reply for three calls) |
| 7 | All existing tests still pass | `.venv/bin/pytest -q`, then in `web/`: `npm test`, `npm run typecheck`, `npm run e2e` | **215** Python, **117** unit, typecheck clean, e2e **22/22** |
| 8 | In the real containers, a batch starts one sandbox | Ubuntu PC, `./axol rebuild`, a loop of `podman ps --filter label=axol.job` while asking "Read a.md, b.md and c.md…" | the three cards appeared together; **one** sandbox (`axol-job-648dba50cdf61dfb`) the whole time |

Also checked on the Ubuntu PC: Axol answered apple, banana and cherry for the right files, and a follow-up question in the same chat ("which file had the longest word?") worked. So the history the batch left behind is valid.

How the tests were written: each new test was seen failing for its expected reason before the code changed. The exceptions are the two guards (history order, the limit), which pass on purpose and must stay green.

## 4. Heads-ups, not caused by this branch

- After `pytest -q`, Python sometimes prints `Task exception was never retrieved … BrokenPipeError` from `pump()` in `deploy/launcher/launcher.py`. It comes from the launcher tests that hang up on purpose. No test fails, but the launcher could retrieve that error so the output stays clean.
- On a fresh machine, `npm run e2e` needs `npx playwright install chromium` once. Worth a line in [Working on Axol](../Development.md)?

## How to try it

```bash
git switch main && git pull
.venv/bin/pytest tests/test_agent_limits.py -q     # 13 pass
./axol rebuild
```
In a chat: ask Axol to create three small files, then to read all three. The cards appear together, then fill in. In a second terminal, `podman ps --filter label=axol.job` shows one sandbox while it works.
