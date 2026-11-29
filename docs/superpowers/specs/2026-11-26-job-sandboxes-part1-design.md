# Job sandboxes, part 1: the sandbox and the launcher

**Status:** done, 2026-11-29 (proven in the real containers: [Sandboxes](../../Architecture/Sandboxes.md), [ADR-0007](../../Decisions/ADR-0007-job-sandboxes.md)). Designed 2026-11-26. Part 1 of project 3 in the [roadmap](2026-11-23-containerization-security-design.md).

## Why

Today the harness runs every tool itself, inside the one process that also holds the logins and everyone's data. Since project 2 the file tools can't leave the person's own folder, but that fence is a few lines of Python. If they had a bug, or once Axol runs code it wrote or downloaded, nothing else would stand in the way.

Part 1 moves the agent's file tools into a **throwaway container per job**. Each container sees only that person's folder and has no network. It is started by a **launcher**, a small program that is the only part allowed to start containers. Parts 2 to 4 build on it: internet jobs, undo and logs, delegation and secrets.

Lenos chose to build this ahead of need. The point is to learn, and Axol will need it later. So the design aims for the real thing, not a stopgap.

## Goals
- The agent's file tools run in a sandbox container, never in the harness, when Axol runs in containers.
- A sandbox can reach **only one person's workspace folder** and **no network at all**.
- The harness can ask the launcher for exactly one thing: start a sandbox from an approved profile for a job and a user. It can't choose images, folders, networks or limits.
- Every job has a **record** (who, which profile, state, times, tool-call count), and **limits**: time, tool calls, memory, processes, CPU.
- A crash anywhere leaves no stray containers behind.
- Development and tests stay fast, with a clearly named local mode.

## Non-goals (later parts)
- Internet jobs, the egress filter, and the `research` tool with its "Send" gate (part 2).
- Undo, history and trash, and the audit log and its UI (part 3).
- Delegation, the secret broker, and the internet-taint rule on memory (part 4).
- Resuming interrupted jobs (project 5). Part 1 only marks them as *interrupted*.
- Stronger sandbox runtimes (gVisor, micro-VMs). Lenos chose plain containers for now. The profile format leaves room for them.
- Running code or shell commands. There is no such tool yet.

## Anti-goals
- A launcher that takes paths, images or flags from the harness. Then a broken harness could mount anything.
- Any container holding Podman's control socket.
- Hiding a failure: if the sandbox can't start, the person and the model see a plain error. Nothing falls back silently to running the tool in the harness.

## Constraints
- Rootless Podman 5.7 on Ubuntu (laptop and the RTX 5080 server); user lenos with subuids.
- Supply chain: base image pinned by digest, packages pinned by version (§5.3, item 5).
- The launcher runs on the host with only Python's standard library, like `deploy/axolctl.py`, so it needs no virtual environment.
- Commits are in Lenos's name only.

## Approaches considered

**Where the launcher lives:**

1. **A small service on the host, started by systemd.** *(Chosen by Lenos.)* The harness reaches it through a socket file. No container holds the power to start containers.
2. *A launcher container holding Podman's socket:* the same power with more parts, because whoever holds the socket can control every container you own.
3. *Podman inside a container:* needs extra privileges, is slower, and is fiddly rootless.

**What the wall is made of:**
- **Plain rootless containers** were chosen by Lenos: "only containers for now".
- *gVisor and micro-VMs* are stronger and remain possible later as one setting per profile.
- *Process sandboxes (bubblewrap)* have no images or networks to manage.
- *WebAssembly* can't run normal programs; it's kept in mind for project 6's plugin host.

**How long a sandbox lives:**
- **One per job** *(chosen)*.
- *One per tool call* would add about a second to every call.

## The design

```mermaid
flowchart LR
    subgraph Harness container
        A[agent loop] --> J[job runner]
        A --> M[memory tools, time<br/>stay in the core]
    end
    J -- "unix socket<br/>start files job for user U" --> L[launcher<br/>host service, systemd]
    L -- "podman run" --> S[sandbox: files tools<br/>/workspace = U's folder only<br/>no network]
    J <-. "tool calls (MCP), relayed by the launcher" .-> S
```

