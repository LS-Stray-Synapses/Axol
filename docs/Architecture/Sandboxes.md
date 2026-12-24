---
status: active
owner: Lenos
tags: [architecture, security, guide]
---
# Sandboxes: where the agent's tools run, and why

> [!note] In short
> Every message you send is a **job**. When the job first uses a tool, Axol starts a
> **throwaway container** for it, the *sandbox*. A files sandbox has **no network** and
> sees **only your own folder**. A time sandbox has no network and no folder. An internet
> sandbox has no folder, and its only way out is the filtering proxy. Every sandbox is
> deleted when the job ends.
>
> Only one small program, the **launcher**, may start sandboxes, and it starts nothing but
> what its own list allows.
> This is project 3 in [Secure Axol](Secure%20Axol.md), parts 1 and 2. The decisions are in
> [ADR-0007](../Decisions/ADR-0007-job-sandboxes.md); the design and plan are in `docs/superpowers/`.
> Part 2's proof is in the [review note](../Reviews/2026-12-18%20Internet%20jobs.md).

## Why

Before this, the harness ran every tool itself, in the one process that also holds the logins
and everyone's data. The only thing keeping a file tool inside your folder was a few lines of
Python (`paths.confined`). That's still there, but it's no longer the only wall. Once Axol
runs code it wrote or downloaded (later parts), one bug in those lines would otherwise be enough.

## One message, step by step

```mermaid
sequenceDiagram
    participant B as Your browser
    participant H as Harness (container)
    participant L as Launcher (host, systemd)
    participant P as Podman
    participant S as Sandbox (container)

    B->>H: "write notes.txt…"
    H->>H: a new job: record (running), limits 50 tool calls / 10 min
    H->>H: the model asks for write_file
    H->>L: over /run/axol/launcher.sock: {"start": {job, user, profile: "files"}}
    L->>L: check the line (exact shape, ids, profile, the user's folder exists, places free)
    L->>P: podman run … (built from profiles.json, never from the request)
    P->>S: start: no network, read-only, only <workspace>/<user> at /workspace
    L-->>H: {"ok": true}, then it only copies bytes both ways
    H->>S: MCP: initialize, call write_file
    S-->>H: "wrote notes.txt"
    Note over H,S: further tool calls in this job reuse the same sandbox (about 1 ms each)
    H->>H: the turn ends → job record: done, tool calls counted
    H->>L: hangs up
    L->>P: podman rm -f axol-job-<job>
```

The sandbox starts **lazily**, at the job's first tool call. A files job opens a files sandbox, a clock call opens a time sandbox, and a research job opens an internet sandbox. A message that uses no tool costs nothing.

## The parts

| Part | Where | Its job |
|---|---|---|
| File tools | [modules/file_tools.py](../../modules/file_tools.py) | `list_files`, `read_file`, `write_file`, `delete_file` on one folder. Imports only `pathlib` and `paths`, because it ships alone in the sandbox |
| Sandbox tool server | [modules/sandbox_server.py](../../modules/sandbox_server.py) | Serves the file tools over MCP on stdin and stdout |
| Sandbox image | [deploy/sandbox/Containerfile](../../deploy/sandbox/Containerfile) | Python (pinned by digest), `mcp`, the three files above, user 10001. Nothing else |
| Launcher | [deploy/launcher/launcher.py](../../deploy/launcher/launcher.py) | The only part that starts containers. Standard library only. Run by systemd as `axol-launcher.service` |
| Profiles | [deploy/launcher/profiles.json](../../deploy/launcher/profiles.json) | What each kind of sandbox gets: `files`, `time`, `internet` |
| Job runner | [modules/jobs.py](../../modules/jobs.py) | Opens the sandbox at the first tool call and speaks MCP to it through the launcher's socket (`SandboxFiles`, `JobTools`) |
| Job records | [modules/job_records.py](../../modules/job_records.py) | A `jobs` table in `axol.db`: who, which profile, how it ended, how many tool calls |
| Time image | [deploy/time/](../../deploy/time/) | `mcp-server-time`, pinned. The model sees `deploy/time/tools.json` |
| Internet image | [deploy/internet/](../../deploy/internet/) | `mcp-server-fetch`, pinned. The model sees only `research` |
| Proxy | [deploy/proxy/proxy.py](../../deploy/proxy/proxy.py) | The only door out of `axol-egress`. Public addresses, ports 80 and 443 |
| Handoff | [modules/handoff.py](../../modules/handoff.py) | `check_job`, and the Send gate between a research job and a files job |

**Memory stays in the harness.** A research job never has `save_memory`. A files job that received a handoff does not have it either, until part 4's approval. **The harness runs no tool code.** `time` and `fetch` run in their own sandboxes.

