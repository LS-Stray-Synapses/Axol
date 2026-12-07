# Parallel tool calls: implementation plan

**Goal:** when the model asks for several tools in one reply, they run together (at most 8 at once), without breaking the 50-call limit, the history the model reads, the UI's events, or the Stop button.

**Architecture:** the block after `# Execute requested tools` in `run_agent` (`modules/agent.py`) changes, plus a small change in `run_turn` (`mock_server.py`). It splits the batch at the limit, announces the allowed calls, runs them as tasks under a semaphore of 8 (each through a safe call), streams each result as it finishes with `as_completed`, writes the history in the model's order, and cleans up in a `finally`. `run_turn` wraps the turn in `contextlib.aclosing`, so that cleanup runs before the turn is saved, even when Stop lands while an event is being sent.

**Tech stack:** Python 3.11+, asyncio (tasks, `Semaphore`, `as_completed`), `contextlib.aclosing`, pytest.

**Spec:** [docs/superpowers/specs/2026-12-07-parallel-tool-calls-design.md](../specs/2026-12-07-parallel-tool-calls-design.md)

## Global constraints
- **At most 8** calls run at once: a constant in `agent.py`.
- **Exact messages:**
  - a refused call's reply: `error: stopped, job limit reached` (unchanged);
  - the turn's error: `stopped: this job reached its limit of N tool calls` (unchanged, `run_turn` looks for `stopped:`);
  - a call cancelled before it finished: `error: stopped before it finished`.
- **Events unchanged:** `tool_call {id, name, args}` and `tool_result {id, name, result, is_error}`, with `id` a fresh `frontend_id` per call ([web/src/contract.ts](../../../web/src/contract.ts)). With broken JSON, `args` is `{}`.
- **Only `Exception` is caught** in the safe call, never `BaseException`.
- **`calls_run`** goes up by the number of allowed calls before they start.

## Review focus
1. **A batch that crosses the limit.** Only the calls under it run; each refused call gets a reply; the turn stops with the limit message. Test in Task 2.
2. **Stop, or the 10-minute limit, in the middle of a batch.** Every unfinished task is cancelled and awaited; finished calls keep their real result; every call has a reply in the history (which `run_turn` saves even after a Stop). Test in Task 2.
3. **Broken JSON from the model.** It becomes an error result for that call, not an "Agent error" for the turn. Test in Task 2.
4. **Results reaching the UI out of order.** The cards still match, because each call has its own id. Proved by the e2e tests in Task 3.
5. **Stop landing in `run_turn` instead of `run_agent`** (while an event is sent to the browser). `contextlib.aclosing` closes the turn at once, so its tools stop and every call is answered before `run_turn` closes the sandbox and saves the history. Checked by reading, plus `test_cancelling_a_turn_marks_the_job_stopped` and the e2e tests.

---

### Task 1: The fake model can ask for several tools at once

**Files:**
- Modify: `tests/test_agent_limits.py`

**Interfaces:**
- `FakeStream(n, calls=[(name, arguments), ...])` builds one reply with one tool call per entry: `index` 0, 1, 2…, `id` `call-<n>-<i>`, its own name and arguments. The old `FakeStream(n, tool=...)` still works (a one-call batch).
- `FakeClient.batch`: when set, the first reply asks for that batch, and the next one answers `done`.
- `SlowTools`: a fake registry of `async def` tools:
  - `sleep(seconds)` sleeps, then returns `slept <seconds>`;
  - `boom()` raises `Exception("boom broke")`;
  - it counts calls started and finished, and the peak running at once.
- `sleeps(*seconds)` builds a batch of `sleep` calls.
- An autouse fixture resets `FakeClient` before every test, so a batch can't leak into the next test.
- `new_agent(monkeypatch, tools)` is split out of `run_turn`, so the Stop tests can run the turn themselves.

- [x] **Step 1:** Write the helpers.
- [x] **Step 2:** Run `.venv/bin/pytest tests/test_agent_limits.py -q`. Expected: the 4 existing tests still PASS.
- [x] **Step 3:** Commit: "Tests: the fake model can ask for a batch of tools, and the fake tools can be slow".

### Task 2: The calls in one reply run together

