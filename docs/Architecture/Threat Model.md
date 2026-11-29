---
status: active
owner: Lenos
tags: [architecture, security]
---
# Threat model

> [!note] One page, updated at the end of every project
> What or who we defend against, what stops each threat **today**, and what's still open. Last updated: **2026-11-29, end of project 3 part 1 (job sandboxes).** See [Secure Axol](Secure%20Axol.md) for the direction, [Containers](Containers.md) for how project 1 works, and [Sandboxes](Sandboxes.md) for the job sandboxes.

## What we protect

1. **Your files and memory:** `~/Axol-workspace`, `~/.local/share/axol`.
2. **The rest of the machine:** your home folder, other projects, the system.
3. **The locked core:** Axol's own code, images and settings.
4. **One person's data from another:** chats, memory, files (project 2).
5. **Later:** secrets such as API keys (project 3).

## Threats

| # | Threat | Stopped today by | Still open → project |
|---|---|---|---|
| 1 | **A web page with hidden instructions** (prompt injection) | The agent has no internet tool at all: `fetch` is off, and neither container can reach the internet. Memory entries record their source | When web access returns, the split internet / files jobs, and memory that needs approval → 3 |
| 2 | **A website you have open drives the agent** through `ws://localhost` | `Origin` allow-list on `/ws` (HTTP 403 for others) | — |
| 3 | **A confused or looping model** | Per job: 50 tool calls and 10 minutes, then it stops with a message. Container limits on memory, CPU and processes; read-only root filesystems, non-root users | A watchdog and undo → 3, 5 |
| 4 | **The agent escapes the workspace** (`../` in a filename) | The file tools run in a sandbox that holds only the job owner's folder. Inside it, `modules/paths.confined()` still checks every name (`..`, absolute paths, symlinks) | — |
| 5 | **A container breaks out** | Rootless Podman: an escape lands as an unprivileged user. Non-root users, no capabilities, `no-new-privileges`. The user isn't in `docker` or `lxd` | — |
| 6 | **Someone else on the network** | The port is published on `127.0.0.1` and, if chosen in setup, the Meshnet address only. Everyone logs in. The model has no published port | HTTPS over Meshnet → later |
| 7 | **A tampered image, package or source** | Images pinned by digest, the fork by commit, packages by version. Build context deny-by-default. NVIDIA's apt key scoped with `signed-by` | Image signature checks; checksums of model files checked before loading → 4 |
| 8 | **Secrets or personal data leak into git or an image** | `.gitignore` and `.containerignore` (deny-by-default) cover `.env`, `memory.md`, `workspace/`, `sessions/`, `axol.db`, `users/`. Checked: 0 files in the images | A secret broker, so the agent never holds keys → 3 |
| 9 | **The model server is used to fetch things** | Built without an HTTPS client or the bundled chat page; internal network only | — |
| 10 | **A crash, or a broken container** | Data on the host; containers are disposable; health checks and `restart: unless-stopped`. Every job has a record; jobs cut off by a restart are marked `interrupted` | Resume without repeating side effects → 5 |
| 11 | **Axol "improves" itself into something unsafe** | It can't today: the core is read-only images, and there's no self-change path yet | Plugin trust levels, attack tests, approval, rollback → 6 |
| 12 | **A dead disk or stolen laptop** | Nothing yet | Backups on another machine → 5 |
| 13 | **A stolen or guessed user account** | Argon2id passwords (12+), 5 tries per username then a doubling wait, sessions that expire (7 / 30 days), disabling closes open tabs, a password change logs out other devices | Passkeys / two-factor → later (through the login seam) |
| 14 | **One user reaching another's data** | Folders named by random user id; every path from the session, never the browser; operations checked against a role table; admins can't read others' data through Axol. Tested with a foreign chat id and `../` paths | Sharing (deliberate, with permissions) → later |
| 15 | **A one-time link leaking** (logs, chat history) | Links work once, for 24 h; tokens are stored only as hashes and filtered out of the request log | — |
| 16 | **Another website using your login** | HttpOnly, SameSite=Strict cookies; Origin checked on `/ws` and every `/api` POST | — |
| 17 | **A broken or taken-over harness** asks for more than a job should get | The harness can't start containers: only the launcher can, on the host, and it accepts one exact request (job id, user id, a profile from its own list), checks the user's folder exists, and builds every flag and mount itself. Anything else is refused and logged. The socket is only for your user; the harness gets its folder read-only | The harness still holds everyone's chats and memory → resume, audit log in 3, 5 |
| 18 | **Code in a sandbox escapes it** | No network, read-only root, no capabilities, `no-new-privileges`, user 10001 under rootless Podman (an escape lands as your normal user, not root), one mount (the owner's folder), deleted after the job | gVisor or micro-VMs before any profile runs untrusted code → later |
| 19 | **A runaway job** (a loop, a huge file, a sandbox that won't stop) | 50 tool calls and 10 minutes per job; 512 MB, 1 CPU, 64 processes per sandbox; reads over 50 KB refused; a sandbox message over 1 MB ends the job; Podman's own `--timeout 600`; every way a job ends removes its sandbox (proven: < 0.4 s after killing the harness or the launcher) | Disk quotas before any profile that writes a lot → 3. Results that overflow the model's context (seen: 63K tokens against 8K) → [Roadmap](../Roadmap.md), task A |
| 20 | **The launcher flooded with requests** | Requests over 4 KB refused; 2 sandboxes per person and 4 in all; a refused request starts nothing | Rate limits per person, if it's ever needed → later |
| 21 | **File contents end up in system logs** | Sandboxes run with `--log-driver none`, so the journal records only start and stop, not what they print | — |

## Assumptions

- The server sits in a trusted place, and whoever owns it can read its disk.
- Access will only ever be over the VPN, never the open internet.
- The NVIDIA driver, the kernel and Podman are kept up to date by the OS.

Back to [Overview](Overview.md)
