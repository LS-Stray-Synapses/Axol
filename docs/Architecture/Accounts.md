---
status: active
owner: Lenos
tags: [architecture, security, guide]
---
# Accounts: how logins work, and why

> [!note] In short
> Everyone who uses Axol has an account, **always**, even one person on one machine. Each person has their **own** chats, memory, workspace files and model choice, and nobody else can reach them, **not even admins, through Axol**. There are two roles, **admin** and **user**. New people join with a **one-time invite link**.
> This is project 2 of [Secure Axol](Secure%20Axol.md). The decisions are in [ADR-0006](../Decisions/ADR-0006-accounts.md); the full design and plan are in `docs/superpowers/`.

## Using it

### The very first time
1. Start Axol: `./axol start` (or `./axol update` after pulling this version).
2. Because nobody has an account yet, it prints a **setup link**:
   ```
   No accounts yet. Create the first admin here (works once, for 24 hours):
     http://127.0.0.1:8000/?setup=…
   ```
3. Open it, pick a username and a password (12 characters or more). You're now the first **admin**.
4. Whatever Axol already had from before accounts (memory, chats, workspace files) moves into **your** account. Nothing is lost.

Only someone who can see the server's terminal or logs gets that link. If it expires, restart Axol for a new one.

### Adding someone
1. Open the **People** tab (admins only). Type a username, choose *user* or *admin*, and press **invite**.
2. Axol shows a **link**. Send it to them however you like. It works **once**, for **24 hours**.
3. They open it, choose their own password, and they're in. Their password never travels.

