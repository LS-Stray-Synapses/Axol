---
status: planned
owner: Lenos
tags: [architecture, security, plan]
---
# Experiment mode (planned)

Let the agent download things, install packages and run code **on its own**, for hours, without
risking your files. Decided by Lenos, 2026-11-29. It's Axol's first way to run code.

## The idea

One throwaway box per experiment. It **has internet** but **sees none of your private files**.
So the main rule, that internet and private files never meet, holds without splitting the work
into separate jobs and without approval clicks.

| The box has | The box doesn't have |
|---|---|
| the web, through the filter (part 2) | your LAN, the VPN, or Axol itself |
| its own folders (below) | your workspace, chats, memory or keys |
| a long budget: hours, with CPU, memory and disk limits | a way to change anything outside its folders |

## Its folders, all on your disk

```
~/Axol-workspace/<you>/experiments/<name>/
  in/            files you pass in: copies, read-only
  work/          its working folder: code, packages, the dataset, caches
  checkpoints/   saved progress
  out/           results
```

Only these survive. Anything the box writes elsewhere is lost when it stops, on purpose.

## Passing in private files: two phases

A file in an online box **can leave your machine**. So:
1. **Online, without your files:** download the data and code, install packages.
2. **Offline, with your files:** a new box with the same `work/`, **no network**, and your files in `in/`.

Files that aren't private (public data, configs) can go in during phase 1.

## Checkpoints and restarts

- The code saves to `checkpoints/` every few minutes, and on start continues from the latest. The agent is told to write it that way.
- **After a restart** (the box, Axol or the whole machine), the experiment **continues by itself**: a fresh box, the same folders, the same phase, from the last checkpoint and the last finished step (design §7.1).
- Checkpoints are written under a temporary name, then renamed, and the last few are kept. A crash mid-save never leaves only a broken one.
- After **3 crashes in a row** it stops and tells you instead of looping.

## Getting results out

- At the end, the UI lists `out/`: names, sizes, previews. You **download** a file, or **keep** it, which copies it into your workspace.
- Nothing from `out/` runs on your machine. Anything that could run (scripts, programs, PyTorch `.pt` files) is flagged.
- **Model checkpoints are untrusted** too. Load or convert them (to safetensors or GGUF) **inside** the box only.

## Walls

- **A separate user** on the machine runs experiment boxes, with its own Podman. Even if code breaks out of its box, it lands as a user who can't read anyone's data.
- **Hardened rootless containers,** as for every sandbox, and automatic kernel security updates on the machine.
- **gVisor** (a stronger box): try it later and measure the cost (speed, GPU), then decide.
- **Its traffic is logged and limited,** because downloads or scans would come from your address.
- **No GPU at first.** GPU leases come with project 4.

## Needs first

- the internet filter (part 2, step 2);
- disk quotas and the outbox (step 10);
- the per-step log (step 6), to continue after a restart.

**Open (decide with Lenos):** the budget (hours, disk), and gVisor.

Back to [what's next](Sandboxes%20-%20next.md)
