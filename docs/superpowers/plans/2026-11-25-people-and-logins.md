# People and logins: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** every request to Axol belongs to a logged-in person, and each person has their own chats, memory, workspace and model choice. Two roles (admin, user), invite links, and reachable over Meshnet.

**Architecture:** Accounts live in one SQLite file (`/data/axol.db`), with Argon2id passwords and token hashes. A login *seam* (`modules/auth.py`) turns a request's cookie into a `User`. `/api/*` JSON endpoints handle login, setup and invites; `/ws` and every operation require a session. Per-user paths come from one function fed by the session. The React app shows login, setup and invite screens before booting the chat UI, and stores conversations on the server instead of `localStorage`.

**Tech stack:** FastAPI, sqlite3 (stdlib), argon2-cffi 25.1.0, `secrets`; React/TypeScript/Vitest; Podman compose.

**Spec:** [docs/superpowers/specs/2026-11-25-people-and-logins-design.md](../specs/2026-11-25-people-and-logins-design.md)

## Global constraints
- An account is **always** required: no login-free path, in development too.
- Passwords: Argon2id, at least **12** characters. Tokens: `secrets.token_urlsafe(32)`, stored only as SHA-256.
- Sessions: cookie `axol_session`, `HttpOnly`, `SameSite=Strict` (plus `Secure` over HTTPS), **7 days** idle, **30 days** absolute.
- Login limit: **5** failures per username or client address in **15 minutes**, then a doubling delay capped at 15 minutes. Always the same error message.
- Invites and resets: one-time, **24 hours**. Setup link: one-time, 24 hours, only while no user exists.
- Never fewer than one active admin.
- User folders are named by a random user id, never by a username. Paths come from the session, never from the browser.
- Admins can't read other people's data through Axol.
- Commits in Lenos's name, with no Claude attribution.

## Review focus
1. **Someone else's conversation id** sent over the socket (`user_message`, `sessions.delete`) must act only on the sender's own data. Test: user B deletes and chats with user A's id, and A's log is untouched. (Task 3)
2. **A revoked person with an open tab** must lose the socket at once. Test: disabling the user closes their live socket. (Task 5)
3. **Filenames like `../x`, `/etc/passwd` and symlinks** in every file tool and `workspace.*` operation must be refused. (Task 1)
4. **Username case and spaces** (`Maria`, ` maria `) must not create two accounts or bypass the login limit. (Task 2)
5. **The upgrade from single-user data:** the first admin gets the existing memory, sessions and workspace files, and nothing is lost. (Task 3)

---

### Task 1: The gate, confined file paths
**Files:** create `modules/paths.py`; modify `modules/local_tools.py`, `mock_server.py` (`workspace.read`/`workspace.list`); test `tests/test_paths.py`.
**Produces:** `confined(root: Path, name: str) -> Path`, which raises `PathError(ValueError)` for anything outside `root` after resolving (`..`, absolute paths, symlinks out). An empty name is refused.
- [x] Tests: allowed nested file; `../x`, `/etc/passwd`, `a/../../x` and a symlink pointing outside are refused; a symlink inside is allowed.
- [x] Implement; use it in `read_file`, `write_file` (create parent folders inside the root), `delete_file` and `workspace.read`. Errors come back as text the model can read (`error: …`).
- [x] Run all tests, then commit.

### Task 2: Accounts core
**Files:** create `modules/accounts.py`, `modules/ratelimit.py`; tests `tests/test_accounts.py`, `tests/test_ratelimit.py`; `requirements.txt` + `pyproject.toml` (`argon2-cffi==25.1.0`).
**Produces:**
- `User(id: str, username: str, role: str, disabled: bool)`
- `Accounts(db_path: Path, clock=time.time)` with:
  `user_count() -> int`, `create_user(username, password, role) -> User`, `check_password(username, password) -> User | None`, `get(user_id) -> User | None`, `list_users() -> list[User]`, `set_role(user_id, role)`, `set_disabled(user_id, bool)`, `delete_user(user_id)`, `set_password(user_id, password)`, `start_session(user_id) -> str`, `session_user(token) -> User | None` (touches last-seen), `end_session(token)`, `end_sessions(user_id)`, `create_invite(user_id, purpose) -> str`, `use_invite(token, password) -> User | None`, `setup_token() -> str | None` (creates one if no users), `use_setup_token(token, username, password) -> User | None`
