# Job sandboxes, part 1: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the agent's file tools run in a throwaway, network-less container per job, holding only the job owner's folder. The container is started by a host launcher that accepts nothing but "profile X for job Y and user Z".

**Architecture:**
- **The tools:** the file tools are split out of `LocalTools` into `FileTools`. A small MCP server (`modules/sandbox_server.py`) serves them over stdin and stdout inside the `axol-sandbox` image.
- **The launcher:** `deploy/launcher/launcher.py` (stdlib only, run by systemd) listens on a unix socket. It checks one JSON start line, runs `podman run` from its own `profiles.json`, then only copies bytes.
- **The harness:** a job runner (`modules/jobs.py`) opens the sandbox lazily, at the first file-tool call, and speaks MCP to it through the socket. Each turn gets a job record and limits.

**Tech stack:** Python 3.14, asyncio/anyio, `mcp==2.3.0` (client and server), sqlite3, rootless Podman 5.7, systemd user services.

**Spec:** [docs/superpowers/specs/2026-11-26-job-sandboxes-part1-design.md](../specs/2026-11-26-job-sandboxes-part1-design.md)

## Global constraints
- **The launcher never takes a path, image, flag or mount from the harness.** Its request is exactly `{"start": {"job", "user", "profile"}}`, and any other key is refused.
- **Sandbox run flags** for the `files` profile:
  - `--rm -i --network none --read-only --tmpfs /tmp:size=64m`;
  - `--cap-drop ALL --security-opt no-new-privileges`;
  - `--userns keep-id:uid=10001,gid=10001 --memory 512m --cpus 1 --pids-limit 64`;
  - `--label axol.job=<job>`, `--name axol-job-<job>`;
  - one mount: `<workspace>/<user>:/workspace`.
- **Caps and limits:**
  - 2 sandboxes per user and 4 in total;
  - a sandbox time limit of 600 s (the launcher);
  - per job, 50 tool calls and 600 s (the harness).
