---
tags: [index]
---
# Axol Vault

This vault contains the design notes, architecture docs, and decision records for **Axol**, a model-agnostic agent architecture with a working prototype runtime and browser UI.

This folder is an [Obsidian](https://obsidian.md) vault. Open `docs/` as a vault in Obsidian, or just read it on GitHub. Everything is plain Markdown.

## Current status

The repo is a working prototype:

- a React web UI in `web/`, and the harness in `mock_server.py` with its layers in `modules/`;
- it runs as two locked containers (model and harness), started with `./axol`;
- it has accounts with each person's own space, and the agent's file tools in a throwaway sandbox per job (in progress).

**What's done, in progress and planned, and where each is written down: [Roadmap](Roadmap.md).**

## Map

| Area | What lives there |
|------|------------------|
| [Architecture](Architecture/Overview.md) | One note per component, plus diagrams |
| [Decisions](Decisions/README.md) | Architecture Decision Records (ADRs): *why* we built it this way |
| [Research](Research/README.md) | Papers, prior art, experiments |
| [Meetings](Meetings/README.md) | Sync notes between contributors |
| [Reviews](Reviews/) | One note per branch up for review: what changed, what to check |
| [Templates](Templates/) | Note templates (insert with `Ctrl/Cmd+P → Templates: Insert template`) |

## Start here

0. [Roadmap and handoff](Roadmap.md): status, what's next, what changed
1. [Architecture overview](Architecture/Overview.md)
2. [Visual map (Canvas)](Architecture/Axol.canvas): open in Obsidian
3. [Front end / harness protocol](Architecture/Front%20end.md)
4. [How we work in this vault](Contributing.md)
5. [Secure Axol](Architecture/Secure%20Axol.md): where the project is going, in plain words
6. [Running Axol in containers](Architecture/Containers.md): how, and why each part is the way it is
7. [Accounts](Architecture/Accounts.md): logins, invites, roles, and each person's own space
8. [Sandboxes](Architecture/Sandboxes.md): where the agent's tools run, one throwaway container per job
