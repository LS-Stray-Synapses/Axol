---
status: active
owner: Lenos
tags: [architecture, security, plan]
---
# Job sandboxes: what's next

Direction for the rest of project 3, step by step. How part 1 works: [Sandboxes](Sandboxes.md).
The full design: [the design doc](../superpowers/specs/2026-11-23-containerization-security-design.md), §5 to §7.
Each step gets a spec and a plan before it's built ([how a piece of work goes](../Development.md)).

> [!important] The end goal
> The agent works on your personal files, and **nothing leaves without your OK, nothing is lost for good**.

## Rules every step keeps

- **The launcher stays tiny.** It takes only fixed request shapes, and every flag and mount comes from `profiles.json`, never from the harness. *Why:* it's the one part that can start containers.
- **Internet and private files never meet in one job.** *Why:* a web page can carry instructions; it mustn't be able to reach your files.
- **The context is split with the tools.** A job with internet starts with a **fresh context**: only its task text, which you see. No chat history, no file contents, no memory. *Why:* a job that can't open your files but has them in its chat could still send them out.
- **No silent fallback.** If a sandbox can't do something, the tool says `error: …`. *Why:* a quiet fallback would remove a wall without anyone noticing.
- **Prove it in the real containers** (a "Done when" list), and add its rows to the [Threat Model](Threat%20Model.md). *Why:* tests alone missed real problems in part 1 (the log driver, an unlogged refusal).

## Now: two small tasks
1. [Task C](../Tasks/Task%20C%20-%20tools%20that%20must%20run%20in%20order.md): tool calls that touch the same file run in order. It's a bug since task B, so do it first.
2. [Task A](../Tasks/Task%20A%20-%20fit%20the%20context.md): never overflow the model's window.

Both are small and independent. [Task B](../Tasks/Task%20B%20-%20parallel%20tool%20calls.md) (parallel tool calls) is done ✅.

## Part 2: internet jobs

> [!done] Done 2026-12-19. Proof: [review note](../Reviews/2026-12-18%20Internet%20jobs.md).

**1. Move the MCP servers into sandboxes**
- **Do:** give each MCP server (today: `time`) its own profile, and run it through the launcher like the file tools.
- **Why:** the harness should never run a tool itself (design §5.1). `time` is the last one it still runs.
- **Done when:** the harness process runs no tool code at all.

**2. An internet profile with an egress filter**
- **Do:** a profile `internet` with no workspace mount and network through a filter. The filter allows the public web and blocks:
  - the VPN (`100.64.0.0/10`);
  - the LAN (`10/8`, `172.16/12`, `192.168/16`);
  - `localhost`;
  - Axol's own containers.
- **Why:** web access without the filter would let a page reach your other devices or Axol itself.
- **Open (decide with Lenos):** the mechanism: a filtering proxy, firewall rules in the sandbox's network, or Podman's network options. Compare them in the spec.
- **Done when:** from inside, a public site loads; `100.x`, the LAN, `axol-llama` and the harness don't.

**3. A `research` tool**
- **Do:** run the `fetch` MCP server in an internet sandbox; return plain text, size-limited like `read_file`.
- **Why:** the model gets text it can read; nothing from the web is run or stored.
- **Decided:** the researcher gets **no memory tool** until part 4. *Why:* web text mustn't plant standing instructions.

