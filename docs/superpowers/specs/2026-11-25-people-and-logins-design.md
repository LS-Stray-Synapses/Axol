---
status: done
date: 2026-11-25
owner: Lenos
tags: [design, security]
---
# Project 2: people and logins (design)

> **Done 2026-11-25.** How it turned out, and what was proven: [Accounts](../../Architecture/Accounts.md), [ADR-0006](../../Decisions/ADR-0006-accounts.md). Changes from this design: chats are saved as one JSON file per person rather than rows; the per-address login limit is 50, not 5; invite links use the admin's own address.

> Part of [the security roadmap](2026-11-23-containerization-security-design.md) (project 2). The simple version is in [Secure Axol](../../Architecture/Secure%20Axol.md).

## 1. Intent

Axol runs in locked containers (project 1), but anyone who can reach its port **is** the user, and there's only one of everything: one memory, one workspace, one list of chats, one model choice. Lenos and Stefanos want to use the same server (RTX 5080, reached over NordVPN Meshnet), each with their own space. Anyone who clones the repo should get the same safe setup without effort.

## 2. Goals, non-goals, anti-goals

**Goals**
- **An account is always required**, even for one person on one machine (decided 2026-11-25). There is no login-free mode.
- Two roles, **admin** and **user**. Lenos and Stefanos are admins. There's always at least one admin.
- **Each person has their own** chats, memory, workspace and model choice. Nobody sees anyone else's, **not even admins, through Axol.**
- New people join through **one-time invite links**. The first admin is created on the server itself.
- **Removing access takes effect at once:** disabling an account ends its open sessions.
- Axol can be reached **over Meshnet** once logins exist, and only through the address you choose.
- **Easy for anyone:** `./axol setup` and `./axol start` remain the whole install.
- Login sits behind **one seam** ("who is this, what's their role?"), so an OIDC login (Pocket ID or similar) can be added later without changing the rest.

**Non-goals (for now)**
- Sharing chats or files between people, and shared projects. The data model allows owners and members; the feature comes later.
- Passkeys, two-factor, and OIDC login (later, through the seam).
- Email (invites are links an admin passes on).
- Per-user disk quotas and an audit log of tool calls (project 3).
- Reaching Axol from the open internet. Meshnet or this machine only.

**Anti-goals (it fails even if it "works")**
- Any page, socket or file is reachable without a valid session (except the login and invite pages).
- One user can read another's chats, memory or files, by guessing an id, a path or a name.
- An admin can lock everyone out (removing or demoting the last admin).
- A removed person keeps using an already-open tab.
- Passwords, tokens or invite links are stored or logged in readable form.
- The install gets harder: an extra container, a database server, or manual config.

## 3. Where we start (from the code)

| Today | Where | Changes to |
|---|---|---|
| No login. `/ws` only checks `Origin` | `mock_server.py` | a session cookie is required on `/ws` and every operation |
| **One** `memory.md`, **one** workspace, **one** flat `sessions/` | `mock_server.py`, `modules/local_tools.py`, `modules/sessions.py` | everything under the user's own folder |
| **One** agent object; `model_change` sets the model for everyone | `mock_server.py` (`ws_endpoint`) | the model belongs to the conversation |
| The chat list **and every rendered message** live in the browser (`localStorage`, `axol.conversations.v1`) | `web/src/conversations.ts` | stored on the server, per user. The browser keeps nothing after logout |
| The file tools join filenames with no check (`../` escapes) | `modules/local_tools.py` | confined to the user's folder. **This is the gate: no second user before it's done** |
| Plugins: anyone can load any plugin from `plugins/` | `mock_server.py` (`plugins.*` operations) | admins approve plugins; users turn on approved ones |
| Debug operations open to anyone | `mock_server.py` (`debug.*`) | admin only |
| Port published on `127.0.0.1` only | `compose.yaml` | `127.0.0.1` and, optionally, the Meshnet address |

## 4. Approaches considered

- **A. Accounts inside Axol, built from proven pieces** (*chosen*, Lenos 2026-11-25). SQLite in `/data`, Argon2 for passwords, Python's `secrets` for tokens. Axol adds the glue: login, invites, roles, session revocation. No extra container, it works over plain HTTP on `127.0.0.1` and Meshnet, and roles live next to the data they protect. The cost is maintaining the glue, and passwords first.
- **B. Pocket ID**, a passkey-only OIDC provider, as a third container. There's no password to steal and the login code is proven. But it needs HTTPS everywhere, with no exceptions (certificates every device trusts), plus another container, and invite support wasn't confirmed. **Kept for later** as an optional login through the seam.
- Dropped: **Authentik** (PostgreSQL, Redis, ~2 GB RAM) and **Authelia** (users in YAML files, no admin page, OIDC still beta).

