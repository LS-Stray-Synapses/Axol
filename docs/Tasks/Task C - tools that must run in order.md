---
status: ready
owner: Lenos
tags: [task, bug]
---
# Task C: tool calls that touch the same thing run in order

**Why.** Since task B, every call in one reply starts at the same time. When two of them touch the same file, the order is lost:
- **"Write `notes.txt`, then read it"** may read the old text.
- **"Write, then delete"** may delete first.
- **Two writes to one file can break it.** In the sandbox, the MCP server runs each call in its own thread. Tested on 2026-12-13 through the real sandbox server, with two writes to one file at the same moment, 200 times: **84 times the file was neither text but a mix of both.**

Local mode is safe (its tools run one at a time), but the containers aren't.

## Do

1. **Run calls in the model's order, letting neighbouring read-only calls go together.** A call that changes something waits for every call before it, and every call after waits for it:
   ```
   [read a, read b, write c, read c, read d]
      └── together ──┘   alone    └─ together ─┘
   ```
2. **Know which tools are read-only.** Use MCP's `readOnlyHint` annotation, and mark our own: `list_files`, `read_file` and the `time` tools are read-only. **A tool that doesn't say counts as changing things.**
3. **Write files safely in `FileTools`:** write to a temporary file, then rename it over the real one (`os.replace`). A file is then always the old or the new version, never a mix, even if something does overlap or the machine crashes mid-write.

The 50-call limit, the UI's events (as each call finishes) and the history (in the model's order) stay as task B made them.

## Tests

- `[write a, read a]` in one reply: the read sees the new text.
- `[write a, delete a]`: the file is gone at the end.
- Two writes to one file through the real sandbox server, many times: **never a mixed file** (the race test above).
- Consecutive reads still run together (two 0.5 s reads take about 0.5 s).
- A tool with no read-only flag acts as a barrier.

Background: the reply on 2026-12-13, and task B's [review note](../Reviews/2026-12-07%20Parallel%20tool%20calls.md).