### What counts as a job
**One job is one turn:** a person's message and everything the agent does until it answers. The sandbox starts **lazily**, at the job's first file-tool call, so a turn that uses no file tool costs nothing. The sandbox ends when the turn does (finished, failed, cancelled, or the socket closed). *(Builder's call.)*

### The sandbox
- **Image:** `localhost/axol-sandbox`, built from `deploy/sandbox/Containerfile`:
  - the same pinned `python:3.14-slim` digest as the harness;
  - a non-root user 10001;
  - only the files it needs: the tool server, `modules/paths.py` and the file tools.
- **The tool server inside it is a small MCP server** speaking over stdin and stdout. It offers `list_files`, `read_file`, `write_file` and `delete_file` on `/workspace`, still confined by `paths.confined`. Using MCP means the harness talks to every sandbox the same way. In part 2 an internet sandbox can simply run the `fetch` MCP server. The `mcp` package is pinned at the same version as the harness's.
- **Run flags** (all set by the launcher from the profile):
  - `--rm -i --network none --read-only --tmpfs /tmp:size=64m`;
  - `--cap-drop ALL --security-opt no-new-privileges`;
  - `--userns keep-id:uid=10001,gid=10001`, so files keep belonging to you, as with the harness;
  - `--memory 512m --cpus 1 --pids-limit 64`;
  - `--label axol.job=<job id>`;
  - one mount: `<workspace path>/<user id>` at `/workspace`, read-write.

### Profiles (the permission lists of §6)
Profiles live in the launcher's own file (`deploy/launcher/profiles.json`), in the repo. The harness only names one. Part 1 has one profile, **`files`**:

| Field | `files` |
|---|---|
| image | `localhost/axol-sandbox` (and its command) |
| mounts | the user's workspace folder → `/workspace`, read-write |
| network | none |
| limits | memory 512 MB, 1 CPU, 64 processes, 10 minutes |
| runtime | *(unset = the default; room for gVisor or a micro-VM later)* |

The harness keeps its own per-job limits on top: **50 tool calls and 10 minutes.** Past either, the turn stops and tells the person why, for example "stopped: this job reached its limit of 50 tool calls".

### The launcher
- **What it is:** `deploy/launcher/launcher.py`, Python standard library only, run as the systemd user service `axol-launcher.service`.
- **Where it listens:** a socket at `$XDG_RUNTIME_DIR/axol/launcher.sock`. Only lenos can open that folder. Compose mounts it into the harness at `/run/axol`.
- **What it reads:** host paths (`AXOL_WORKSPACE_PATH`) come from the repo's `.env`, never from the harness.
- **How a connection works:** one connection is one sandbox.
  1. The harness sends one JSON line: `{"start": {"job": "<id>", "user": "<16-hex>", "profile": "files"}}`.
  2. The launcher checks the request:
     - the job id is well-formed;
     - the user id is 16 hex digits and **that user's folder already exists** (it never creates folders);
     - the profile is in its file;
     - the caps aren't exceeded: **2 sandboxes per user, 4 in total**.
  3. It starts the container and answers `{"ok": true}` or `{"error": "…"}`.
  4. From then on it only copies bytes between the socket and the container's stdin and stdout. It doesn't read or change them.
- **How it ends:** closing the connection stops and removes the container. The launcher also kills it at the profile's time limit.
- **Leftovers:** when the launcher starts, it removes any container labelled `axol.job` left from before. A container whose stdin closes exits by itself, and `--rm` deletes it, so even a dead launcher leaves nothing running.
- **Logging:** each start, refusal and stop goes to the journal (`journalctl --user -u axol-launcher`).

**What the launcher does *not* protect against:** a broken harness could still start a `files` sandbox for any user who has a folder. That gives it nothing new, since the harness already holds every workspace for its own file views. What the launcher does guarantee is that no request can get a different image, mount, network or limit. The harness giving up its own access to the workspace is a later step.

### The harness side
- **`modules/jobs.py`** holds the **job runner**, with two modes chosen by `AXOL_JOBS`:
  - **`sandbox`** (the default, and what compose sets) talks to the launcher;
  - **`local`** runs the file tools in-process as today, for development and tests. It prints a clear warning at start: "tools run without a sandbox".
- **If the launcher can't be reached**, the tool call returns an error the model and the person can read: "the sandbox couldn't start: …". There is no fallback to local.
- **Tool names and descriptions don't change**, so the model and the UI see the same tools. The `files` profile's tool list is known ahead (the model gets it before any sandbox exists). A test checks it matches what the sandbox reports.
- **What stays in the core:**
  - `load_memory` and `save_memory`, because memory is core data: it gets the internet-taint rule in part 4;
  - the `time` MCP server, which has no files and no network; it moves into sandboxes with the other MCP servers in part 2.
- **The split:** `LocalTools` becomes **file tools** (shared with the sandbox image) and **memory tools** (harness only).
- **Job records:** a `jobs` table in `axol.db` holds:
  - id, user, conversation, profile;
  - state: `running → done / failed / stopped / interrupted`;
  - start and end times, the tool-call count, the error.
  At startup the harness marks leftover `running` jobs as `interrupted`.
- **The UI's own file views** (`workspace.list`/`workspace.read`) still read the workspace directly from the harness. They show the files to their owner; they aren't agent tools.

### The `./axol` command
- **`setup`** writes `~/.config/systemd/user/axol-launcher.service`.
- **`start`** starts the launcher before compose, and **`stop`** stops it after.
- **`status`** shows the launcher.
- **`doctor`** checks that the socket answers and the sandbox image exists.
- **`rebuild`** and **`update`** also build `axol-sandbox` when its files change.
- **`autostart`:** the Axol unit `Requires=` and comes `After=` the launcher.

### Development
- The dev command and the e2e config set `AXOL_JOBS=local`.
- README and `docs/Architecture` explain the two modes.
- Stefanos needs to know that plain `uvicorn` without `AXOL_JOBS=local` now asks for a launcher.

## Done when (the proof, run in the containers and written down)
1. Asking Axol to list, read, write and delete files works as before, and `podman ps` shows a sandbox only while a job runs.
2. Inside a sandbox there is no network: a test tool's connection to the internet or to `axol-llama` fails.
3. Inside a sandbox, only the job owner's folder exists. Another user's folder and the data folder (`axol.db`, memory) aren't there.
4. The harness can't get anything but an approved profile: a hand-written request with another user's id that has no folder, an unknown profile, extra fields or a path is refused, and the refusal is logged.
5. Limits: a job past 50 tool calls stops with the message, the launcher kills a sandbox at its time limit, and the third sandbox for one person is refused.
6. Leftovers: killing the harness mid-job, then the launcher mid-job, leaves no `axol.job` container within a few seconds.
7. Startup cost per job is measured and written down; the aim is under 1.5 s.
8. All earlier tests pass (Python, UI, e2e in local mode).

Results go into a new `docs/Architecture/Sandboxes.md` (how it works and why, easy to follow), **ADR-0007**, and the threat model.

## Left to the builder
- The exact JSON shape of refusals.
- How the harness turns the launcher socket into MCP streams.
- The job id format.
- Container naming.
- The test layout.
- Whether `profiles.json` also lists the profile's tool names.

Each choice is written down where it's made.