## 5. The design

### 5.1 Data on disk

```
/data/                       (~/.local/share/axol on the host)
  axol.db                    accounts, sessions, invites, conversations (SQLite)
  users/<user-id>/
    memory.md                that person's memory
    sessions/<conv-id>.jsonl what the model saw, per conversation (as ADR-0004)
/workspace/                  (~/Axol-workspace on the host)
  <user-id>/                 that person's files
```

- **`<user-id>`** is a random id that never changes. It is never the username, so renaming someone moves nothing, and names never become paths.
- **Every path** to a user's data is built by one function from the **session's** user id, never from anything the browser sends. Conversation ids from the browser are only looked up **inside that user's rows and folder**.
- **Existing data** (today's `memory.md`, `sessions/`, and the files in the workspace) moves into the **first admin's** space when the first admin is created, so Lenos keeps his history.

### 5.2 Accounts and roles (SQLite)

| Table | Holds |
|---|---|
| `users` | id, username (unique, case-insensitive), role (`admin` / `user`), password hash (Argon2id), disabled flag, created, last login |
| `sessions` | **hash** of the session token, user id, created, last seen, expires |
| `invites` | **hash** of the token, the account it's for, purpose (`join` / `reset`), created by, expires, used |
| `conversations`, `folders` | per user: id, owner, title, folder, order, created, updated, the rendered messages (JSON). Plus an empty `members` concept reserved for sharing later |

- Passwords use **Argon2id** (`argon2-cffi`, pinned), minimum 12 characters. Only the hash is stored.
- Tokens come from `secrets.token_urlsafe(32)`. The database stores only their SHA-256, so a stolen database copy holds no usable session or invite.
- **The last admin rule:** demoting, disabling or deleting the last active admin is refused.

### 5.3 Who can do what

| | User | Admin |
|---|---|---|
| Chat; own chats, memory and workspace (read and edit) | ✅ | ✅ |
| Choose the model **for their conversation** | ✅ | ✅ |
| Tools tab (read-only) | ✅ | ✅ |
| Turn on **approved** plugins | ✅ | ✅ |
| Load any plugin / approve plugins for everyone | ❌ | ✅ |
| Debug operations | ❌ | ✅ |
| People: invite, disable, delete, reset link, change role | ❌ | ✅ |
| Server status (who's online, model state) | ❌ | ✅ |
| Read **other people's** chats, memory or files | ❌ | ❌ |

Every server operation declares the role it needs. The check runs in **one place** before the operation, and the UI hiding a button is only cosmetic.

### 5.4 Signing in

- **Login page** (`/login`): username and password. On success the server sets a cookie named `axol_session` that is `HttpOnly` and `SameSite=Strict`, plus `Secure` when served over HTTPS. Its lifetime is **7 days idle, 30 days at most**. A logout button deletes the session server-side.
- **Login limits:** after **5 failed attempts** for a username or a client address within **15 minutes**, further tries wait, with the delay doubling up to 15 minutes. The answer is always the same "wrong username or password", so nobody can learn which names exist.
- **Every request is checked:** `/ws` refuses the upgrade without a valid session, in addition to the `Origin` check, and so do `/plugins` and the operations. The built UI's static files are public, because they contain no data; the page asks to log in.
- **The pages are part of the existing UI**, not separate server-rendered pages. The React app asks `GET /api/me` first. Without a session it shows the login screen; with `?setup=` or `?invite=` in the address it shows the "create your account" screen. The server side is a few JSON endpoints under `/api/` (login, logout, me, setup, accept invite, change password). In development, Vite forwards `/api` to the harness, the same way it already forwards `/ws`.
- **Forged requests:** `SameSite=Strict` cookies, JSON-only bodies, and the same `Origin` allow-list as `/ws` on every `/api` call that changes something.
- **Revocation:** disabling a user, resetting their password or deleting them deletes their sessions **and closes their open sockets**. The harness keeps the list of live connections per user.

### 5.5 Joining: invites and the first admin

- **The first admin:** when there are no users yet, the harness creates a **one-time setup link** and writes it to its log, for example `http://127.0.0.1:8000/setup?token=…`. `./axol start` shows it. Only someone with access to the server (its terminal or logs) can see it. It expires after 24 h or after use, and once an admin exists it never comes back.
- **Inviting:** an admin types a username, and Axol shows a **join link**, valid for **24 hours** and usable **once**. The new person opens it and picks their password. Unused links simply expire.
- **Forgotten password:** an admin creates a **reset link** the same way. Using it ends that person's existing sessions.
- **Users change their own password** from a small account menu.

### 5.6 Per-user agent state
- The agent loop gets the **user's** tools (`LocalTools` built from their workspace and memory paths) and the conversation's model for each turn. There's no shared mutable agent.
- **File tools are confined:** every filename is resolved, and anything outside the user's workspace folder (including through symlinks) is refused with an error the model can read. The UI's `workspace.*` operations use the same function.
- **Memory has a source:** each saved fact records when it was saved and from which conversation (design guard rail §5.3.1, in a minimal form).
- **Model per conversation:** `model_change` sets the model of the active conversation, which is stored with it. `model_list` reports that conversation's model.

### 5.7 Chats move to the server
- The UI's conversation store keeps its current shape and behaviour, but reads and writes **through operations** (`conversations.list / save / delete`, `folders.*`) instead of `localStorage`. Saving stays debounced, as today.
- **On first login after upgrading**, if the browser still holds `axol.conversations.v1`, the UI offers to **import** it into the account, then deletes it from the browser.
- **On logout**, the UI clears everything it holds in memory and storage.

### 5.8 Reaching it over Meshnet
- `./axol setup` gains one question, **"Who should reach Axol?"**: *only this machine* (default) or *this machine and Meshnet*. For Meshnet it shows the machine's Meshnet address and uses it.
- Compose then publishes the port on `127.0.0.1` **and** that address only, never `0.0.0.0`. `AXOL_ALLOWED_ORIGINS` includes the Meshnet address.
- **Plain HTTP over Meshnet** for now: Meshnet already encrypts traffic between devices. Two things follow. The copy buttons need a fallback, because browsers only allow the clipboard on secure pages. And cookies can't carry `Secure`. HTTPS (a small proxy with a private certificate) is a follow-up, and the same step unlocks passkeys and OIDC.
- Until project 2's gate (§5.6, file confinement) and logins are in, setup refuses the Meshnet option.

### 5.9 Development mode
Accounts are required in development too (the same code path everywhere). `axol.db` and `users/` live under `AXOL_DATA_DIR` (the repo root by default) and are added to `.gitignore`. `.containerignore` already denies them. The setup link appears in the `uvicorn` output on the first start.

### 5.10 The login seam
One interface in the harness: given a request, return `(user_id, username, role)` or "not logged in". Project 2 fills it with Axol's own accounts. An OIDC provider can fill it later; the rest of Axol only ever asks the seam.

## 6. Order of work (each step ships something usable)

1. **The gate:** file tools confined to a folder, with tests for `../`, absolute paths and symlinks.
2. **Accounts core:** SQLite schema, Argon2, sessions, the role check, the setup link, login and logout pages, `/ws` and operations require a session. Single user works end to end.
3. **Per-user data:** paths from the session, per-user agent tools and memory, model per conversation, the existing data moved to the first admin.
4. **Chats on the server,** with the import from the browser and clearing on logout.
5. **People page** (admin): invite, reset, disable, delete, roles, the last-admin rule, revocation closing live sockets.
6. **Plugins approval and admin-only operations.**
7. **Meshnet:** the setup question, binding, origins, the copy-button fallback. Proven from a second device.
8. **Prove it:** a checklist (another user's data unreachable by id, path or name; a revoked tab disconnects; the last admin can't be removed; login limits; no tokens in the database or logs), an ADR, and an updated threat model.

## 7. Decided by Lenos
- Accounts are always required, even for a single user.
- Approach A (own accounts from proven pieces), with OIDC possible later through a seam.
- Roles: admin and user. Lenos and Stefanos are admins. The balance in §5.3 was proposed by Claude and accepted ("sounds good").
- Invite links for new people. Meshnet for reaching the server. The server is at Lenos's place, and the admin role can move.

## 8. Calls made in this design (check these)
- Argon2id via `argon2-cffi`; a minimum of 12 characters; 7 days idle / 30 days absolute sessions; 5 tries per 15 min, doubling delay.
- Random user ids for folders, never names.
- Existing single-user data is moved to the first admin.
- First admin through a one-time setup link in the server log (no host-side Python packages needed).
- Plain HTTP over Meshnet now, HTTPS as a follow-up; the copy-button fallback.
- Chats stored in SQLite with their rendered messages, plus an import from the browser.
- Admins can't read other people's data through Axol.
- Login, setup and invite screens live inside the React app, backed by JSON endpoints under `/api/`. Forged requests are blocked with `SameSite=Strict`, JSON-only bodies and the Origin check.
- Accounts are required in development too.

## 9. Left to the builder
Exact table columns and indexes, how the pages and the People page look (matching the current UI), the operation names beyond those listed, and the shape of the login-limit store (in memory is fine for one harness process).