**Files:**
- Modify: `modules/agent.py`, `mock_server.py` (`run_turn` closes the agent's turn with `contextlib.aclosing`)
- Test: `tests/test_agent_limits.py`

**Interfaces:**
- `run_agent` keeps its signature and its events. Module constants `MAX_PARALLEL_TOOLS = 8` and `STOPPED = "error: stopped before it finished"`.
- `card_args(arguments) -> dict`: the arguments for a tool's card, `{}` when the JSON is broken or isn't an object.
- `Agent.safe_call(call, tools) -> (text, is_error)`: never raises except for cancellation.

- [x] **Step 1:** Write the tests:
  - `test_two_slow_tools_take_about_as_long_as_one`: two `sleep(0.5)` in one reply; the turn takes under 0.8 s.
  - `test_the_history_keeps_the_models_order`: sleeps of 0.3, 0.1 and 0.2 s; the `tool` messages are in the order of the `tool_calls` above them.
  - `test_results_reach_the_ui_as_they_finish`: same batch; every `tool_call` event comes before any `tool_result`, and the `tool_result`s come in finish order (0.1, 0.2, 0.3).
  - `test_a_failing_tool_does_not_stop_the_others`: `sleep`, `boom`, `sleep`; `boom` gets an `error:` reply marked `is_error`, the others get their real text.
  - `test_broken_arguments_become_an_error_result`: one call with arguments `'{"seconds": 0.1'`; its reply starts with `error:`, its `tool_call` event has `args == {}`, the other call runs, and the last event is `done`.
  - `test_a_batch_crossing_the_limit_runs_only_the_calls_under_it`: `max_tool_calls=3`, a batch of 5; 3 calls run, the last 2 replies are `error: stopped, job limit reached`, every call has a reply, and the last event is the limit message.
  - `test_never_more_than_8_at_once`: 20 `sleep(0.1)`; the peak is exactly 8.
  - `test_stop_mid_batch_stops_every_tool`: one `sleep(0.05)` and two `sleep(1)`; cancel the turn after 0.2 s. Then: the cancellation still reaches the caller, no tasks are left behind (`asyncio.all_tasks()`), no tool finishes afterwards (wait 1.2 s and check), the fast call keeps its real reply, and the other two get `error: stopped before it finished`.
  - `test_a_time_limit_cleans_up_the_same_way`: one `sleep(1)` and one `sleep(0.05)`, with the turn run inside `asyncio.timeout(0.2)`. Then: `TimeoutError` is raised, only the fast call finishes (wait 1 s and check), its reply is its real text, and the slow one gets `error: stopped before it finished`.
- [x] **Step 2:** Run `.venv/bin/pytest tests/test_agent_limits.py -q`. Expected: 7 of the new tests FAIL for the right reason (too slow, wrong order, a crash on bad JSON, tools left running), not because of a typo. The 2 guards (history order, the limit) already pass and must stay green.
- [x] **Step 3:** Change the block after `# Execute requested tools`:
  0. add `card_args` and `Agent.safe_call` (`json.loads` inside the `try`; any `Exception` becomes `error: <kind>: <message>`);
  1. split the batch (lesson 3) and add the allowed count to `calls_run`;
  2. yield a `tool_call` for each allowed call, each with its own `frontend_id`;
  3. run the calls as tasks under the semaphore, each through a safe call around `self.call_tool`, and yield each `tool_result` as it finishes (`as_completed`);
  4. in `finally`, cancel and await the unfinished tasks, and write the history in the model's order: allowed replies, then refusals;
  5. if any were refused, yield the limit error and return.
- [x] **Step 4:** Run `.venv/bin/pytest -q`. Expected: all PASS (206 before, plus 9), including `test_the_51st_call_is_not_run`.
- [x] **Step 5:** Commit: "The tool calls in one reply run together, at most 8 at once".
- [x] **Step 6:** In `run_turn`, wrap the turn in `contextlib.aclosing`. Run `.venv/bin/pytest -q`: 215 pass. Commit: "A stopped turn closes the agent before it is saved, so its tools stop first".

### Task 3: Everything still works, UI included

**Files:** none changed (fix anything that breaks).

- [x] **Step 1:** Run `.venv/bin/pytest -q`, then in `web/`: `npm test`, `npm run typecheck`, `npm run e2e`. Expected: everything passes. (2026-12-07: 215 Python, 117 unit, typecheck clean, e2e 22/22.)
- [x] **Step 2:** Run `./axol rebuild`. Ask Axol to read several files at once: all the cards appear, then fill in. (2026-12-07, on the Ubuntu PC, since the containers can't be built on the development Mac: three `read_file` cards appeared together, each with its own file's text, and a follow-up question in the same chat worked.)
- [x] **Step 3:** While it runs, `podman ps --filter label=axol.job` shows **one** sandbox for the job. (Only `axol-job-648dba50cdf61dfb`, the whole time.)

### Task 4: Prove it and write it down

**Files:**
- Create: `docs/Reviews/2026-12-07 Parallel tool calls.md`
- Modify:
  - the spec's status: done;
  - `docs/Tasks/Task B - parallel tool calls.md` (its status);
  - `docs/Roadmap.md` ("Next pieces").

- [x] **Step 1:** Go through the spec's "Done when" 1 to 8, writing each command and what it showed.
- [x] **Step 2:** Update the status lines and the Roadmap.
- [x] **Step 3:** Write the review note for Lenos: what changed, the choices (`as_completed`, the cap of 8, the stopped text), and the proof.
- [x] **Step 4:** Commit: "Docs: parallel tool calls are done, with the proof".