### Every day
- Open Axol and log in. You stay logged in for up to 30 days (7 days if you don't use it).
- **Your name ▾** (top right) has *Change password* and *Log out*. Changing your password logs out your other devices.
- **Forgot a password?** An admin presses **new password link** next to the person in People.

### Reaching it over Meshnet
Run `./axol setup` again. When Meshnet is on, it asks **who should reach Axol**:
- *only this machine* (the default);
- *this machine and your Meshnet devices*.

Choose the second, then `./axol start` (and `./axol autostart on` again, so the boot service knows to wait for Meshnet). Axol then also listens on the Meshnet address, for example `http://100.92.14.7:8000`, and **everyone logs in**. Nothing else on your network or the internet can reach it.

---

## How it works

```mermaid
flowchart LR
    B["Browser"] -- "1. GET /api/me" --> A
    B -- "2. POST /api/login<br/>username + password" --> A
    A -- "3. cookie axol_session<br/>(HttpOnly, SameSite=Strict)" --> B
    B -- "4. /ws, /api/state, /plugins<br/>with the cookie" --> H

    subgraph HARNESS["Harness container"]
        A["Login seam<br/>modules/auth.py"]
        H["Socket + operations<br/>mock_server.py"]
        DB[("axol.db<br/>accounts · sessions · invites")]
        A --- DB
        H -- "who is this?" --> A
    end

    H --> U[("users/&lt;id&gt;/ and workspace/&lt;id&gt;/<br/>this person only")]
```

1. **The page asks "who am I?"** (`/api/me`) before anything else runs. With no session, it shows the login screen. With a `?setup=` or `?invite=` link, it shows the matching screen, and removes the token from the address bar straight away.
2. **Logging in** checks the password and sets a **session cookie**. The browser sends it automatically, and page scripts can't read it.
3. **Every door checks the session:** the WebSocket, the saved chats, and the plugin files. A socket also re-checks it **on every message**, so a person who's logged out, expired or disabled stops right there.
4. **The login seam** (`auth.current_user`) is the only place that answers "who is this?". A later login method, for example Pocket ID with passkeys, can answer the same question without changing anything else.

### Where things are stored
```
~/.local/share/axol/                (/data in the container)
  axol.db                           accounts, sessions, invites, approved plugins
  users/<user-id>/memory.md         what Axol remembers about this person
  users/<user-id>/sessions/*.jsonl  what the model saw, per chat
  users/<user-id>/conversations.json   their chat list, as shown on screen
~/Axol-workspace/<user-id>/         their files
```
The `<user-id>` is random, like `bf2af64ee7d040f1`, and **never the username**. Every path is built from the **session's** id, never from anything the browser sends. So even if Maria's browser sends Lenos's chat id, it only ever looks inside Maria's folder.

## Who can do what

| | User | Admin |
|---|---|---|
| Chat; own chats, memory and files | ✅ | ✅ |
| Choose the model for a chat (each chat remembers its own) | ✅ | ✅ |
| See the agent's tools | ✅ | ✅ |
| Turn on plugins an admin **approved** | ✅ | ✅ |
| Approve plugins, or load any plugin | ❌ | ✅ |
| Debug operations | ❌ | ✅ |
| **People:** invite, password links, disable, delete, roles | ❌ | ✅ |
| Read other people's chats, memory or files | ❌ | ❌ |

The server checks the role on **every** operation, in one table (`OPERATION_ROLES` in `mock_server.py`). Hiding a tab in the UI is only cosmetic.

## The rules, and why each one is there

| Rule | Why |
|---|---|
| **An account is always required** | There's no "login-free" mode that could be exposed by accident, and the same code runs everywhere |
| Passwords are stored as **Argon2id** hashes (`argon2-cffi`) | It's the current recommended way. A stolen database doesn't reveal passwords |
| Session, invite and setup tokens are stored only as **SHA-256** | A copy of the database lets nobody in. Checked: the database holds only 64-character hashes |
| Passwords are **at least 12 characters** | Length matters more than symbols. 12 is a sensible floor without a second factor |
| Sessions end after **7 days unused** or **30 days** in any case | A forgotten logged-in laptop doesn't stay a key for ever |
| Invite, reset and setup links work **once**, for **24 hours** | A link found later in a chat or email is useless |
| **5 wrong passwords** per username in 15 minutes, then a wait that doubles (30 s → 15 min) | Slows guessing to a crawl. The message is always "wrong username or password", so it doesn't reveal which names exist. Per address there's a looser **50**, because in the container every request appears to come from the same gateway address |
| Cookies are **HttpOnly** and **SameSite=Strict**; every POST checks **Origin** | Another website can't use your session or log you in or out |
| **Disabling** someone ends their sessions **and closes their open tabs** at once | Access ends when you say so, not at their next login |
| A **role change** counts from that person's next message | The socket re-reads the account each time |
| There's **always one active admin** | Nobody can lock everyone out of their own server |
| **Deleting** someone deletes their chats, memory and files too (after a confirmation) | Private data doesn't outlive the account. To keep it, disable instead |
| **Plugins** must be approved by an admin before users can turn them on | A plugin is code running in the page |
| The **file tools are confined** to the person's own folder (`modules/paths.py`) | `../` or a symlink can't reach anyone else's files. This was the gate before a second user |
| Memory entries record **when and from which chat** they were saved | A strange "fact" can be traced back |
| **Invite tokens never appear in the log** | Found while testing: uvicorn's request log wrote whole addresses, so now a filter replaces them with `…` |
| The **copy buttons** work over plain HTTP | Over Meshnet the page isn't "secure" in the browser's eyes, so the copy buttons fall back to an older method |

## Proven (2026-11-25)

In the real containers, with a real browser (Playwright) and throwaway folders:

| Check | Result |
|---|---|
| `./axol start` prints the setup link when there are no accounts | ✅ |
| The setup screen removes the token from the address bar | ✅ |
| First admin → app loads → a real chat through the model | ✅ |
| Admin has People; invite link created | ✅ |
| Maria joins from the invite in another browser | ✅ |
| Maria has no People tab and doesn't see the admin's chat | ✅ |
| The same invite link a second time | ✅ refused: "this link isn't valid any more" |
| Maria is disabled while her tab is open | ✅ her tab returns to the login screen |
| Log out, then log in as `ADMIN1 ` (other case, extra space); the chat is still there | ✅ |
| Six wrong passwords | 401 ×5, then **429** |
| `/api/me` and `/plugins/…` without a session | 401 |
| Database: sessions and invites | only SHA-256 hashes; passwords `$argon2id$` |
| The request log | `GET /?invite=…`, no token |
| Files on the host | owned by your user |

Plus **116 Python tests** and **109 UI tests**, including someone else's chat id, `../` paths, symlinks, expired and reused links, the last admin, and a demoted admin losing powers immediately.

## Troubleshooting

| Symptom | Fix |
|---|---|
| "Nobody has an account yet" screen, but no link | Run `./axol start` (it prints it) or `./axol logs axol-harness` and look for `setup link:`. Restart Axol for a fresh one |
| "this setup link isn't valid any more" | It expired or was used. Restart Axol for a new one (only while there are still no accounts) |
| "too many attempts: try again in N seconds" | Wait. A successful login of that username clears it |
| Logged out unexpectedly | 7 days unused, 30 days in total, a password change on another device, or an admin disabled you |
| An invite link from an admin using `127.0.0.1` over SSH | Links use the admin's own address. Replace `127.0.0.1:8000` with the address the person will use |
| "that's the last admin" | Make someone else an admin first |
| Copy says nothing over Meshnet | Some browsers block the fallback too. Select the text by hand |

## Not covered yet

- **HTTPS** over Meshnet, and with it passkeys and the "secure" cookie flag. Meshnet already encrypts the traffic.
- **Sharing** chats or files between people, and shared projects. The data model is ready (owners, ids).
- **Per-person disk quotas** and an audit log of tool calls (project 3).

Back to [Overview](Overview.md)
