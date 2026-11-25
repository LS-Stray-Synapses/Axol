// Talking to the harness's /api (modules/auth.py): who am I, log in, set up the
// first admin, accept an invite, change password, log out. The session itself
// is an HttpOnly cookie: this code never sees or stores the token.

export type Role = "admin" | "user";
export interface Me {
  username: string;
  role: Role;
}
export type MeResult = { kind: "in"; user: Me } | { kind: "out"; setup: boolean };
export type Outcome = { ok: true; user?: Me } | { ok: false; error: string };
type Fetcher = typeof fetch;

export async function fetchMe(fetcher: Fetcher = fetch): Promise<MeResult> {
  try {
    const r = await fetcher("/api/me", { credentials: "same-origin" });
    const body = (await r.json().catch(() => ({}))) as { user?: Me; setup?: boolean };
    if (r.ok && body.user) return { kind: "in", user: body.user };
    return { kind: "out", setup: !!body.setup };
  } catch {
    return { kind: "out", setup: false }; // the harness is down: show the login screen
  }
}

async function post(path: string, body: unknown, fetcher: Fetcher): Promise<Outcome> {
  try {
    const r = await fetcher(path, {
      method: "POST",
      credentials: "same-origin",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = (await r.json().catch(() => ({}))) as { user?: Me; error?: string; detail?: string };
    return r.ok ? { ok: true, user: data.user } : { ok: false, error: data.error ?? data.detail ?? `error ${r.status}` };
  } catch {
    return { ok: false, error: "Axol can't be reached right now" };
  }
}

export const login = (username: string, password: string, fetcher: Fetcher = fetch) =>
  post("/api/login", { username, password }, fetcher);
export const setupAdmin = (token: string, username: string, password: string, fetcher: Fetcher = fetch) =>
  post("/api/setup", { token, username, password }, fetcher);
export const acceptInvite = (token: string, password: string, fetcher: Fetcher = fetch) =>
  post("/api/invite", { token, password }, fetcher);
export const changePassword = (old: string, next: string, fetcher: Fetcher = fetch) =>
  post("/api/password", { old, new: next }, fetcher);
export const logout = (fetcher: Fetcher = fetch) => post("/api/logout", {}, fetcher);

/** A setup (first admin) or invite (join / reset) link opens the app with ?setup= or ?invite=. */
export function readLinkToken(search: string): { kind: "setup" | "invite"; token: string } | null {
  const q = new URLSearchParams(search);
  const setup = q.get("setup");
  if (setup) return { kind: "setup", token: setup };
  const invite = q.get("invite");
  if (invite) return { kind: "invite", token: invite };
  return null;
}

// The logged-in person, for the parts of the UI that depend on the role.
let current: Me | null = null;
export const currentUser = () => current;
export const setCurrentUser = (u: Me | null) => void (current = u);