- `LastAdminError`, `PasswordTooShort`, `UsernameTaken` (all `ValueError`)
- `LoginLimiter(clock=time.time)` with `check(key) -> float` (seconds to wait, 0 = go), `failure(key)`, `success(key)`
- [x] Tests: hashes aren't the password; case and spaces in usernames are normalised; idle and absolute expiry (injected clock); a disabled user has no session; `end_sessions`; invites are single-use and expire; the setup token works only while there are no users and only once; the last admin can't be demoted, disabled or deleted; the database holds no raw tokens.
- [x] Implement with `sqlite3` (WAL mode, a short-lived connection per call), then commit.

### Task 3: The login seam, the API, and per-user data
**Files:** create `modules/auth.py`, `modules/userspace.py`; modify `mock_server.py`, `modules/agent.py`, `modules/settings.py` (unchanged variables); tests `tests/test_api.py`, `tests/test_userspace.py`; update `tests/test_ws_origin.py`.
**Produces:**
- `auth.current_user(request_or_ws) -> User | None`, the seam
- `/api/me`, `/api/login`, `/api/logout`, `/api/setup` (GET reports whether setup is needed; POST takes a token, username and password), `/api/invite` (POST takes a token and password), `/api/password` (POST takes old and new)
- `UserSpace(data_dir, workspace_dir, user_id)` with `.memory_file`, `.sessions`, `.workspace`, `.tools() -> LocalTools`
- `migrate_legacy(data_dir, workspace_dir, space)`
- `Agent.run_agent(text, messages, model_name=None, tools=None)` takes the per-turn tools and model
- [x] Tests: `/ws` without a session is refused; with one it works; the setup flow creates an admin and moves the legacy data; login sets the cookie with the right flags; the login limit gives 429 after 5 failures; two users get separate memory, sessions and workspace; **user B can't delete or continue A's conversation**; `model_change` affects only that socket.
- [x] Implement: the harness prints `[accounts] setup link: http://127.0.0.1:<port>/?setup=<token>` while there are no users. `/api` POSTs check `Origin`. Each socket remembers its user and model. Operations get a role table. `save_memory` records its source (`(saved YYYY-MM-DD, chat <id>)`). Commit.

### Task 4: The UI, part 1: login and setup screens, chats on the server
**Files:** create `web/src/auth.ts`, `web/src/components/AuthScreens.tsx`, `web/src/serverStorage.ts`; modify `web/src/main.tsx`, `web/src/App.tsx` (account menu), `web/vite.config.ts` (proxy `/api`), `web/src/components/CodeBlock.tsx` (clipboard fallback); tests `web/tests/unit/serverStorage.test.ts`, `web/tests/unit/auth.test.ts`. Server: `/api/state/conversations` (GET/PUT, per user).
- [x] Tests: the server storage adapter returns the loaded value and saves on `setItem`; `me()` maps 401 to "logged out".
- [x] Implement: boot only after `me()`. Import the browser's old `axol.conversations.v1` once, then remove it. Logout clears and reloads. A socket close that `me()` reports as logged out sends you back to the login screen. Each conversation remembers its model, and switching conversations sends `model_change`. Commit.

### Task 5: The People page (admin)
**Files:** create `web/src/builtin/PeopleTab.tsx`; modify `web/src/builtin/index.tsx`, `mock_server.py` (operations `people.list`, `people.invite`, `people.reset`, `people.disable`, `people.enable`, `people.delete`, `people.role`); tests in `tests/test_api.py`.
- [x] Tests: a user can't call `people.*`; an invite link works once; disabling closes the user's live socket; the last-admin errors come back as readable messages.
- [x] Implement, then commit.

### Task 6: Plugins approval and admin-only operations
**Files:** `mock_server.py` (an approved list in the database, `plugins.approve`/`plugins.unapprove`, `debug.*` for admins only), `web/src/builtin/PluginsTab.tsx`; tests in `tests/test_api.py`.
- [x] Tests: a user can load only approved plugins; a user gets "forbidden" for `debug.echo`.
- [x] Implement, then commit.

### Task 7: Meshnet
**Files:** `deploy/axolctl.py` (the setup question, Meshnet address detection in `100.64.0.0/10`, `AXOL_MESHNET_ADDRESS`), `compose.yaml` (a second published port, defaulting to the local-only `127.0.0.2`; origins), `tests/test_axolctl.py`.
- [x] Tests: address detection from `ip -4 -o addr` output; the origins string includes the Meshnet address.
- [x] Implement; `./axol start` prints the setup link when no admin exists. Commit.

### Task 8: Prove it and explain it
**Files:** `docs/Architecture/Accounts.md` (how it works and why, easy to follow), `docs/Decisions/ADR-0006-accounts.md`, `docs/Architecture/Threat Model.md`, `README.md`, the design's status.
- [x] Run the full checklist in containers (isolation by id, path and name; revocation; the last admin; the login limit; no raw tokens in the database or logs), and record the results.
- [x] Commit and push.