**4. Split mixed tasks, with a "Send" gate**
- **Do:** "find X online and add it to my notes" becomes a researcher job (web, no files), then a files job (files, no web). The UI shows the handoff text, and the person presses **Send** before the files job starts.
- **Why:** data flows one way, web → files, and a person sees what crosses (design §5.2, rule 2).
- **Decided:** start with the human gate.
- **Later (Lenos's wish):** automatic checks of the handoff (rules, or a second model) instead of the click.
- **Done when:** a mixed request works end to end, and no single job ever had both web and files.

## Part 3: undo and the audit log

**5. Checkpoints and "undo this job"**
- **Do:** before a job's first change, keep the old version of every file it changes or deletes; "undo this job" restores them in one step. Deleting moves to a trash.
- **Why:** undo instead of asking permission for every write (design §5.2, rule 3).
- **Decided:** the history lives **outside** the sandbox's mount. *Why:* a job mustn't be able to erase its own undo.
- **Open (decide with Lenos):** the mechanism: a copy per changed file (simple) or filesystem snapshots (btrfs/ZFS: fast, but needs that filesystem).
- **Done when:** after a job writes and deletes files, one click puts everything back.

**6. An append-only audit log, and a page to read it**
- **Do:** the core writes each step **as it happens**: the model request, each tool call with its arguments and result, refusals, limits. People read their own; admins read all; old entries expire.
- **Why:** you can see what an agent did. Writing each step as it happens is also what resuming after a restart needs later (project 5).
- **Done when:** nothing a job does can change or delete its log, and nobody sees someone else's.

## Part 4: delegation, secrets, memory

**7. Sub-agents get less, never more**
- **Do:** an agent can start a helper with a **subset** of its own permissions; messages between agents count as untrusted text.
- **Why:** a helper must not become a way around the limits. It's also one of the context ideas: a fresh agent for a sub-task.

**8. A secret broker**
- **Do:** keys (GitHub, email, APIs) stay in the core, which adds them to outgoing requests at the egress filter.
- **Why:** a sandbox or a model that never sees a key can't leak it.
- **Needs:** the egress filter (step 2).

**9. Web-touched jobs can't write memory without approval**
- **Do:** a job that read web content asks the person before saving to memory.
- **Why:** memory reaches every future chat, so it's the most valuable thing to poison.

## Before any profile that writes a lot

**10. Disk quotas, then files in and out by reference**
- **Do:** first, per-person quotas enforced by the operating system. Then big files through an inbox and an outbox: the model sees `report.pdf, 3.2 MB` and a preview, never the bytes.
- **Why:** one job mustn't fill the server's disk, and big files don't fit in an 8K context.
- **Open (decide with Lenos):** the quota mechanism (XFS project quotas, or a size-limited image per person).
- **When:** before a code profile, a download profile, or anything that writes more than the model types.

**11. Experiment mode**
- **Do:** one box with internet that runs code on its own for hours, sees none of your private files, and keeps its progress in folders on your disk. Details: [Experiment mode](Experiment%20mode.md).
- **Why:** most "download this and run it" work doesn't need your private files, so it needs no splitting or approval clicks.
- **Needs:** steps 2, 6 and 10.

**12. Your own folders**
- **Do:** let a person give files jobs access to folders beyond `~/Axol-workspace` (for example `~/Documents`). Read-only by default; writable only once undo (step 5) exists.
- **Why:** the end goal is working on your real files, not copies in a special folder.

**13. Code mode: the model writes a script that calls the tools**
- **Do:** a tool where the model writes a short script that calls the job's tools as functions (loops, filters, one result into the next). It runs **inside the job's own sandbox**, with a time limit, and only its output, size-limited, goes back to the model.
- **Why:** the local model has an 8K window and every reply takes seconds. A script can read 30 files and hand back three lines, where 30 tool calls would flood the window. It also says in its own words which calls go in order and which together.
- **Decided:** the script runs in a sandbox, never in the harness. Every tool it calls goes through the job's permission checks and counts toward its limits.
- **Open (decide with Lenos):**
  - the language (Python is already in the sandbox image);
  - how the script reaches the tools: inside the box directly, or back through the harness, so that each call is logged and checked;
  - whether the local model writes reliable scripts. Measure first.
- **Needs:** undo and the audit log (steps 5 and 6), because a script can change many files fast.

## Later, in other projects
- **A code profile:** package installs through the filter (Use Cases G5), and previews of a running app for its owner only (G8).
- **GPU leases for training jobs** (project 4).
- **Pausing and resuming jobs** (project 5, on the audit log from step 6).
- **Stronger isolation** (gVisor or micro-VMs): measured once experiment mode exists, then decided (see [Experiment mode](Experiment%20mode.md), "Walls").
