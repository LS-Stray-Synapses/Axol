---
status: ready
owner: Lenos
tags: [task]
---
# Task A: never send the model more than its window

**Why.** On 2026-11-29 a model asked for 29 file reads in one go: 63,460 tokens against a window of 8,192. llama.cpp refused, and the UI showed a raw error. The results stayed in the chat's history, which is sent with every message, so **that chat failed on every message after that**. Any long chat will hit the same wall.

**Decide first (with Lenos):** count the tokens with llama.cpp's `/tokenize` (exact; he prefers numbers from llama.cpp) or estimate them from the characters (no extra request).

## Do

- **Know the window:** read it from llama.cpp's `/props`, as the context meter already does (`modules/models.py`).
- **Fit before every model call** (a new `modules/context.py`, `fit(messages, budget)`):
  1. keep room for the tool list and for the model's thinking and answer;
  2. replace the **oldest tool results** first, each with a note: `[left out to fit the model's context: 6,700 characters. Call the tool again if you need it.]`;
  3. if that's not enough, drop the **oldest whole turns**, never half a turn;
  4. never drop the system prompt or the current message, and keep every tool call's reply.
- **Fit only what's sent.** The saved history stays whole, so a chat that's already too big works again.
- **If llama.cpp still refuses,** try once with half the room, then stop with a readable message.

## Tests

- A chat that fits is sent unchanged.
- The oldest results go first; the newest stays.
- Every tool call still has its reply.
- The saved history isn't changed.
- Old turns go whole.
- A "too big" error from the server becomes a readable message.

## Later

How to manage the context beyond this (summaries, sub-agents, retrieval) is left open: see the design, §12, "Track: managing the context".