- **User id:** `^[0-9a-f]{16}$`, and the folder must already exist; the launcher never creates folders. **Job id:** `^[0-9a-f]{16}$`.
- **No silent fallback.** If the sandbox can't start, the tool result is `error: the sandbox couldn't start: <reason>`.
- **Modes:** `AXOL_JOBS=sandbox` (the default) or `local`. Local mode prints `[jobs] local mode: tools run without a sandbox` at start.
- **Exact messages:**
  - `stopped: this job reached its limit of 50 tool calls`
  - `stopped: this job reached its time limit of 10 minutes`
  - `busy: you already have 2 jobs running`
  - `busy: Axol is running 4 jobs, try again in a moment`
- **Pinning:** the sandbox base image is the same `python:3.14-slim` digest as `deploy/harness/Containerfile`, with `mcp==2.3.0`.
- **The launcher** uses Python's standard library only. Its socket is `$XDG_RUNTIME_DIR/axol/launcher.sock`, in a folder with mode 0700; the harness sees it at `/run/axol/launcher.sock`.
- **Commits** are in Lenos's name, with no co-author lines and no mention of Claude.

## Review focus
1. **A request line that is huge, not JSON, or missing the newline.** The launcher reads at most 4 KiB, answers `{"error": …}` and closes the connection, without crashing or leaking a container. Test in Task 3.
2. **The harness disconnects during `podman run` start-up.** The container is still removed: the launcher runs `podman rm -f axol-job-<job>` in a `finally`. Test in Task 3, with a fake spawn that records the cleanup.
3. **A model that calls file tools in parallel within one turn.** Both calls share one sandbox; it isn't started twice (a lock around the lazy start). Test in Task 4.
4. **A turn cancelled by the browser (stop button or tab closed) while a sandbox runs.** The job is marked `stopped` and the socket is closed. Test in Task 5.
6. **A huge tool result** (found 2026-11-28, Lenos asked about a 1 GB result). `read_file` refuses files over 50 KB with `error: <name> is <size>, too big to read whole` (the model's 8K context can't use more), and the harness's sandbox transport refuses any single message over 1 MB and ends the job, so one sandbox can't exhaust the shared harness's 1 GB. Tests: in Task 1's file (`test_a_big_file_is_refused_with_its_size`) and Task 4 (`test_an_oversized_sandbox_message_ends_the_job`).
5. **The UI's own `workspace.read`/`workspace.list` in sandbox mode** still work from the harness. The existing tests in `tests/test_api.py` keep passing with `AXOL_JOBS=sandbox` and no launcher, because those aren't agent tools.

---

### Task 1: Split the file tools from the memory tools

**Files:**
- Create: `modules/file_tools.py`, `modules/memory_tools.py`
- Modify: `modules/local_tools.py`, `modules/userspace.py`
- Test: `tests/test_local_tools.py` (unchanged and still passing), `tests/test_file_tools.py`

**Interfaces:**
- Produces:
  - `FileTools(workspace: Path)` with `list_files() -> str`, `read_file(filename) -> str`, `write_file(filename, content) -> str`, `delete_file(filename) -> str`, and `registry() -> dict[str, Callable]`.
  - `FILE_TOOL_SCHEMAS: list[dict]`, the four schemas moved unchanged from `LocalTools.tool_schemas()`, and `FILE_TOOL_NAMES = ("list_files", "read_file", "write_file", "delete_file")`.
  - `MemoryTools(memory_file: Path, source: str = "")` with `load_memory()`, `save_memory(fact)`, `registry()`, `schemas()`.
  - `LocalTools` keeps its constructor and methods by composing both, so existing callers and tests don't change.
  - `UserSpace.memory(source: str = "") -> MemoryTools`.
- `file_tools.py` imports only `pathlib` and `from .paths import PathError, confined`, because it ships alone in the sandbox image.

- [x] **Step 1:** Write `tests/test_file_tools.py`:
  - `test_file_tools_have_only_the_four_file_tools`: `set(FileTools(ws).registry()) == set(FILE_TOOL_NAMES)`, and the schema names equal `FILE_TOOL_NAMES`.
  - `test_file_tools_import_nothing_but_paths`: parse `modules/file_tools.py` with `ast`; its imports are a subset of `{"pathlib", ".paths"}`.
  - `test_memory_tools_offer_only_save_memory`: `set(MemoryTools(p).registry()) == {"save_memory"}`.
- [x] **Step 2:** Run `.venv/bin/pytest tests/test_file_tools.py -v`. Expected: FAIL (module not found).
- [x] **Step 3:** Move the file methods and schemas into `FileTools`, and the memory methods into `MemoryTools`. `LocalTools` delegates to both: its `tool_registry()` and `tool_schemas()` are the union in today's order, and its `source` property passes through to the memory tools. Add `UserSpace.memory()`.
- [x] **Step 4:** Run `.venv/bin/pytest -q`. Expected: all pass (118 before, plus 3).
- [x] **Step 5:** Commit: "File tools and memory tools are separate (the file tools will run in a sandbox)".

### Task 2: The sandbox tool server and its image

**Files:**
- Create: `modules/sandbox_server.py`, `deploy/sandbox/Containerfile`
- Modify: `.containerignore`
- Test: `tests/test_sandbox_server.py`

**Interfaces:**
- Consumes: `FileTools`, `FILE_TOOL_NAMES` (Task 1).
- Produces: `python -m modules.sandbox_server` (in the repo) or `python -m axol_sandbox.sandbox_server` (in the image). It's an MCP stdio server named `axol-files`, with the four file tools on the folder in `AXOL_SANDBOX_WORKSPACE` (default `/workspace`). Each tool returns `FileTools`' text unchanged. It imports `from .file_tools import FileTools`, so it works in either package.
- The image `localhost/axol-sandbox:latest`:
  - `COPY modules/paths.py modules/file_tools.py modules/sandbox_server.py /app/axol_sandbox/`, plus an empty `__init__.py`;
  - `pip install mcp==2.3.0`;
  - `USER 10001:10001`, `WORKDIR /app`;
  - `ENTRYPOINT ["python", "-m", "axol_sandbox.sandbox_server"]`;
  - build with `podman build -f deploy/sandbox/Containerfile -t axol-sandbox .`
- `.containerignore` adds `!deploy/sandbox/`. The harness image doesn't copy it, so nothing changes there.

- [x] **Step 1:** Write `tests/test_sandbox_server.py`. It starts the server with `mcp.client.stdio.stdio_client(StdioServerParameters(command=sys.executable, args=["-m", "modules.sandbox_server"], env={…, "AXOL_SANDBOX_WORKSPACE": str(ws)}))`, with `cwd` set to the repo.
  - `test_server_lists_exactly_the_file_tools`: the names from `list_tools()` equal `set(FILE_TOOL_NAMES)`.
  - `test_write_then_read_round_trip`: `write_file("a/b.md", "hi")`, then `read_file` returns `"hi"`, and `ws/a/b.md` exists.
  - `test_paths_outside_are_refused`: `read_file("../x")` returns text starting with `"error:"`.
- [x] **Step 2:** Run `.venv/bin/pytest tests/test_sandbox_server.py -v`. Expected: FAIL.
- [x] **Step 3:** Implement the server with `mcp.server.mcpserver.MCPServer` (tool decorator, `run("stdio")`), then the Containerfile.
- [x] **Step 4:** Run the tests: PASS. Then run `podman build -f deploy/sandbox/Containerfile -t axol-sandbox .` and `printf '' | podman run --rm -i --network none axol-sandbox`, which should exit 0 at end of input.
- [x] **Step 5:** Commit: "The sandbox: an MCP server with the file tools, and its image".

### Task 3: The launcher

**Files:**
- Create: `deploy/launcher/__init__.py` (empty), `deploy/launcher/launcher.py`, `deploy/launcher/profiles.json`
- Test: `tests/test_launcher.py`

**Interfaces:**
- Consumes: the sandbox image (Task 2), plus `deploy.axolctl.read_env` for `AXOL_WORKSPACE_PATH` from the repo's `.env`.
- Produces:
  - `Request(job: str, user: str, profile: str)` and `Refused(ValueError)`.
  - `load_profiles(path: Path) -> dict[str, dict]`. `profiles.json` holds `{"files": {"image": "localhost/axol-sandbox:latest", "network": "none", "workspace": "rw", "memory": "512m", "cpus": "1", "pids": 64, "seconds": 600}}`.
  - `parse_request(line: bytes, profiles) -> Request`: it refuses non-JSON, keys other than `start`, extra fields, and a bad job id, user id or profile.
  - `podman_args(profile: dict, req: Request, workspace_root: Path) -> list[str]`: the exact flags in Global constraints.
  - `class Launcher(profiles, workspace_root: Path, spawn=None, per_user=2, total=4, podman="podman")` with `async handle(reader, writer)` and `async sweep()`. `spawn(args) -> asyncio.subprocess.Process` is injectable; the default runs `podman`.
  - `async serve(socket_path: Path, launcher)` and `main()`.
- Protocol:
  1. Read one line of at most 4096 bytes.
  2. Check that `workspace_root/user` is an existing folder.
  3. Check the caps; a refusal answers with the exact busy messages.
  4. Spawn, and answer `{"ok": true}\n`.
  5. Relay both ways until either side closes or the profile's `seconds` run out.
  6. In `finally`, terminate the process and run `podman rm -f axol-job-<job>`.
  Every start, refusal and stop prints one line (to the journal).

- [x] **Step 1:** Write `tests/test_launcher.py`:
  - `test_podman_args_are_exactly_the_profile`: the full argument list for a sample request equals the expected list, and the only `-v` is `<root>/<user>:/workspace`.
  - `test_requests_with_anything_extra_are_refused`, parametrised over:
    - `b"nope"`;
    - `{"start": {..., "mount": "/"}}`;
    - an unknown profile;
    - user `"../etc"`;
    - an uppercase user id;
    - job `"x"`;
    - 5000 bytes with no newline.
  - `test_unknown_user_folder_is_refused`: a valid-looking id with no folder gives an `{"error"…}` answer and spawn is never called.
  - `test_end_to_end_with_a_fake_spawn`: the spawn runs `python -m modules.sandbox_server` with `AXOL_SANDBOX_WORKSPACE` set to the user folder. A client connects over the unix socket in `tmp_path`, sends start, gets ok, runs MCP `initialize` and `write_file`, and the file appears.
  - `test_caps_per_user_and_total`: with a spawn that sleeps, a 3rd start for one user gets the exact per-user message, and a 5th start overall gets the total message.
  - `test_cleanup_runs_when_the_client_vanishes`: after the client closes mid-relay, the recorded commands include `rm -f axol-job-<job>`.
  - `test_time_limit_kills_the_sandbox`: with `seconds: 1` and a spawn that sleeps 30 s, the connection closes within 3 s and cleanup is recorded.
- [x] **Step 2:** Run `.venv/bin/pytest tests/test_launcher.py -v`. Expected: FAIL.
- [x] **Step 3:** Implement with `asyncio.start_unix_server`. Create the socket folder with mode 0700 and the socket with mode 0600. `sweep()` runs `podman ps -aq --filter label=axol.job` and `rm -f`s each one. `main()` reads `.env` and `profiles.json`, runs `sweep()`, then serves.
- [x] **Step 4:** Run the tests: PASS. Run `.venv/bin/pytest -q`: all pass.
- [x] **Step 5:** Commit: "The launcher: the only part that starts containers, and only from a profile".

### Task 4: The job runner in the harness

**Files:**
- Create: `modules/jobs.py`, `modules/job_records.py`
- Test: `tests/test_jobs.py`, `tests/test_job_records.py`

**Interfaces:**
- Consumes: `FileTools`, `FILE_TOOL_SCHEMAS`, `MemoryTools` (Task 1); `Launcher` and `serve` (Task 3, used by the tests as a real launcher with a fake spawn).
- Produces:
  - `LauncherError(RuntimeError)`.
  - `@asynccontextmanager launcher_session(socket_path: Path, job: str, user: str, profile: str = "files") -> ClientSession`: it connects, sends the start line, reads the answer (raising `LauncherError(<error text>)`), then wraps the rest of the socket as MCP read and write streams (newline-delimited JSON, as in `mcp.client.stdio`) and yields an initialised `ClientSession`. Bytes already read past the answer are handed on.
  - `class SandboxFiles(socket_path, job, user)`: `async call(name, args) -> str` starts the session lazily under an `asyncio.Lock`, and `aclose()` ends it. A `LauncherError` or a failed start comes back as `error: the sandbox couldn't start: <reason>`.
  - `class JobTools(memory: MemoryTools, files)`: `files` is a `FileTools` (local) or a `SandboxFiles`. `tool_schemas()` is `FILE_TOOL_SCHEMAS` plus the memory schemas; `tool_registry()` maps file names to `files` calls and `save_memory` to memory; `tool_calls: int` counts executed calls; `aclose()`.
  - `new_job_id() -> str` (`secrets.token_hex(8)`).
  - `JobRecords(db_path: Path, clock=time.time)`: `start(job, user, conversation, profile)`, `finish(job, state, tool_calls, error="")`, `get(job) -> dict | None`, and `interrupt_running() -> int`. States: `running`, `done`, `failed`, `stopped`, `interrupted`. The `jobs` table lives in `axol.db`.