## The walls, and what each one stops

| Wall | Set by | Stops |
|---|---|---|
| `--network none`: no network at all, only `lo` | files and time profiles | sending your files anywhere; reaching the model or the harness |
| `axol-egress` is `--internal`; the proxy is the only door | internet profile, `./axol` | an internet sandbox reaching the LAN, the VPN, this machine, or Axol |
| One mount: `<workspace>/<user>` → `/workspace` | launcher, from the checked user id | seeing anyone else's files, `axol.db`, memory, chats |
| `workspace: null`: no `-v` | time and internet profiles | a clock or web job seeing anyone's files |
| The folder must already exist and not be a symlink | launcher | a made-up user id; a link pointing elsewhere |
| `--read-only`, `/tmp` 64 MB in memory | profile | changing the sandbox's own programs |
| `--cap-drop ALL`, `no-new-privileges`, user 10001 | profile | the usual ways out of a container |
| Rootless Podman | the host | an escape lands as your normal user, not root |
| The request is exactly `{"start": {job, user, profile}}` | launcher | the harness asking for an image, a mount, a flag or a path. Anything else is refused and logged |
| Socket folder `0700`, socket `0600`, mounted read-only into the harness | launcher, compose | other users on the machine; the harness changing the folder |
| `--log-driver none` | profile | your file contents being copied into the system journal |
| `paths.confined` on every file name | file tools | `../`, absolute paths and symlinks out of `/workspace` (still there, now inside the sandbox) |

**Read-only does not limit the socket.** Through a read-only mount, the harness can still *talk*
to the launcher. What limits it is the launcher's check of every request. That check is the
boundary, so it's small and strict, and every refusal is logged.

## Limits

