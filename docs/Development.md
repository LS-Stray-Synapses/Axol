---
status: active
owner: Lenos
tags: [guide, development]
---
# Working on Axol

How to run it, check it, and add to it. What to build next: [Roadmap](Roadmap.md).

## Run it

From the repo root (more in the README, "Run it for development"):

```bash
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
AXOL_JOBS=local .venv/bin/uvicorn mock_server:app --port 8000 --reload   # the harness
cd web && npm run dev                                                    # the UI → http://localhost:5173
```

- **`AXOL_JOBS=local`** runs the file tools in the harness. Without it they need the launcher, which `./axol start` sets up.
- **An account is always required.** The first start prints a one-time link for the first admin.

## Check it

| What | Command | Count (2026-12-12) |
|---|---|---|
| Python | `.venv/bin/pytest -q` | 215 |
| UI types | `npm run typecheck` (in `web/`) | — |
| UI | `npm test` (in `web/`) | 117 |
| Browser | `npm run e2e` (in `web/`) | 22 |
| The real thing | `./axol rebuild`, then try it | — |

## How a piece of work goes

1. **Spec:** `superpowers/specs/<date>-<name>-design.md`, covering what, why, the options and "Done when". Copy [the part-1 spec](superpowers/specs/2026-11-26-job-sandboxes-part1-design.md).
2. **Plan:** `superpowers/plans/<date>-<name>.md`, with tasks, each with its tests. Copy [the part-1 plan](superpowers/plans/2026-11-26-job-sandboxes-part1.md); tick boxes as you go.
3. **Build:** tests first, then code, one commit per task.
4. **Prove it** in the real containers. Then write a guide in `Architecture/`, an ADR for big choices, rows in the [Threat Model](Architecture/Threat%20Model.md), and a note in `Reviews/`.
5. **Update the [Roadmap](Roadmap.md).**

New design questions are decided with Lenos, and the answer goes into the spec or an ADR.

## Rules in the code

- **Tools never raise.** They return text, starting with `error:` when something failed, and the UI shows that as a red card.
- **`modules/file_tools.py` ships alone** in the sandbox image, so it may import only `pathlib` and `.paths`. A test checks this.
- **The launcher** (`deploy/launcher/`) uses the standard library only, and takes no path, image, flag or mount from the harness.
- **Limits per job:** 50 tool calls, 10 minutes, `read_file` up to 50 KB, a sandbox message up to 1 MB.
- **Usage:** every model call asks llama.cpp for token counts. The turn's `done` event carries `input_tokens`, `output_tokens`, `context_tokens` (the fullest the window got) and `context_window` (from `/props`). The last two are optional.

## Traps we hit

| Trap | What to do |
|---|---|
| The harness image has only `requirements.txt`; the dev venv has more (`httpx` comes with the test tools) | After adding an import, `./axol rebuild` and check it starts. A missing package passes every test, then crashes the container |
| `podman-compose up --build` kept old containers running | Fixed: `./axol` now adds `--force-recreate` |
| Updating an older install | `./axol update`, then **`./axol start` once** (the old `./axol` doesn't know the launcher) |
| Links like `../modules/jobs.py` don't open in Obsidian | The vault is only `docs/`. They work on GitHub and in VS Code |
| `rootless netns: kill network process: permission denied` on a rebuild | Harmless Podman noise |
| `npm run e2e` fails on a fresh machine: Playwright has no browser yet | Once, in `web/`: `npx playwright install chromium` |
| `Task exception was never retrieved … BrokenPipeError` after `pytest -q` | Harmless: some launcher tests hang up on purpose, and `pump()` in `deploy/launcher/launcher.py` doesn't read that error. No test fails. Making it quiet is a small task for later |