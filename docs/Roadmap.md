---
status: accepted
owner: Lenos
tags: [index, roadmap]
---
# Roadmap and handoff

Where every planned feature is written down, what's done, what's in progress, and what you
need to know to pick the work up. **Updated 2026-11-29.** Keep this page current when a task
or project changes state.

## Continue from here

**1. Get it running** (README, "Run it for development", in the repo root):
- `pip install -r requirements.txt -r requirements-dev.txt` (new since November: `argon2-cffi`).
- Run the harness with **`AXOL_JOBS=local`**. Without it, file tools need the launcher (`./axol start` sets that up).
- The first start prints a one-time link for the first admin account.
- Checks:
  - `.venv/bin/pytest -q` (206 tests);
  - from `web/`: `npm run typecheck`, `npm test` (117), `npm run e2e` (22).

**2. Catch up on what changed** (all on `main`, not reviewed by Stefanos yet):
1. [Accounts](Architecture/Accounts.md), then [ADR-0006](Decisions/ADR-0006-accounts.md): logins and each person's own space.
2. [Sandboxes](Architecture/Sandboxes.md), then [ADR-0007](Decisions/ADR-0007-job-sandboxes.md): where the agent's tools run now.
3. "Decisions made while building" and "Changes for anyone working on the backend" on this page.

**3. Pick the next piece.** Suggested order, smallest and most needed first:

