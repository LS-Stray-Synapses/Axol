---
status: accepted
date: 2026-11-29
deciders: [Lenos]
tags: [adr, security]
---
# ADR-0007: A throwaway container per job, started by a host launcher

## Context

After project 2, every user's tools still ran inside the harness: one process holding the
logins, everyone's data and the agent loop. The only fence around a file tool was
`paths.confined`, a few lines of Python. The roadmap (design §5) says the harness should
**never run a tool itself**, so that a bug or a hostile tool can't reach more than one job's data.
How it works: [Sandboxes](../Architecture/Sandboxes.md). Design:
[job sandboxes, part 1](../superpowers/specs/2026-11-26-job-sandboxes-part1-design.md).

## Options considered

**Who starts the containers:**
1. **A small launcher on the host** (chosen). It runs as a systemd user service, uses only the
   standard library, and accepts one exact request shape. The harness never touches Podman.
2. **A launcher container holding Podman's socket.** The same power, with more parts: whoever
   holds the socket controls every container you own.
3. **The harness runs `podman` itself.** That would put the power to start any container inside
   the most exposed part.

**What isolates a job:**
1. **Plain rootless containers** (chosen, "containers only for now"): no network, read-only, no
   capabilities, one mount. They're well understood, start in under a second, and are enough
   for tools that only touch files.
2. **gVisor or micro-VMs** (Kata, Firecracker): stronger, but more to install and slower to
   start. Revisit when a profile runs untrusted code.

**How the harness talks to a sandbox:**
1. **MCP over the launcher's socket** (chosen). Every sandbox is spoken to the same way, and an
   internet sandbox in part 2 can simply run an existing MCP server.
2. **A custom protocol:** less code today, but a second protocol to maintain.

## Decision

- **One throwaway container per job** (one job = one turn). It starts at the job's first file
  tool, is reused for the rest of the job, and is removed when the job ends.
- **The launcher** listens on `$XDG_RUNTIME_DIR/axol/launcher.sock` (folder `0700`, socket
  `0600`). It accepts only `{"start": {job, user, profile}}`:
  - both ids are 16 lowercase hex characters;
  - the profile must be in its own `profiles.json`;
  - the user's folder must exist and not be a symlink.

  It builds `podman run` from the profile, **never** from the request. After that it only copies bytes.
- **Profile `files`:**
  - `--network none`, `--read-only`, `--cap-drop ALL`, `no-new-privileges`;
  - user 10001, 512 MB, 1 CPU, 64 processes, `--timeout 600`, `--log-driver none`;
  - one mount: the user's own folder.
- **Limits:**
  - 2 sandboxes per person and 4 in all;
  - per job, 50 tool calls and 10 minutes;
  - 50 KB per file read, 1 MB per sandbox message, 4 KB per launcher request.
- **Clean-up at every level:**
  - the launcher's `finally`;
  - `ExecStopPost` and a sweep at start;
  - Podman's own `--timeout`.
- **Memory and the `time` server stay in the harness:** memory is core data, and `time` has
  neither files nor network.
- **Two modes:** `AXOL_JOBS=sandbox` (the default; compose sets it) and `local`, for
  development and the browser tests. **There is no silent fallback:** if a sandbox can't start,
  the tool answers `error: the sandbox couldn't start: …`.
- **Every job has a record** in `axol.db`: owner, profile, state, tool calls, error. At start,
  jobs still `running` are marked `interrupted`.
- **`axol.service` uses `Wants=` and `After=` the launcher, not `Requires=`.** With `Requires=`,
  a launcher restart restarts all of Axol, and while the launcher is down only file tools fail,
  each with an error.

## Consequences

- **Positive:** proven on 2026-11-29 in the real containers (see Sandboxes, "Proven"):
  - no network inside a sandbox, and only the owner's folder;
  - every bad request refused and logged;
  - sandboxes gone within 0.4 s after the harness or the launcher was killed;
  - a median of 0.86 s to start a sandbox and make the first call.
- **Negative:**
  - about 0.9 s extra on a job's first file tool;
  - one more service to keep running, so `./axol` starts, stops and checks it;
  - Linux-only host parts: systemd and rootless Podman;
  - the sandbox image must be rebuilt when the file tools change (`./axol update` does it).
- **Follow-ups:**
  - internet jobs with an egress filter and the research split (part 2);
  - undo and the audit log (part 3);
  - delegation and the secret broker (part 4);
  - disk quotas before any profile that writes a lot;
  - pinning the harness image by digest, as the sandbox is;
  - stronger isolation if code from outside ever runs.
