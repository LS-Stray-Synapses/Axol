// A Storage-shaped object for conversations.ts, backed by the harness instead
// of localStorage. The chat list is personal, so it lives on the server in the
// person's own folder (GET/PUT /api/state/conversations) and nothing is left
// in a shared browser after logging out. conversations.ts doesn't know the
// difference: it reads one key and writes it (already debounced).

/** Storage holding one key: reads come from memory, writes also go to `save`. */
export function createServerStorage(key: string, initial: string | null, save: (value: string) => void): Storage {
  let value = initial;
  return {
    get length() {
      return value === null ? 0 : 1;
    },
    key: (i: number) => (i === 0 && value !== null ? key : null),
    getItem: (k: string) => (k === key ? value : null),
    setItem: (k: string, v: string) => {
      if (k !== key) return;
      value = v;
      save(v);
    },
    removeItem: (k: string) => {
      if (k === key) value = null;
    },
    clear: () => {
      value = null;
    },
  };
}

export async function loadConversationState(): Promise<string | null> {
  try {
    const r = await fetch("/api/state/conversations", { credentials: "same-origin" });
    if (!r.ok) return null;
    return ((await r.json()) as { value: string | null }).value;
  } catch {
    return null;
  }
}

export function saveConversationState(value: string): void {
  // keepalive lets a save started while the page closes still arrive (if it's small).
  void fetch("/api/state/conversations", {
    method: "PUT",
    credentials: "same-origin",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ value }),
    keepalive: value.length < 60_000,
  }).catch(() => {});
}