- [x] **Step 1:** Write the tests.
  - `test_job_records.py`:
    - `test_a_job_runs_then_finishes`;
    - `test_running_jobs_become_interrupted_at_start`;
    - `test_unknown_states_are_refused`.
  - `test_jobs.py`, against a real `Launcher` served on a `tmp_path` socket with the fake spawn from Task 3:
    - `test_sandbox_files_write_and_read`;
    - `test_no_sandbox_until_a_file_tool_is_called` (the spawn count is 0 after creating `JobTools` and calling `save_memory`);
    - `test_parallel_calls_start_one_sandbox` (`asyncio.gather` of two `read_file`s: the spawn count is 1);
    - `test_unreachable_launcher_gives_a_readable_error` (a missing socket: the text starts with `error: the sandbox couldn't start:`);
    - `test_refusal_text_reaches_the_model` (an unknown user folder: the text contains the launcher's reason);
    - `test_tool_names_match_the_sandbox` (the `list_tools()` names from the session equal the `FILE_TOOL_SCHEMAS` names);
    - `test_a_failed_sandbox_call_is_marked_as_an_error` (a result with `is_error` from the sandbox, or any tool text starting with `error:`, reaches the agent as an error, so the UI card shows it in red; found 2026-11-27 when MCP hid the reason for a failed write. Since then `FileTools` returns failures as `error: …` text instead of raising).
- [x] **Step 2:** Run them: FAIL.
- [x] **Step 3:** Implement. To create the table, follow the `Accounts` pattern of a short-lived connection with WAL mode.
- [x] **Step 4:** Run `.venv/bin/pytest -q`: all pass.
- [x] **Step 5:** Commit: "The job runner: file tools go to a sandbox, opened only when needed".

### Task 5: Turns become jobs (limits, records, modes)

**Files:**
- Modify: `modules/agent.py`, `modules/settings.py`, `mock_server.py`, `web/playwright.config.ts`, `README.md` (dev command)
- Test: `tests/test_agent_limits.py`, `tests/test_settings.py`, `tests/test_api.py`

**Interfaces:**
- Consumes: `JobTools`, `SandboxFiles`, `FileTools`, `JobRecords`, `new_job_id` (Task 4); `UserSpace.memory` (Task 1).
- Produces:
  - **Agent:** `Agent.run_agent(..., max_tool_calls: int | None = None)`. Before running a call once `max_tool_calls` calls have already run, it appends a `tool` message reading `error: stopped, job limit reached` for that call and each remaining one, yields `{"type": "error", "message": "stopped: this job reached its limit of 50 tool calls"}` (the number comes from the argument), and returns.
  - **Settings:** `Settings.jobs: str` (`"sandbox"` or `"local"`; anything else raises `ValueError`) and `Settings.launcher_socket: Path` (default `/run/axol/launcher.sock`, from `AXOL_LAUNCHER_SOCKET`).
  - **`run_turn`:**
    1. Create a job id and a record.
    2. Build `JobTools(t.space.memory(source=…), SandboxFiles(...) if sandbox else FileTools(t.space.workspace))`.
    3. Run the agent under `asyncio.timeout(600)`, with `max_tool_calls=50`.
    4. Map the outcome to a state: a normal end gives `done`; the limit error, a timeout or a cancellation gives `stopped`, with the time-limit message sent as an `error` event on timeout; an exception gives `failed`.
    5. In `finally`, always `aclose()` the tools and write the record with `tool_calls`.
  - **At startup:** `JobRecords.interrupt_running()`, and the local-mode warning line.

- [x] **Step 1:** Write the tests.
  - `test_agent_limits.py` monkeypatches `modules.agent.AsyncOpenAI` with a fake whose stream always asks for `list_files`:
    - `test_the_51st_call_is_not_run`: with `max_tool_calls=50`, the fake registry is called exactly 50 times, the last event is the exact error message, and every `tool_call` in the history has a `tool` reply.
  - `test_settings.py`:
    - `test_jobs_mode_defaults_to_sandbox`;
    - `test_unknown_jobs_mode_is_refused`.
  - `test_api.py` (the module server runs with `AXOL_JOBS=local`):
    - `test_a_turn_leaves_a_job_record`, using `/scenario`-free text with the model unreachable: one record in state `failed`, with the owner's id;
    - `test_cancelling_a_turn_marks_the_job_stopped`.
- [x] **Step 2:** Run them: FAIL.
- [x] **Step 3:** Implement. Set `AXOL_JOBS=local` in the `web/playwright.config.ts` harness env, and in the README's dev command.
- [x] **Step 4:** Run `.venv/bin/pytest -q`, `npm test` and `npx tsc --noEmit` in `web/` (with `PATH=~/.local/node/bin:$PATH`), and `npm run e2e`: everything passes, e2e 22/22.
- [x] **Step 5:** Commit: "Each turn is a job: a record, 50 tool calls, 10 minutes, sandbox or local".

### Task 6: Wire it into `./axol` and compose

**Files:**
- Modify: `deploy/axolctl.py`, `compose.yaml`
- Test: `tests/test_axolctl.py`

**Interfaces:**
- Consumes: `deploy/launcher/launcher.py` (Task 3) and the sandbox image (Task 2).
- Produces:
  - `LAUNCHER_UNIT = ~/.config/systemd/user/axol-launcher.service`.
  - `launcher_unit_text(repo: Path, python: str) -> str`: `Type=simple`, `ExecStart=<python> <repo>/deploy/launcher/launcher.py`, `Restart=on-failure`, `WantedBy=default.target`.
  - `unit_text(...)` gains `Requires=axol-launcher.service` and `After=axol-launcher.service`.
  - `IMAGE_INPUTS` gains `"deploy/sandbox/"` and `"deploy/launcher/"`.
  - `SANDBOX_INPUTS = ("deploy/sandbox/", "modules/file_tools.py", "modules/paths.py", "modules/sandbox_server.py")`.
  - **Commands:**
    - `setup` writes the launcher unit and runs `daemon-reload`;
    - `start` builds `axol-sandbox` if missing or on `--build`, and starts `axol-launcher.service` before compose;
    - `stop` stops it after compose;
    - `status` adds a `axol-launcher  active|inactive` line;
    - `doctor` adds checks that the sandbox image exists and the socket answers (a refused junk line counts as answering);
    - `update` restarts the launcher when `deploy/launcher/` changed.
  - **Compose:** the harness gets `AXOL_JOBS: sandbox` and the volume `${XDG_RUNTIME_DIR:?…}/axol:/run/axol`.

- [x] **Step 1:** Write the tests:
  - `test_launcher_unit_runs_the_launcher_from_the_repo`;
  - `test_axol_unit_needs_the_launcher`;
  - `test_sandbox_or_launcher_changes_need_a_rebuild`;
  - `test_compose_gives_the_harness_the_socket_and_sandbox_mode` (parse `compose.yaml` as text: the `/run/axol` mount and `AXOL_JOBS: sandbox` are present).
- [x] **Step 2:** Run them: FAIL.
- [x] **Step 3:** Implement.
- [x] **Step 4:** Run `.venv/bin/pytest -q`: all pass. Then `./axol setup --yes`, `./axol start` and `./axol status` show both containers healthy and the launcher active.
- [x] **Step 5:** Commit: "./axol runs the launcher; compose hands the harness its socket".

### Task 7: Prove it and explain it

**Files:**
- Create: `docs/Architecture/Sandboxes.md`, `docs/Decisions/ADR-0007-job-sandboxes.md`
- Modify:
  - `docs/Architecture/Threat Model.md`, `docs/Architecture/Secure Axol.md` (the road table);
  - `docs/Decisions/README.md`, `README.md`;
  - the roadmap design, §12 project 3: "part 1 done";
  - the spec's status.

- [ ] **Step 1:** In the running containers, go through the spec's "Done when" 1 to 8, recording each command and its output.
  - Use a test user made through the People tab.
  - For item 2: `podman exec` into a live sandbox, and run `python -c` with a socket connect to `1.1.1.1:443` and to `axol-llama:8080`. Both must fail.
  - For item 3: `ls /` in the sandbox, and check that the other user's id and `axol.db` are absent.
  - For item 4: `socat` or `python` to the socket, with the bad requests from Task 3.
  - For item 7: time the start, ten times.
- [ ] **Step 2:** Write `Sandboxes.md`, for someone new to it:
  - the turn walkthrough (one message → job → sandbox);
  - the walls and what each one stops;
  - the two modes;
  - how to see sandboxes (`podman ps --filter label=axol.job`, `journalctl --user -u axol-launcher`);
  - the proof results.
- [ ] **Step 3:** Write ADR-0007 (the launcher on the host, one container per job, plain containers for now, MCP over the socket, memory and time kept in the core). Add four rows to the threat model: a broken harness, a sandbox escape, a runaway job, and a launcher flooded with requests. Update the road tables.
- [ ] **Step 4:** Run the full test suite once more: everything passes.
- [ ] **Step 5:** Commit: "Docs: how job sandboxes work and why, ADR-0007, threat model after project 3 part 1".
