// Admins only (registered for admins, and every people.* operation is checked
// on the server too). Invite someone, make a new password link, disable,
// delete, or change a role. Links are shown once to pass on; they work once,
// for 24 hours.

import { useState } from "react";
import { callOperation } from "../backend";
import { copyWithSelection } from "../components/CodeBlock";
import { useOperation } from "./useOperation";

interface Person {
  id: string;
  username: string;
  role: "admin" | "user";
  disabled: boolean;
  active: boolean; // has chosen a password
  online: boolean;
  you: boolean;
}

function parsePeople(raw: unknown): Person[] {
  if (!Array.isArray(raw)) throw new Error("people.list did not return a list");
  return raw as Person[];
}

function status(p: Person): { text: string; style: string } {
  if (p.disabled) return { text: "disabled", style: "text-danger" };
  if (!p.active) return { text: "invited", style: "text-accent" };
  if (p.online) return { text: "online", style: "text-ok" };
  return { text: "", style: "text-muted" };
}

function Link({ username, link, onDone }: { username: string; link: string; onDone: () => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="mb-3 rounded border border-accent/50 bg-bg p-2 text-xs">
      <div className="mb-1 text-muted">Send this to {username}. It works once, for 24 hours:</div>
      <div className="break-all font-mono">{link}</div>
      <div className="mt-2 flex gap-2">
        <button type="button" className="rounded border border-border px-2 py-0.5"
          onClick={async () => {
            const ok = navigator.clipboard && window.isSecureContext
              ? await navigator.clipboard.writeText(link).then(() => true, () => false)
              : copyWithSelection(link);
            setCopied(ok);
          }}>
          {copied ? "copied" : "copy"}
        </button>
        <button type="button" className="rounded px-2 py-0.5 text-muted" onClick={onDone}>done</button>
      </div>
    </div>
  );
}

export function PeopleTab() {
  const [people, refresh] = useOperation("people.list", parsePeople);
  const [username, setUsername] = useState("");
  const [role, setRole] = useState<"user" | "admin">("user");
  const [link, setLink] = useState<{ username: string; link: string } | null>(null);
  const [error, setError] = useState("");

  async function run(op: string, args: Record<string, unknown>, confirmText?: string) {
    if (confirmText && !window.confirm(confirmText)) return;
    setError("");
    try {
      const r = await callOperation(op, args);
      if (r && typeof r === "object" && "link" in r) setLink(r as { username: string; link: string });
      refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <div className="p-3 text-sm">
      <form
        className="mb-3 flex gap-1"
        onSubmit={(e) => {
          e.preventDefault();
          if (!username.trim()) return;
          void run("people.invite", { username, role }).then(() => setUsername(""));
        }}
      >
        <input value={username} onChange={(e) => setUsername(e.target.value)} placeholder="username to invite"
          className="min-w-0 flex-1 rounded border border-border bg-bg px-2 py-1" />
        <select value={role} onChange={(e) => setRole(e.target.value as "user" | "admin")}
          className="rounded border border-border bg-bg px-1">
          <option value="user">user</option>
          <option value="admin">admin</option>
        </select>
        <button type="submit" className="rounded bg-accent px-2 text-bg">invite</button>
      </form>

      {link && <Link {...link} onDone={() => setLink(null)} />}
      {error && <p role="alert" className="mb-2 text-xs text-danger">{error}</p>}
      {people.status === "error" && <p className="text-xs text-danger">{people.error}</p>}

      <ul className="space-y-2">
        {people.status === "ok" &&
          people.data.map((p) => {
            const s = status(p);
            return (
              <li key={p.id} className="rounded border border-border p-2" data-person={p.username}>
                <div className="flex items-center justify-between">
                  <span className="font-medium">
                    {p.username}
                    {p.you && <span className="text-muted"> (you)</span>}
                  </span>
                  <span className="text-xs text-muted">
                    {p.role} <span className={s.style}>{s.text}</span>
                  </span>
                </div>
                <div className="mt-1 flex flex-wrap gap-x-3 text-xs text-muted">
                  <button type="button" className="hover:text-fg" onClick={() => void run("people.reset", { id: p.id })}>
                    {p.active ? "new password link" : "new invite link"}
                  </button>
                  <button type="button" className="hover:text-fg"
                    onClick={() => void run("people.role", { id: p.id, role: p.role === "admin" ? "user" : "admin" })}>
                    make {p.role === "admin" ? "user" : "admin"}
                  </button>
                  {p.disabled ? (
                    <button type="button" className="hover:text-fg" onClick={() => void run("people.enable", { id: p.id })}>enable</button>
                  ) : (
                    <button type="button" className="hover:text-fg"
                      onClick={() => void run("people.disable", { id: p.id }, `Disable ${p.username}? Their open tabs close now.`)}>
                      disable
                    </button>
                  )}
                  <button type="button" className="text-danger/80 hover:text-danger"
                    onClick={() => void run("people.delete", { id: p.id }, `Delete ${p.username} and all their chats, memory and files? This can't be undone.`)}>
                    delete
                  </button>
                </div>
              </li>
            );
          })}
      </ul>
    </div>
  );
}
