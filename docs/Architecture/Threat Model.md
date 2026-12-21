---
status: active
owner: Lenos
tags: [architecture, security]
---
# Threat model

> [!note] One page, updated at the end of every project
> What or who we defend against, what stops each threat **today**, and what's still open. Last updated: **2026-12-19, end of project 3 part 2 (internet jobs).** See [Secure Axol](Secure%20Axol.md) for the direction, [Containers](Containers.md) for how project 1 works, and [Sandboxes](Sandboxes.md) for the job sandboxes.

## What we protect

1. **Your files and memory:** `~/Axol-workspace`, `~/.local/share/axol`.
2. **The rest of the machine:** your home folder, other projects, the system.
3. **The locked core:** Axol's own code, images and settings.
4. **One person's data from another:** chats, memory, files (project 2).
5. **Later:** secrets such as API keys (project 3).

## Threats

| # | Threat | Stopped today by | Still open → project |
|---|---|---|---|
| 1 | **A web page with hidden instructions** (prompt injection) | A research job has only `research`: no files, no memory. The page comes back labelled as information, not instructions. A mixed request shows that text, and **Send** is what the files job receives. That files job has no `save_memory`. Memory entries record their source | Memory that needs approval after a web job → 3 part 4. Automatic checks of the handoff, instead of the click |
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
| 12 | **A dead disk or stolen laptop** | Nothing yet | Backups on another machine → 5; disk encryption, with a `doctor` warning (design §5.3, item 11) |
| 13 | **A stolen or guessed user account** | Argon2id passwords (12+), 5 tries per username then a doubling wait, sessions that expire (7 / 30 days), disabling closes open tabs, a password change logs out other devices | Passkeys / two-factor → later (through the login seam) |
| 14 | **One user reaching another's data** | Folders named by random user id; every path from the session, never the browser; operations checked against a role table; admins can't read others' data through Axol. Tested with a foreign chat id and `../` paths | Sharing (deliberate, with permissions) → later |
| 15 | **A one-time link leaking** (logs, chat history) | Links work once, for 24 h; tokens are stored only as hashes and filtered out of the request log | — |
| 16 | **Another website using your login** | HttpOnly, SameSite=Strict cookies; Origin checked on `/ws` and every `/api` POST | — |
| 17 | **A broken or taken-over harness** asks for more than a job should get | Only the launcher starts containers. It accepts one exact request, checks the user's folder when the profile has a workspace, and builds every flag itself; anything else is refused and logged. The socket is your user's only, read-only in the harness | The harness still holds everyone's chats and memory → audit log (3), resume (5) |
| 18 | **Code in a sandbox escapes it** | Files and time sandboxes have no network. An internet sandbox is on `axol-egress` only, whose only door is the proxy. Read-only root, no capabilities, `no-new-privileges`, rootless Podman (an escape lands as your user, not root). Files: one mount. Time and internet: no mount. Deleted after the job | Experiments as a separate user; gVisor measured later → [Experiment mode](Experiment%20mode.md) |
| 19 | **A runaway job** (a loop, a huge file, a box that won't stop) | Per job: 50 tool calls, 10 minutes. Per sandbox: 512 MB, 1 CPU, 64 processes, Podman's `--timeout`. Reads over 50 KB refused; messages over 1 MB end the job. Every way a job ends removes its box (< 0.4 s, proven) | Disk quotas → 3. Chats overflowing the model's window → [Task A](../Tasks/Task%20A%20-%20fit%20the%20context.md) |
| 20 | **The launcher flooded with requests** | Requests over 4 KB refused; 2 sandboxes per person and 4 in all; a refused request starts nothing | Rate limits per person, if it's ever needed → later |
| 21 | **File contents end up in system logs** | Sandboxes run with `--log-driver none`, so the journal records only start and stop, not what they print | — |
| 22 | **Private data leaks through the context** (a web job that carries your chat, files or memory) | A research job starts with a fresh context: the research prompt and its task. It has no file tools and no memory. The files job after Send sees the sent text, not the chat | — |
| 23 | **Your context sent to a cloud model** | Only local models today | Cloud models marked "leaves this machine", never with private files without your OK → 4 |
| 24 | **Downloaded code abuses your connection** (scans, spam, illegal downloads) | Internet jobs may open only public HTTP and HTTPS, through the proxy. Ports other than 80 and 443 are refused | Experiment traffic through the filter, logged and limited → [Experiment mode](Experiment%20mode.md) |
| 25 | **Tool calls in one reply race each other** (two writes to one file, write then read) | Nothing yet: since task B they all start together, and a mixed file was seen 84 times in 200 | [Task C](../Tasks/Task%20C%20-%20tools%20that%20must%20run%20in%20order.md): order kept, reads together, atomic writes |
| 26 | **A model-written script (code mode) does damage** | No code mode yet | Runs in the job's sandbox, every inner call checked, undo and the audit log first → [what's next](Sandboxes%20-%20next.md), step 13 |
| 27 | **A web fetch reaches this machine, the LAN, the VPN, or Axol** (SSRF) | The internet sandbox has no route of its own. The proxy resolves the name, refuses loopback, LAN, VPN, link-local, and anything not public, pins the address, and checks again after a redirect. `axol-llama` does not resolve from the proxy. Proved from inside a sandbox, 2026-12-19 | Per-job request and byte limits; one proxy per job, if Lenos wants that |

## Assumptions

- The server sits in a trusted place, and whoever owns it can read its disk.
- Access will only ever be over the VPN, never the open internet.
- The NVIDIA driver, the kernel and Podman are kept up to date by the OS.

Back to [Overview](Overview.md)
