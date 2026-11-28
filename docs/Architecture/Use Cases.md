---
status: brainstorm
owner: Lenos
tags: [vision, security]
---
# Use cases: what Axol should be able to do, and what the harness needs for it

> Brainstorm, 2026-11-28. Coding agents, training and fine-tuning models, swapping in the better model per task, long-horizon work, and other people's work, all checked against the secure design ([[Secure Axol]], the [design](../superpowers/specs/2026-11-23-containerization-security-design.md)). Each row says what it needs and whether the design already has it. **Gaps** are collected at the end.

The vision this builds on: run logs → [[Experience Store]] → [[Model Forge]] (train) → [[Evaluation]] (score) → [[Model Interface Layer]] (serve) → [[Harness Forge]] (tune the harness around it).

**Legend:** ✅ in the design · 🔶 partly · ❌ gap (see the end)

---

## 1. Making models: training and fine-tuning

| # | Use case | What it needs from the harness | Covered? |
|---|---|---|---|
| 1.1 | **Fine-tune a small model on your own work.** A LoRA/QLoRA adapter on a 7–8B model, trained on your chats, notes or code, so it learns your style and your projects | A **training profile**: a sandbox **with the GPU**, no network, the dataset mounted read-only, output to a staging folder; hours of runtime; pause/continue | ❌ GPU in a sandbox (G1), 🔶 long jobs (§7.2) |
| 1.2 | **Build the dataset from real runs.** Turn good trajectories (task → tool calls → result) into training examples, and failures plus their fixes into "correction" examples | The [[Experience Store]] with labels; **only the owner's runs**, with consent | 🔶 store planned, ❌ consent and ownership of training data (G4) |
| 1.3 | **Distillation.** A strong API model (the teacher) solves tasks, and a small local model (the student) learns from its answers | An **internet job** that calls the API through the **secret broker**; its answers flow one way into a files job as data | ✅ web job + broker (part 2, part 4) |
| 1.4 | **Preference tuning (DPO).** Your thumbs up and down, or "A was better than B", train the model to prefer what you like | Ratings captured per turn, stored with the run | 🔶 the UI has no rating yet |
| 1.5 | **Convert and quantize.** A Hugging Face model → GGUF → Q4, Q2 or PQ2 | A **conversion profile** (CPU-heavy, big disk); the result is a **file by reference** with its checksum recorded | 🔶 files by reference (§12 note), ❌ quotas (G6) |
| 1.6 | **Merge or stack adapters.** Combine a "coding" LoRA and a "your-style" LoRA | Same as 1.5 | 🔶 |
| 1.7 | **Train small helpers**: an embedding model for search over your docs, a classifier that routes tasks, a reranker | Same as 1.1, smaller | ❌ G1 |
| 1.8 | **Continual learning.** Re-train weekly from the new runs and compare with last week's | Scheduled jobs; versioned datasets and benchmarks | ❌ scheduled jobs (G7), ✅ versioned benchmarks ([[Model Forge]]) |

## 2. Choosing and swapping models

| # | Use case | What it needs | Covered? |
|---|---|---|---|
| 2.1 | **Pick the model per task.** Coding goes to a coder model, long documents to a long-context one, a quick question to a small fast one | The GPU server's approved list plus a **router** that uses benchmark scores | ✅ §8, §9 (model per task type) |
| 2.2 | **Swap mid-task.** The agent asks for a stronger model for a hard step, then goes back | The harness checks the job's permission list, then the GPU server swaps or queues | ✅ §8 |
| 2.3 | **Promote a model Axol trained itself.** From candidate to approved to live, with rollback | A **model registry with stages** (candidate → approved → live → retired); safety tests + benchmark + admin approval | 🔶 §9 covers harness versions, ❌ a model lifecycle (G2) |
| 2.4 | **Hot-swap adapters instead of whole models.** llama.cpp can load LoRA adapters next to a base model and change their weight at runtime, which is much cheaper than reloading 7 GB | The GPU server knows "base + adapters" as approved units | ❌ G3 |
| 2.5 | **A small model speeds up a big one** (speculative decoding: the small one drafts, the big one checks) | A GPU-server launch setting per model pair | ✅ settings live in the GPU server |
| 2.6 | **A/B in real use.** Some turns go to the candidate, results are compared, and nobody's work suffers | The router + the Experience Store | 🔶 §9 benchmarks run offline; online A/B isn't designed |
| 2.7 | **Other backends.** Ollama, API models (DeepSeek, Claude…) behind the same interface | §8 stage 4, secrets through the broker | ✅ |

## 3. Coding agent work

