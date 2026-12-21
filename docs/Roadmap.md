---
status: accepted
owner: Lenos
tags: [index, roadmap]
---
# Roadmap

What's done, what's next, and where each piece is written down. **Updated 2026-12-19.**
Keep it current when something changes state.

```mermaid
flowchart TB
    subgraph row1["Done · Nov 25"]
        direction LR
        s1["1 · Containers"] --> s2["2 · ./axol"] --> s3["3 · People<br/>and logins"]
    end

    subgraph row2["Done · Nov 26 – Dec 19"]
        direction LR
        s4["4 · Job sandboxes<br/>part 1"] --> s5["5 · Context<br/>meter"] --> s6["6 · Task B<br/>parallel tool calls"] --> s8["8 · Job sandboxes<br/>part 2: internet jobs"]
    end

    subgraph row3["Next"]
        direction LR
        s7["7 · Task A<br/>fit the context"] --> s9["9 · ./axol tune"]
    end

    subgraph row4["Then"]
        direction LR
        s10["10 · Job sandboxes<br/>part 3: undo,<br/>audit log"] --> s11["11 · Job sandboxes<br/>part 4: delegation,<br/>secrets, memory"] --> s12["12 · GPU server"]
    end

    subgraph row5["Later"]
        direction LR
        s13["13 · Watchdog<br/>and recovery"] --> s14["14 · Safe<br/>evolution"] --> s15["15 · Desktop app"] --> s16["16 · Windows<br/>and macOS"]
    end

    subgraph row6["Future work"]
        direction LR
        s17["17 · Task C<br/>tools in order"]
    end

    row1 --> row2 --> row3 --> row4 --> row5 --> row6

    classDef done stroke:#5cb85c,stroke-width:3px
    classDef review stroke:#3d8be8,stroke-width:3px
    classDef next stroke:#e8a33d,stroke-width:3px
    classDef planned stroke-dasharray:5 5

    class s1,s2,s3,s4,s5,s6,s8 done
    class s7,s9 next
    class s10,s11,s12,s13,s14,s15,s16,s17 planned
```
*Read left to right, top to bottom. Green: done. Orange: next. Dashed: planned.*


> [!important] The end goal
> The agent works on your personal files, and **nothing leaves without your OK, nothing is lost for good**.

## Continue from here

1. **Run and check it:** [Working on Axol](Development.md).
2. **Catch up** (on `main`, not reviewed by Stefanos yet): [Accounts](Architecture/Accounts.md) → [ADR-0006](Decisions/ADR-0006-accounts.md) → [Sandboxes](Architecture/Sandboxes.md) → [ADR-0007](Decisions/ADR-0007-job-sandboxes.md).
3. **Pick the next piece** (below), and follow [how a piece of work goes](Development.md).

## Next pieces

| Piece | Ready? |
|---|---|
| [Task C: tool calls that touch the same file run in order](Tasks/Task%20C%20-%20tools%20that%20must%20run%20in%20order.md) (a bug since task B: files can break in the sandbox) | yes, but decide how to implement it first (one idea: code mode) |
| [Task A: never overflow the model's window](Tasks/Task%20A%20-%20fit%20the%20context.md) | yes, after one decision (see "Open decisions") |
| `./axol tune`: the best model settings for each machine (design §12) | needs a spec |

## Status

| # | Project | Status | Read |
|---|---|---|---|
| 1 | Containers | ✅ | [Containers](Architecture/Containers.md) |
| 1b | `./axol` | ✅ | [Containers](Architecture/Containers.md) |
| 2 | People and logins | ✅ | [Accounts](Architecture/Accounts.md) |
| 3 | Job sandboxes | 🔶 part 2 of 4 ✅ | [Sandboxes](Architecture/Sandboxes.md), [what's next](Architecture/Sandboxes%20-%20next.md), [part 2 review](Reviews/2026-12-18%20Internet%20jobs.md), [experiment mode](Architecture/Experiment%20mode.md) |
| 4 | GPU server | planned | design §8 |
| 5 | Watchdog and recovery | planned | design §7 |
| 6 | Safe evolution | planned | design §9 |
| 7 | The desktop app | planned | design §11 |
| 8 | Windows and macOS (the last goal) | planned | design §12 |
| — | Fitting every machine (`./axol tune`, a settings screen) | planned | design §12 |
| — | Managing the context | the meter ✅, task A next | design §12 |
| — | Parallel tool calls (Task B) | ✅ | [Task B](Tasks/Task%20B%20-%20parallel%20tool%20calls.md), [review](Reviews/2026-12-07%20Parallel%20tool%20calls.md) |
| — | Internet jobs (part 2) | ✅ | [review](Reviews/2026-12-18%20Internet%20jobs.md) |

"Design" is [the design doc](superpowers/specs/2026-11-23-containerization-security-design.md), the source of truth for every project.

## What each project adds

| Project | In short |
|---|---|
| 3. Job sandboxes | Internet jobs, undo, an audit log, sub-agents, secrets, experiment mode, your own folders, code mode. Step by step: [what's next](Architecture/Sandboxes%20-%20next.md) |
| 4. GPU server | Approved models, swapping, a fair queue, GPU leases for training |
| 5. Watchdog and recovery | Stuck jobs caught, jobs resumed after a restart, pausing, backups |
| 6. Safe evolution | Axol improves itself under tests and approval, with rollback |
| 7. The desktop app | An app with a loading screen and an installer |
| 8. Windows and macOS | Containers in a VM on each; the GPU is the hard part (CUDA through WSL2; Metal on Mac) |
| Fitting every machine | `./axol tune` measures and picks the largest context this machine runs well; later, a settings screen |
| Managing the context | How (summaries, leaving things out, fresh sub-agents, retrieval) is left open; first the meter ✅, then task A |

## Open decisions (Lenos)

| Question | For |
|---|---|
| Count tokens with llama.cpp's `/tokenize`, or estimate? | Task A |
| How the internet filter works | decided: a filtering proxy (part 2) |
| How undo keeps old versions (a copy per file, or filesystem snapshots) | part 3 |
| How disk quotas are enforced | before big writes |
| The experiment budget (hours, disk); gVisor or not | experiment mode |
| How Macs run the model | project 8 |
| Whether trusted projects may mix internet and files | later |

## Updating an older install

`./axol update`, then **`./axol start` once**: the old `./axol` doesn't know the launcher yet.
