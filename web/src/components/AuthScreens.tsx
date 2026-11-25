// The screens before the app: log in, create the first admin (setup link), and
// choose a password (invite or reset link). Shown by main.tsx when /api/me says
// nobody is logged in. After success the page reloads into the app.

import { useState, type FormEvent, type ReactNode } from "react";
import { acceptInvite, login, readLinkToken, setupAdmin, type Outcome } from "../auth";

const MIN_PASSWORD = 12;

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-bg p-6 text-fg">
      <div className="w-full max-w-sm rounded-lg border border-border bg-panel p-6 shadow">
        <div className="mb-1 text-xs uppercase tracking-wide text-muted">Axol</div>
        <h1 className="mb-5 text-xl font-semibold">{title}</h1>
        {children}
      </div>
    </div>
  );
}

function Field(props: { label: string; type?: string; value: string; onChange: (v: string) => void; autoComplete: string }) {
  return (
    <label className="mb-3 block text-sm">
      <span className="mb-1 block text-muted">{props.label}</span>
      <input
        className="w-full rounded-md border border-border bg-bg px-3 py-2 outline-none focus:border-accent"
        type={props.type ?? "text"}
        value={props.value}
        autoComplete={props.autoComplete}
        onChange={(e) => props.onChange(e.target.value)}
      />
    </label>
  );
}

function useSubmit(action: () => Promise<Outcome>) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    const r = await action();
    setBusy(false);
    if (r.ok) window.location.replace("/"); // a fresh page, now logged in
    else setError(r.error);
  }
  return { error, busy, submit };
}

function Submit({ busy, label }: { busy: boolean; label: string }) {
  return (
    <button type="submit" disabled={busy} className="mt-2 h-10 w-full rounded-md bg-accent font-medium text-bg disabled:opacity-50">
      {busy ? "…" : label}
    </button>
  );
}

const ErrorLine = ({ text }: { text: string }) =>
  text ? <p role="alert" className="mb-2 text-sm text-danger">{text}</p> : null;

function passwordProblem(password: string, again: string): string {
  if (password.length < MIN_PASSWORD) return `Use at least ${MIN_PASSWORD} characters.`;
  if (password !== again) return "The two passwords don't match.";
  return "";
}

function LoginForm({ setupNeeded }: { setupNeeded: boolean }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const { error, busy, submit } = useSubmit(() => login(username, password));
  if (setupNeeded) {
    return (
      <Card title="Almost there">
        <p className="text-sm leading-6 text-muted">
          Nobody has an account yet. On the machine running Axol, <code>./axol start</code> (or the harness log) shows a
          one-time <b>setup link</b> for creating the first admin. Open that link.
        </p>
      </Card>
    );
  }
  return (
    <Card title="Log in">
      <form onSubmit={submit}>
        <Field label="Username" value={username} onChange={setUsername} autoComplete="username" />
        <Field label="Password" type="password" value={password} onChange={setPassword} autoComplete="current-password" />
        <ErrorLine text={error} />
        <Submit busy={busy} label="Log in" />
      </form>
      <p className="mt-4 text-xs text-muted">No account? Ask an admin for an invite link.</p>
    </Card>
  );
}

function SetupForm({ token }: { token: string }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [problem, setProblem] = useState("");
  const { error, busy, submit } = useSubmit(() => setupAdmin(token, username, password));
  return (
    <Card title="Create the first admin">
      <form
        onSubmit={(e) => {
          const p = passwordProblem(password, again);
          setProblem(p);
          if (p) e.preventDefault();
          else void submit(e);
        }}
      >
        <p className="mb-4 text-sm text-muted">This account looks after Axol: it can invite people and manage them.</p>
        <Field label="Username" value={username} onChange={setUsername} autoComplete="username" />
        <Field label="Password (12+ characters)" type="password" value={password} onChange={setPassword} autoComplete="new-password" />
        <Field label="Password again" type="password" value={again} onChange={setAgain} autoComplete="new-password" />
        <ErrorLine text={problem || error} />
        <Submit busy={busy} label="Create account" />
      </form>
    </Card>
  );
}

function InviteForm({ token }: { token: string }) {
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [problem, setProblem] = useState("");
  const { error, busy, submit } = useSubmit(() => acceptInvite(token, password));
  return (
    <Card title="Choose your password">
      <form
        onSubmit={(e) => {
          const p = passwordProblem(password, again);
          setProblem(p);
          if (p) e.preventDefault();
          else void submit(e);
        }}
      >
        <Field label="Password (12+ characters)" type="password" value={password} onChange={setPassword} autoComplete="new-password" />
        <Field label="Password again" type="password" value={again} onChange={setAgain} autoComplete="new-password" />
        <ErrorLine text={problem || error} />
        <Submit busy={busy} label="Save and log in" />
      </form>
    </Card>
  );
}

/** The link token is read once and then removed from the address bar (and history). */
const linkToken = readLinkToken(window.location.search);
if (linkToken) window.history.replaceState(null, "", "/");

export function AuthScreen({ setupNeeded }: { setupNeeded: boolean }) {
  if (linkToken?.kind === "setup") return <SetupForm token={linkToken.token} />;
  if (linkToken?.kind === "invite") return <InviteForm token={linkToken.token} />;
  return <LoginForm setupNeeded={setupNeeded} />;
}