| # | Use case | What it needs | Covered? |
|---|---|---|---|
| 3.1 | **Edit a project, run its tests, fix, repeat** | A **code profile**: a shell, no network, the project mounted | 🔶 planned on the sandbox you built |
| 3.2 | **Install packages while working** (`pip`, `npm`) | Egress **only to package servers** (PyPI, npm), through the filter | ❌ G5 |
| 3.3 | **Clone from GitHub, work, open a pull request** | Web job → files by reference into an inbox → code job → PR through the broker, with approval of what leaves | 🔶 parts 2, 4 + files by reference |
| 3.4 | **Review someone's pull request**: read the diff, run the tests, write comments | Same as 3.3; the PR content is **untrusted** (it may contain instructions) | ✅ the rules treat it like web content |
| 3.5 | **Run a dev server and look at it** (a web app the agent built) | A **long-lived sandbox** + a preview the harness forwards, **only to its owner** | ❌ G8 |
| 3.6 | **Data analysis**: load a CSV, plot, report | Code profile + files by reference (the plot comes back as a file) | 🔶 |
| 3.7 | **Night-time maintenance**: update dependencies, run every test suite, report what broke | Scheduled jobs, background priority | ❌ G7, ✅ priority (§7.2) |
| 3.8 | **Debug from logs**: reproduce a failure from a log and fix it | Logs readable by the owner (admins: all) | ✅ §5.3 item 9 |
| 3.9 | **Write a new tool or MCP server** for itself | Project 6: the sandboxed plugin host, tests, approval | ✅ §9.1 |

## 4. Long-horizon work (hours to days)

| # | Use case | What it needs | Covered? |
|---|---|---|---|
| 4.1 | **"Port this module to Rust over the weekend"** | A **plan** saved as data, steps logged, resume after a restart, a budget measured in hours | ✅ §7.1, 🔶 budgets are 10 min today (per profile later) |
| 4.2 | **Keep working within an 8K context** | Context management: summaries of finished steps, a **project notes file** the agent keeps, retrieval of the relevant parts | 🔶 the [[Adaptation Loop]] mentions context handling; not designed |
| 4.3 | **Check in with a person at milestones** ("plan ready, OK to go on?") | Approval events; a notification when it's waiting | ✅ §5.3 item 8 |
| 4.4 | **Pause for someone else, continue later** | §7.2 | ✅ |
| 4.5 | **Split into parallel sub-tasks** (several workers on a bigger GPU) | Delegation only narrows; the GPU server's several workers; merging results | ✅ §5.3 item 2, §8 stage 3 |
| 4.6 | **Notice it's stuck** (looping, no progress) and fall back or stop | The watchdog | ✅ §10 |

## 5. Other people's work

| # | Use case | What it needs | Covered? |
|---|---|---|---|
| 5.1 | **Lenos and Stefanos steer one project together** | Shared projects: owner + members + roles | ✅ planned (§6 sharing) |
| 5.2 | **Use someone else's model or adapter from Hugging Face** | **Safe formats only** (GGUF, safetensors), a checksum, its license recorded, admin approval | 🔶 checksums ✅, ❌ format rule (G9) |
| 5.3 | **Use someone else's dataset** | The same supply-chain care; datasets are **untrusted content**: they may carry hidden instructions or poisoned examples | ❌ G9 |
| 5.4 | **Use someone else's MCP server** | An image + a profile; it never runs in the core | ✅ (answered 2026-11-27) |
| 5.5 | **Work alongside other agents** (another harness or agent sends tasks or results) | Their messages are untrusted, like web content; narrow interface | ✅ §5.3 item 2 |
| 5.6 | **Share a model you trained with Stefanos** | **A model trained on your data is your data**: it can repeat what it learned. Sharing it = sharing that data | ❌ G4 |
| 5.7 | **Import prompts, skills or harness settings from others** | The adjustable layer's tests and approval (§9) | ✅ |

## 6. Axol improving itself

| # | Use case | Covered? |
|---|---|---|
| 6.1 | Tune prompts and loop settings per model, from the Experience Store ([[Harness Forge]]) | ✅ §9 |
| 6.2 | Generate new benchmark cases from real failures ([[Evaluation]]) | ✅ planned |
| 6.3 | Learn which model is best at which task, and route accordingly | ✅ §9 |
| 6.4 | Train its own router or helper models (1.7) | ❌ G1 |
| 6.5 | Write its own tools and UI plugins | ✅ §9.1 |

---

## What every use case reduces to

Almost all of the above is built from the same handful of blocks:

| Block | Status |
|---|---|
| **Profiles** (what a sandbox may have) | ✅ part 1 built `files`; next: web, code, convert, train |
| **Files by reference** (inbox, outbox, staging) | 🔶 planned (design §12 note) |
| **Long jobs**: resume, pause, budgets per profile | 🔶 §7.1, §7.2 |
| **The GPU server as the only owner of the GPU** | 🔶 §8, but only for inference (G1) |
| **A registry** for models, adapters and datasets, with stages and approvals | 🔶 approved list only (G2) |
| **Experience Store + Evaluation** | 🔶 planned |
| **Secret broker + approval of what leaves** | ✅ part 4, part 2 |
| **Scheduler**: priorities, scheduled jobs, pausing | 🔶 §7.2, ❌ scheduled jobs (G7) |

## Gaps: what the secure design doesn't cover yet

*G1, G4 and G9 were added to the design on 2026-11-28 (§8, §6, §5.3 item 5). The rest wait for the projects they belong to.*

| Gap | The problem | Proposed answer |
|---|---|---|
| **G1. The GPU in a sandbox** (training, conversion, helpers) | Today only the model container has the GPU. A training job would need it too, and would fight the GPU server for 16 GB of VRAM | The GPU server stays the **only owner of the GPU**. A job asks it for a **GPU lease** ("8 GB for 3 hours"); the GPU server frees the memory (unloads or pauses inference workers, §7.2) and the launcher starts that one sandbox with the GPU device. When the lease ends, inference comes back. A training profile: GPU, **no network**, dataset read-only, output to staging |
| **G2. A model lifecycle** | §9 promotes *harness* versions, not *models* Axol made | One **registry** for models, adapters and datasets: `candidate → approved → live → retired`. Promotion = the same gate as §9 (safety tests, benchmark, admin approval), plus checksum and license recorded. Rollback = make the previous one live again |
| **G3. Adapters as units** | Swapping whole models is slow; adapters are cheap but not in the approved list | The approved list holds **base + adapter** combinations; the GPU server loads the base once and switches adapters per request |
| **G4. Ownership of training data and of trained models** | A model can memorise and repeat its training data. A model trained on Lenos's chats would leak them to whoever uses it | **A trained model has an owner and the same privacy as its data.** Training uses only the owner's runs (or data they explicitly allow); sharing the model is a deliberate share, like sharing the data; admins don't get to train on other people's runs |
| **G5. Package installs for code jobs** | Code jobs need `pip`/`npm`, but have no network | A code profile with egress **only to package servers** through the filter, or a local package mirror; versions pinned in the project's lock file |
| **G6. Disk quotas** | Already noted in the design (§12) | OS-enforced per-user quotas before any profile that writes a lot |
| **G7. Scheduled jobs** | Nightly maintenance and weekly re-training have no trigger | The scheduler can start jobs on a timetable, as the owner, with the owner's permission list, at background priority |
| **G8. Previews of running services** | A web app in a sandbox can't be looked at | The harness forwards one port from a long-lived code sandbox, **only to its owner's logged-in browser**, never to the network |
| **G9. Safe formats and untrusted datasets** | Some model formats (PyTorch `.bin`/`.pt`, which are pickle) **run code when loaded**; datasets can carry hidden instructions or poisoned examples | Load only **GGUF and safetensors**; convert anything else inside a sandbox, never in the core. Datasets from outside are untrusted content: they go through the inbox, and training on them needs the owner's OK |

## A worked example: Axol trains a coding helper and starts using it

1. **The data.** Lenos marks 200 good coding runs. A files job builds a dataset (JSONL) from **his** runs only (G4) and puts it in staging, by reference.
2. **The lease.** The training job asks the GPU server for 12 GB for 2 hours (G1). The GPU server waits for a quiet moment, pauses inference (§7.2), and grants the lease.
3. **The training.** The launcher starts a **train** sandbox: the GPU, no network, the dataset read-only, an outbox for the adapter. It writes checkpoints, so it can pause if Stefanos needs the GPU (§7.2).
4. **The candidate.** The adapter lands in the registry as a `candidate`, with its checksum (G2, G9: safetensors or GGUF only).
5. **The test.** Benchmarks run on the old and new versions side by side, plus the safety tests (§9). The scores go to the Experience Store.
6. **The approval.** Lenos sees "coding tasks: 61% → 74%, safety tests passed" and approves. It becomes `live` **for Lenos** (G4), as an adapter on the base model (G3).
7. **The use.** The router sends Lenos's coding turns to base + adapter (2.1). If it starts failing, the watchdog falls back to the previous one (§10), and rollback is one click.

Every step goes through a wall that already exists or is listed above: profiles, the launcher, the GPU server, the registry, approvals, ownership.

Back to [Overview](Overview.md)