| Limit | Value | Enforced by | What you see |
|---|---|---|---|
| Tool calls per job | 50 | harness (agent loop) | `stopped: this job reached its limit of 50 tool calls` |
| Time per job | 10 minutes | harness | `stopped: this job reached its time limit of 10 minutes` |
| Sandbox lifetime | 600 s | launcher, **and** Podman's own `--timeout` | the sandbox stops |
| Sandboxes per person / in all | 2 / 4 | launcher | `busy: you already have 2 jobs running` / `busy: Axol is running 4 jobs, try again in a moment` |
| Sandbox resources | 512 MB, 1 CPU, 64 processes | profile | |
| One file read | 50 KB (the model's context is 8K tokens) | file tools | `error: big.txt is 60.0 KB, too big to read whole` |
| One message from a sandbox | 1 MB | harness | the job's sandbox stops: `it sent a message over 1 MB` |
| One request to the launcher | 4 KB | launcher | `request too long` |

**A tool never crashes.** Every failure comes back as text starting with `error:`, which the
model can act on, and the UI shows it as a red card. If a sandbox can't start, the tool answers
`error: the sandbox couldn't start: <why>`. Axol **never** quietly runs the tool without a sandbox.

## A sandbox always goes away

| What ends | Who removes the sandbox |
|---|---|
| The job finishes | The harness hangs up, and the launcher runs `podman rm -f` |
| The harness crashes | Its socket closes: the same clean-up |
| The launcher crashes | `ExecStopPost` removes every `label=axol.job` container; systemd restarts the launcher, which also sweeps at start |
| The launcher is stopped | `ExecStopPost`, as above |
| Everything hangs | Podman's own `--timeout 600` |

## Two modes

| `AXOL_JOBS` | Where file tools run | Used by |
|---|---|---|
| `sandbox` (default) | a sandbox per job, through the launcher | `./axol start` (compose sets it) |
| `local` | in the harness itself, as before | development (`uvicorn` by hand), the browser tests |

Any other value is refused at start. In local mode the harness prints
`[jobs] local mode: tools run without a sandbox`.

## Using it

`./axol start` does everything:
1. builds the sandbox image if it's missing;
2. installs and starts `axol-launcher.service` (a systemd **user** service), and waits until it answers;
3. starts compose.

`./axol stop` does the reverse. `./axol update` restarts the launcher when its files change.
Updating an older install: run `./axol update`, then `./axol start` once.

```bash
./axol status                                   # the containers, the launcher, sandboxes running now
./axol doctor                                   # ✓ Sandbox image, ✓ Launcher answering
podman ps --filter label=axol.job               # the sandboxes, live
journalctl --user -u axol-launcher -f           # started / refused / time limit / stopped
```

To work on the harness outside containers: `AXOL_JOBS=local .venv/bin/uvicorn mock_server:app --reload`.

## Proven (2026-11-29)

In the real containers, with two throwaway users (deleted afterwards) and the real model:

| # | Check | Result |
|---|---|---|
| 1 | A chat that writes, reads, lists and deletes a file | ✅ all four tools worked. `podman ps` showed one sandbox per message and none between messages; the jobs were recorded `done` |
| 2 | Network from inside a live sandbox | ✅ only `lo`. `1.1.1.1:443`: *Network is unreachable*. `axol-llama:8080` and `axol-harness:8000`: no name resolution |
| 3 | What a sandbox sees | ✅ one mount, the user's own folder. No `axol.db`, no `memory.md`, no other user's folder or their file anywhere. User 10001, no capabilities, read-only root, 512 MB, 64 processes, logging off |
| 4 | Hand-written requests to the socket: another user's id with no folder, an unknown profile, an extra field, a path, another command, not JSON, 10 KB | ✅ all refused with a reason, all logged, no container started |
| 5 | A third sandbox for one person; the launcher's time limit (a test launcher with a 3 s profile, real Podman) | ✅ `busy: you already have 2 jobs running`; ended at **3.0 s** without hanging up, nothing left. The 50-tool-call stop: by tests (`tests/test_agent_limits.py`), and seen live the same day, when the model asked for 51 reads in one reply (50 ran, the job was recorded `stopped`) |
| 6 | Kill the harness mid-job; kill the launcher mid-job (`SIGKILL`) | ✅ sandbox gone after **0.37 s** and **0.30 s**; the launcher came back by itself |
| 7 | Start-up cost, ten times | ✅ median **0.86 s** from asking to the first answer (start, handshake, call), range 0.84–0.88. Later calls in the same job: about **1 ms**. The aim was 1.5 s |
| 8 | All earlier tests | ✅ Python, UI, and the browser tests in local mode |

Found and fixed during the proof:
- **The journal was copying everything a sandbox printed**, which means file names and contents. Podman's default log driver here is journald. Fixed with `--log-driver none`.
- **An oversized request was refused but not logged.** Fixed: it's logged now.

## Decisions made while building

Where the build added to or changed the plan, and why:

| Decision | Why |
|---|---|
| Podman's own `--timeout 600` on every sandbox | it kills the box even if the launcher dies |
| `read_file` up to 50 KB; a sandbox message up to 1 MB | the model's window is 8K tokens; one box mustn't fill the shared harness's memory |
| Tools never raise; failures are text starting with `error:` | the model can act on it, and the UI shows a red card |
| Sandbox logging off (`--log-driver none`) | Podman was copying file contents into the system journal |
| `axol.service` *wants* the launcher, not *requires* it | with "requires", a launcher restart restarted all of Axol mid-chat |
| The launcher restarts (doesn't rebuild) when `deploy/launcher/` or `deploy/axolctl.py` change | it runs from the repo on the host, in no image |
| The sandbox's MCP session lives in a task of its own | the model may call tools in parallel, and anyio needs one task per session |
| `communicate()`, not `wait()`, when a sandbox ends | `wait()` could hang forever on unread output and never free the place |

**Still open:** pin the harness image by digest, as the sandbox is.

## Troubleshooting

| Symptom | Fix |
|---|---|
| A tool says `the sandbox couldn't start: launcher not reachable` | `./axol status`. If the launcher is `inactive` or `failed`: `journalctl --user -u axol-launcher -n 30`, then `./axol start` |
| `./axol start`: "The launcher didn't start" | Same journal. Common causes: no `.env` (run `./axol setup`), or Podman not working for your user |
| The harness won't start: a mount of `…/axol` fails | The launcher's folder isn't there. `./axol start` (not `podman-compose up`) makes it |
| `no workspace for this user` | That person's folder doesn't exist yet. It's made when they first open Axol |
| `busy: …` | Two jobs of yours (or four in all) are running. Wait for one to finish |
| compose refuses: `XDG_RUNTIME_DIR` | You're in a shell without a login session (`sudo -u`, `su`). Log in as the user that runs Axol |

## Not covered yet

What comes next, step by step, with the reason for each: [Job sandboxes: what's next](Sandboxes%20-%20next.md).


- **Internet jobs** (part 2) are done: [review](../Reviews/2026-12-18%20Internet%20jobs.md). Later, automatic checks of the handoff instead of a click.
- **Undo, history and trash,** and an audit log you can read (part 3).
- **Delegation and secrets** (part 4).
- **Per-person disk quotas**, needed before any profile can write a lot.
- **Big files in and out of jobs by reference** (an inbox and outbox).
- **Pausing a demanding job** (project 5).
- **Resuming jobs after a restart** (project 5). Today a restart marks them `interrupted`.
- **Stronger isolation** than plain containers (gVisor, micro-VMs), if a profile ever runs untrusted code.

Back to [Overview](Overview.md)