| Next                                                                                                                                      | Ready to build?                               | Start with                                                                                                                                                                |
| ----------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [Task A](#task-a-never-send-the-model-more-than-its-context-window): never send the model more than its window (a full chat breaks today) | yes: problem, fix and tests are written below | the tests listed in it, in a new `tests/test_context.py`. **Decide with Lenos first:** count with llama.cpp's `/tokenize` or estimate (he prefers numbers from llama.cpp) |
| [Task B](#task-b-run-a-batch-of-tool-calls-really-in-parallel): run a batch of tool calls in parallel                                     | yes, as above                                 | its tests, in `tests/test_agent_limits.py`, next to the limit tests                                                                                                       |
| `./axol tune`, stage 1 ([below](#two-tracks-that-run-alongside-the-projects))                                                             | needs a spec                                  | a spec: what it tries, measures and chooses is in the design, §12, "Track: fitting every machine"                                                                         |
| Project 3, part 2: internet jobs ([below](#project-3-parts-2-to-4))                                                                       | needs a spec, and decisions                   | a spec, from [what's next](Architecture/Sandboxes%20-%20next.md), steps 1–4; the egress-filter mechanism is Lenos's to decide                                                                                     |

**4. How a piece of work goes** (as part 1 did):
1. **Spec** in `superpowers/specs/<date>-<name>-design.md`: what and why, the options, "Done when". Model: [the part-1 spec](superpowers/specs/2026-11-26-job-sandboxes-part1-design.md).
2. **Plan** in `superpowers/plans/<date>-<name>.md`: tasks, each with its tests first, exact messages and flags. Model: [the part-1 plan](superpowers/plans/2026-11-26-job-sandboxes-part1.md). Tick its boxes as you go.
3. **Build** task by task: tests first, then the code; one commit per task.
4. **Prove and write it up:**
   - run its "Done when" in the real containers (`./axol start`);
   - write a guide in `Architecture/`, an ADR for a big choice, and the [Threat Model](Architecture/Threat%20Model.md) rows;
   - add a review note in [Reviews](Reviews/), so the other person knows what to check.
5. **Update this page:** the status table, and the task or project's state.

A new design question (anything in the design's §13, "Decided by Lenos") is decided with Lenos, and its answer goes into the spec or an ADR.

> [!note] Links to code
> Links like `../modules/jobs.py` point outside the vault (the vault is only `docs/`), so
> Obsidian can't open them. They work on GitHub and in VS Code.

## Where things are written down

| Document | What it holds |
|---|---|
| [Secure Axol](Architecture/Secure%20Axol.md) | The direction in plain words, and the road table |
| [The design doc](superpowers/specs/2026-11-23-containerization-security-design.md) | **The source of truth for the roadmap.** Every project and feature (§12), the decisions made (§13), limits, job records and resume (§7), the GPU server (§8), safe evolution (§9) |
| [Use Cases](Architecture/Use%20Cases.md) | About 45 use cases (training, model swaps, coding, long jobs, others' work) checked against the design, and the gaps G1 to G9 |
| `superpowers/specs/` | One design per project or part: what and why |
| `superpowers/plans/` | One plan per project or part: tasks, the tests for each, exact messages and flags |
| [Architecture](Architecture/Overview.md) | One note per component: [Containers](Architecture/Containers.md), [Accounts](Architecture/Accounts.md), [Threat Model](Architecture/Threat%20Model.md) and more |
| [Decisions](Decisions/README.md) | ADRs: why each big choice was made |

The work goes **spec → plan → build task by task, tests first**. A plan's ticked boxes show
how far it got.

## Status at a glance

| #   | Project                                                         | Status                                                             | Where                                                                                                                                                                                                                    |
| --- | --------------------------------------------------------------- | ------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 1   | Containers                                                      | ✅ done, on `main`                                                  | [Containers](Architecture/Containers.md), [ADR-0005](Decisions/ADR-0005-containers.md)                                                                                                                                   |
| 1b  | `./axol` (setup, start, update…)                                | ✅ done, on `main`                                                  | README, [Containers](Architecture/Containers.md)                                                                                                                                                                         |
| 2   | People and logins                                               | ✅ done, on `main` (**not reviewed by Stefanos yet**)               | [Accounts](Architecture/Accounts.md), [ADR-0006](Decisions/ADR-0006-accounts.md), [spec](superpowers/specs/2026-11-25-people-and-logins-design.md), [plan](superpowers/plans/2026-11-25-people-and-logins.md)            |
| 3   | Job sandboxes                                                   | 🔶 **part 1 of 4 done** (2026-11-29, on `main`); parts 2 to 4 next | [Sandboxes](Architecture/Sandboxes.md), [ADR-0007](Decisions/ADR-0007-job-sandboxes.md), [spec](superpowers/specs/2026-11-26-job-sandboxes-part1-design.md), [plan](superpowers/plans/2026-11-26-job-sandboxes-part1.md) |
| 4   | GPU server                                                      | outline only                                                       | design §8, §12                                                                                                                                                                                                           |
| 5   | Watchdog and recovery                                           | outline only                                                       | design §7, §10, §12                                                                                                                                                                                                      |
| 6   | Safe evolution                                                  | outline only                                                       | design §9, §12                                                                                                                                                                                                           |
| 7   | The desktop app                                                 | outline only                                                       | design §11, §12                                                                                                                                                                                                          |
| 8   | Windows and macOS (**the last goal**)                           | outline only                                                       | design §12, project 8                                                                                                                                                                                                    |
| —   | Track: fitting every machine (`./axol tune`, a settings screen) | planned; stage 1 can start any time                                | design §12, below                                                                                                                                                                                                        |
| —   | Track: managing the context                                     | the meter ✅; task A next; the method is left open                  | design §12, below                                                                                                                                                                                                        |

### What's on `main` since 2026-11-25
- **Projects 2 and 3 (part 1) were merged into `main` on 2026-11-29**, without a separate review, so that work can carry on from `main`.
- They are Lenos's work. Stefanos co-owns the backend, so **please review them on `main`** and push back where you disagree. A good order:
  1. [Accounts](Architecture/Accounts.md) and [ADR-0006](Decisions/ADR-0006-accounts.md);
  2. the part-1 [spec](superpowers/specs/2026-11-26-job-sandboxes-part1-design.md);
  3. the "Decisions made while building" list below.
- To see the changes themselves: `git log 17c938b..main`.
- **Updating an existing install (the server) to this:** run `./axol update`, **then `./axol start` once**.
  - `update` runs the *old* `./axol`, which was already loaded before the pull and doesn't know the launcher yet.
  - `start` then builds the sandbox image, starts the launcher, and restarts the harness with its socket.
  - If no account exists yet, `start` prints the one-time link for the first admin.

## Project 3, part 1: the sandbox and the launcher

The agent's file tools now run in a **throwaway container per job** (one job = one turn).
That container:
- has no network;
- sees only that person's folder;
- is started by a small host **launcher** that accepts nothing but "profile X for job Y and user Z".

| Task | Status | Commits |
|---|---|---|
| 1. Split the file tools from the memory tools | ✅ | `47c88ef..f06b97d` |
| 2. The sandbox tool server (MCP) and its image | ✅ | `..e72e438`, plus `3e25881` (tools never crash) |
| 3. The launcher (checks, limits, cleanup, sweep) | ✅ | `..d749637` |
| 4. The job runner in the harness | ✅ | `..050ea65` |
| 5. Turns become jobs (records, 50 tool calls, 10 minutes, modes) | ✅ | `..02978fb` |
| 6. Wire it into `./axol` and compose | ✅ (proven in the real containers) | `..6d51b75`, plus the log fix |
| 7. Prove it in the real containers, and write it up | ✅ | the proof is in [Sandboxes](Architecture/Sandboxes.md), "Proven" |

**Task 6 in short:**
- `./axol start` builds the sandbox image when it's missing;
- it installs and starts the launcher as a **systemd user service** (`axol-launcher.service`), waits until it answers, then starts compose;
- compose gives the harness `AXOL_JOBS: sandbox` and mounts the launcher's socket folder **read-only** at `/run/axol`;
- `stop` runs in reverse order;
- `status` and `doctor` report the launcher;
- `update` restarts the launcher when its files change.

**Task 7:** the spec's "Done when" checklist was run in the real containers (2026-11-29), and written up in [Sandboxes](Architecture/Sandboxes.md), [ADR-0007](Decisions/ADR-0007-job-sandboxes.md) and the [Threat Model](Architecture/Threat%20Model.md) (rows 17 to 21).

### Decisions made while building
These are the places where the build added to or changed the plan, with the reason for each.

- **Pinning:** the sandbox image's base is pinned **by digest**; the harness image still uses a tag. *To do: pin the harness the same way.*
- **Podman's own backstop:** the launcher also passes `--timeout 600` to `podman run`, so podman itself kills the sandbox if the launcher dies.
- **Size limits:**
  - `read_file` refuses files over **50 KB**, because the model's context is 8K tokens;
  - the harness refuses any single sandbox message over **1 MB** and ends that job, so one sandbox can't fill the shared harness's memory;
  - the launcher's 64 KB read size is only how much it copies per read, not a limit.
- **Tools never raise.** Every failure comes back as text starting with `error:`, which the model can act on. The UI shows those results as red cards: the agent sets `is_error` from that prefix.
- **Sandbox errors are worded so the model can act on them:**
  - `error: the sandbox couldn't start: …` (at start);
  - `error: the sandbox stopped: …` (after a working start).
- **How the harness holds the sandbox:** the session lives in a task of its own (`SandboxFiles._hold`), because anyio task groups must be entered and left in one task, and the model may call tools in parallel.
- **Fixed in the launcher:** `proc.wait()` could hang forever when the sandbox's output was unread, so the place was never freed. It now uses `communicate()` with a 10 s limit, and there's a test for it.
- **Sandboxes are started with `--log-driver none`** (found in the real run, 2026-11-29). A sandbox's output is the MCP traffic: file names and contents. Podman's default log driver (journald) was copying every line into the system journal. The journal now gets only the lifecycle events (create, start, died, remove).
- **Task 6 changes to the plan:**
  - `axol.service` uses `Wants=` and `After=` the launcher, **not** `Requires=`. Tested: with `Requires=`, a launcher crash and auto-restart, or `update`'s restart, also restarts all of Axol (compose down and up) mid-chat. A launcher outage is already reported per job as an error.
  - The launcher runs from the repo on the host, so its files are **not** an image input. `deploy/launcher/` and `deploy/axolctl.py` (the launcher imports from it) trigger a launcher restart instead.
  - The launcher's unit makes the socket folder before starting (`ExecStartPre`). After it stops, it removes every `label=axol.job` container (`ExecStopPost`, measured at 0.19 s).

### Open points after part 1
- **Startup time:** measured ten times in the real containers, a median of **0.86 s** from asking to the first answer (sandbox start, MCP handshake, the call); later calls take about 1 ms. The aim was 1.5 s. (In development it was 2.6 s.)
- **The 50-tool-call stop** was also seen live (2026-11-29): the model asked for 51 reads in one reply, 50 ran, the 51st got `error: stopped, job limit reached`, and the job was recorded `stopped` with 50 calls.
- **An oversized launcher request** was refused but not logged; found in the proof and fixed.
- **Pinning:** the harness image still uses a tag; pin it by digest, as the sandbox is.
- **The time server:** it still runs in the harness. It moves into sandboxes with the other MCP servers in part 2.

## Small tasks, ready to pick up

Found while using Axol on 2026-11-29. Each is independent of the projects and can be done
whenever. Write the tests first.

### Task A: never send the model more than its context window
**What happened.** Asked to read a 6.7 KB file 30 times, the model asked for 29 reads in one
reply. All 29 results were then sent back to it: **63,460 tokens** against a window of
**8,192**. llama.cpp refused, and the UI showed the raw `BadRequestError`.

Worse, the results stay in the chat's saved history, which is sent with every message. So that
**chat failed on every message after that**, and could only be deleted. Any long chat hits the
same wall sooner or later: nothing today keeps the request inside the window.

**Proposed fix:**
- **Know the window.** `ModelConfig` gets `context_tokens` (default 8192). For the local model,
  compose passes the harness the same `.env` value llama.cpp is started with (`AXOL_CTX_SIZE`),
  so the two can't drift apart.
- **Fit before every model call** (a new `modules/context.py` with one function, `fit(messages, budget)`):
  - estimate the tokens from the characters, on the safe side;
  - keep back room for the tool list and for the model's thinking and answer;
  - first, replace the **oldest tool results** with a note the model can read: `[left out to fit
    the model's context: 6,700 characters. Call the tool again if you need it.]`;
  - if that's not enough, drop the **oldest whole turns**: a turn always goes complete, never half;
  - **never drop** the system prompt or the current message;
  - every tool call keeps its reply, so the history stays valid.
- **Only what's sent is fitted.** The saved history stays whole, so a chat that's already too
  big works again.
- **If the server still refuses** (the estimate was off): try once more with half the room, then
  stop with a readable message, not the raw error.

**Tests:** a history that fits is sent unchanged; the oldest results go first and the newest
is kept; every call still has its reply; the saved history isn't changed; old turns go whole;
the agent sends the fitted copy; a context error from the server becomes a readable message.

### Task B: run a batch of tool calls really in parallel
**What happens now.** A model may ask for several tools in one reply, and the harness then runs
them **one after another** (`modules/agent.py`, the `for` loop after "Execute requested tools").
Fine for file reads (about 1 ms each in a warm sandbox), slow for anything that waits:
web fetches in part 2, long tools, other MCP servers.

**Proposed fix:**
- run a batch **concurrently**, at most 8 at a time (an `asyncio.Semaphore`);
- **the 50-call limit counts before running**: in a batch that would cross it, only the calls
  under the limit run, and every other call gets `error: stopped, job limit reached`;
- send each result to the UI **as it finishes**, but add them to the history **in the model's
  order**;
- one tool failing or raising mustn't stop the others; each gets its own `error:` reply.

The sandbox side is ready: `SandboxFiles` keeps one MCP session in a task of its own, its start
is behind a lock, and calls from several tasks share it. A test from part 1 checks that parallel
calls start only one sandbox.

**Tests:** two slow tools in one reply take about as long as one; the replies are in the model's
order; a raising tool doesn't stop the others; a batch crossing the limit runs only the calls up
to it.

## Two tracks that run alongside the projects

Both were asked for on 2026-11-29. The details are in the design (§12, after project 8).

**Fitting every machine.** The laptop (8 GB) and the server (16 GB) need different model
settings, and today the only one is a guess in `./axol setup` ("8192 fits 8 GB").
- **Stage 1, any time:** `./axol tune` measures candidates on this machine and writes the best
  to `.env`, keeping the whole results table. It tries context size, KV cache type, batch sizes
  and parallel slots. It measures whether each loads, the VRAM headroom, the speed with a short
  and a full context, and the time to the first token. It picks **the largest context that
  still meets the floors**: 15 tokens/s, the first token within 20 s, 1 GB of VRAM free.
  - *Tests:* the choosing rule on recorded laptop and server measurements; parsing `nvidia-smi`;
    `.env` writing; one opt-in test on the real GPU.
- **Stage 2, with project 4:** an admin **settings screen** shows this machine's GPU, the values
  in use and the last results. It can re-tune or apply a choice through the GPU server. The
  harness itself never restarts the model: it can't start containers.

**Managing the context.** *How* is left open on purpose. It may be compacting (summaries),
leaving things out (old tool results, old turns), handing a sub-task to a new agent with a fresh
context that returns only its result, or retrieval; probably a mix, measured per model.

The simple implementation comes first:
1. **The meter** ✅ (2026-11-29): a ring next to Send that fills as the chat grows,
   amber at 70% and red at 90%. Pressing it shows the numbers (`976 of 8,192 tokens · 12%`) and
   what the model read and wrote. The numbers come from llama.cpp itself (`usage` on every call, the window from
   `/props`).
2. **Never overflow:** task A above.

The rest waits until we know more. The window each machine can afford comes from `./axol tune`.

## Project 3, parts 2 to 4

Step by step, with direction and reasons: [Job sandboxes: what's next](Architecture/Sandboxes%20-%20next.md).


| Part | What | Notes |
|---|---|---|
| 2 | **Internet jobs:** an internet profile with an egress filter, a `research` tool, and the automatic split of a mixed task into a researcher job (internet, no files) and a files job (files, no internet), with the handoff text shown in the UI and a **"Send"** gate. MCP servers move into sandboxes. | **Lenos's wish (2026-11-26):** the handoff should eventually go through **automatically, with checks** (automated rules, or a second model reviewing the text), instead of a person pressing Send. Start with the human gate. |
| 3 | **Undo:** checkpoints, history and trash, "undo this job". The append-only audit log and a UI to read it. | |
| 4 | **Delegation and secrets:** delegation only narrows permissions; the secret broker; jobs that touched the internet can't write memory. | |

These are planned in project 3, but they need something else built first:
- **Disk quotas** (G6): enforced by the operating system per user, before any profile that can write a lot (running code, downloads).
- **Files in and out of jobs by reference:** the model sees `report.pdf, 3.2 MB` and a preview, never the bytes. Uploads land in an inbox, outputs in an outbox the UI offers to download, and a web job's outbox is mounted read-only into the next files job. *Needs first:* quotas, size limits per profile, and file-type checks. See design §12, project 3.

## Projects 4 to 8, and the gaps they must close

| Project | What (design §12) | Also planned for it |
|---|---|---|
| 4. GPU server | its own service, an approved model list, then swapping, then several workers; a fair queue; readiness and ETA; checksums before loading; other backends (Ollama, APIs) | **GPU leases** (G1): the GPU server stays the only owner of the GPU and lends it to a training job. **Adapters** as units (G3). |
| 5. Watchdog and recovery | detectors; retry → fallback → stop and report; last-known-good; snapshots; resume interrupted jobs without repeating side effects (§7.1); kill switch; off-machine backups; updates with rollback | **Pausing a demanding job** so someone else's work runs, then continuing it (§7.2), on the same resume mechanism. The automatic pause policy needs project 4's queue. Scheduled jobs (G7), proposed here. |
| 6. Safe evolution | plugin trust levels, a sandboxed plugin host, a versioned adjustable layer, safety tests as a gate, benchmarks, approval, rollback | A **model lifecycle** (G2: candidate → approved → live → retired). **Trained models owned like their data** (G4, design §6). |
| 7. The desktop app | an app window with a loading screen, connect-to-server or run-locally, an installer | the settings screen's home, if not earlier |
| 8. Windows and macOS (**the last goal**) | Axol installs and runs on both. Podman runs containers in a Linux VM on each; the launcher could live in that VM, so the walls stay as on Linux. The GPU: CUDA through WSL2 on Windows; Metal on Mac, where containers can't use the GPU directly, so native llama.cpp (weaker walls) or libkrun's GPU passthrough is decided by measuring. Services, paths, and an `axol.cmd`. CI for both | the tuning track, with a GPU probe per system |

Two gaps are already rules everywhere:
- **Only GGUF and safetensors model files** are ever loaded (G9, design §5.3 item 5).
- **The threat model** is updated at the end of every project.

Two gaps have no project yet:
- **G5:** package installs for code jobs, through an egress filter or a local mirror.
- **G8:** previews of a web app running in a sandbox, forwarded only to its owner.

Their likely home is the code profile (project 3, after part 2). See [Use Cases](Architecture/Use%20Cases.md).

## Not decided yet
- **How Macs run the model** (project 8): native llama.cpp with Metal, or a container with libkrun's GPU passthrough. Measure first.
- **Trusted projects** that may combine internet and files, with approval (design §6, "later").

## Changes for anyone working on the backend
These were made on the two branches; read them before coding:

- **An account is always required**, in development too. The first `uvicorn` start prints a setup link.
- **New dependency:** `argon2-cffi` (password hashing). Run `pip install -r requirements.txt`.
- **`AXOL_JOBS=local`** is needed to run the harness outside containers. The default is `sandbox`, which needs the launcher. Any other value is refused at start. The browser tests set `local` themselves.
- **The tools:**
  - [modules/file_tools.py](../modules/file_tools.py) has the four file tools. It ships **alone** in the sandbox image, so it may import only `pathlib` and `.paths`; a test checks that.
  - Memory has its own tools in [modules/memory_tools.py](../modules/memory_tools.py), and always stays in the harness.
  - [modules/jobs.py](../modules/jobs.py) holds `JobTools`, `SandboxFiles` and the launcher session. [modules/job_records.py](../modules/job_records.py) holds the `jobs` table in `axol.db`.
- **The tool rule:** never raise; return text, starting with `error:` when something went wrong.
- **Limits:** per job, 50 tool calls and 10 minutes. `read_file` reads at most 50 KB. A sandbox message is at most 1 MB.
- **The launcher** ([deploy/launcher/launcher.py](../deploy/launcher/launcher.py)) runs on the host, stdlib only, and never takes a path, image, flag or mount from the harness. Its profiles are in [deploy/launcher/profiles.json](../deploy/launcher/profiles.json).
- **Usage:** every model call asks for usage (`stream_options.include_usage`). The turn's
  `done` event carries `usage`:
  - `input_tokens` and `output_tokens`, over all its calls;
  - `context_tokens`, the fullest the window got;
  - `context_window`, from llama.cpp's `/props`.

  Both context fields are optional, for servers that don't report them.
- **`./axol rebuild` and `./axol update` recreate the containers** (`--force-recreate`).
  Until 2026-11-29 they built the new image, but podman-compose kept running containers on
  the old one, so an update changed nothing until the next stop and start.
- **The harness image has only `requirements.txt`.** The dev venv also has the test tools
  (`requirements-dev.txt`, which brings `httpx`), so a module that imports one of those passes
  every test but crashes the container. That happened once (2026-11-29), so build and start the
  image after adding an import.
- **Test counts on 2026-11-29:** Python 206, UI 117, browser 22. See the README's "Checks".
