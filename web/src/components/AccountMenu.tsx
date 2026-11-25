// Who's logged in, in the header: change your password, or log out.

import { useState } from "react";
import { changePassword, currentUser, logout } from "../auth";
import { Popover } from "./Popover";

async function logOut() {
  await logout();
  window.location.replace("/"); // a fresh page: nothing of this person stays in memory
}

function PasswordForm({ done }: { done: () => void }) {
  const [old, setOld] = useState("");
  const [next, setNext] = useState("");
  const [message, setMessage] = useState("");
  return (
    <form
      className="mt-2 space-y-2"
      onSubmit={async (e) => {
        e.preventDefault();
        const r = await changePassword(old, next);
        if (r.ok) {
          setMessage("Changed. Other devices were logged out.");
          setTimeout(done, 1500);
        } else setMessage(r.error);
      }}
    >
      <input type="password" placeholder="current password" autoComplete="current-password" value={old}
        onChange={(e) => setOld(e.target.value)} className="w-full rounded border border-border bg-bg px-2 py-1 text-sm" />
      <input type="password" placeholder="new password (12+)" autoComplete="new-password" value={next}
        onChange={(e) => setNext(e.target.value)} className="w-full rounded border border-border bg-bg px-2 py-1 text-sm" />
      {message && <p className="text-xs text-muted">{message}</p>}
      <button type="submit" className="w-full rounded bg-accent px-2 py-1 text-sm text-bg">Change password</button>
    </form>
  );
}

export function AccountMenu() {
  const me = currentUser();
  const [changing, setChanging] = useState(false);
  if (!me) return null;
  return (
    <Popover label={<span className="text-sm">{me.username} ▾</span>} title="your account" data-testid="account-menu">
      {(close) => (
        <div className="w-60 p-3 text-sm">
          <div className="mb-2 text-muted">
            {me.username} · {me.role}
          </div>
          {changing ? (
            <PasswordForm done={() => { setChanging(false); close(); }} />
          ) : (
            <button type="button" className="block w-full rounded px-2 py-1 text-left hover:bg-bg" onClick={() => setChanging(true)}>
              Change password
            </button>
          )}
          <button type="button" className="mt-1 block w-full rounded px-2 py-1 text-left text-danger hover:bg-bg" onClick={() => void logOut()}>
            Log out
          </button>
        </div>
      )}
    </Popover>
  );
}
