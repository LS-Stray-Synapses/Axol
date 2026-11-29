---
tags: [index]
---
# Axol Vault

Design notes, guides and decisions for **Axol**: an agent that runs on your own machine, in locked containers, with an account per person.

Open `docs/` as a vault in [Obsidian](https://obsidian.md), or read it on GitHub. It's all plain Markdown.

## Start here

1. [Roadmap](Roadmap.md): what's done, what's next, open decisions
2. [Working on Axol](Development.md): run it, check it, how a piece of work goes
3. [Secure Axol](Architecture/Secure%20Axol.md): where the project is going, in plain words

## Guides

| Guide | What it covers |
|---|---|
| [Containers](Architecture/Containers.md) | how Axol runs, and why each part is the way it is |
| [Accounts](Architecture/Accounts.md) | logins, invites, roles, each person's own space |
| [Sandboxes](Architecture/Sandboxes.md) | where the agent's tools run: a throwaway box per job |
| [What's next for sandboxes](Architecture/Sandboxes%20-%20next.md) | the rest of project 3, step by step |
| [Experiment mode](Architecture/Experiment%20mode.md) | running code on its own, safely (planned) |
| [Threat Model](Architecture/Threat%20Model.md) | what we defend against, and what stops it |
| [Architecture overview](Architecture/Overview.md) | every component, plus the [visual map](Architecture/Axol.canvas) |

## Map

| Area | What lives there |
|------|------------------|
| [Architecture](Architecture/Overview.md) | One note per component, plus diagrams |
| [Decisions](Decisions/README.md) | Architecture Decision Records (ADRs): *why* we built it this way |
| [Research](Research/README.md) | Papers, prior art, experiments |
| [Meetings](Meetings/README.md) | Sync notes between contributors |
| [Reviews](Reviews/) | One note per branch up for review: what changed, what to check |
| [Tasks](Tasks/) | Small tasks, ready to build |
| [Contributing](Contributing.md) | How we write in this vault: links, diagrams, ADRs |
| [Front end](Architecture/Front%20end.md) | The browser ↔ harness protocol |
| [Templates](Templates/) | Note templates (insert with `Ctrl/Cmd+P → Templates: Insert template`) |
