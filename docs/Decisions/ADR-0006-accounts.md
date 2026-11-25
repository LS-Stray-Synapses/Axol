---
status: accepted
date: 2026-11-25
deciders: [Lenos]
tags: [adr, security]
---
# ADR-0006: Accounts inside Axol, always required

## Context

After project 1, anyone who could reach Axol's port *was* the user, and there was one of everything: memory, workspace, chat list, model choice. Lenos and Stefanos want to share a server over NordVPN Meshnet, each with their own space, and anyone cloning the repo should get that safely without effort. How it works: [Accounts](../Architecture/Accounts.md). Design: [people and logins](../superpowers/specs/2026-11-25-people-and-logins-design.md).

## Options considered

1. **Own accounts from proven pieces** (chosen): SQLite in `/data`, Argon2id (`argon2-cffi`), `secrets` tokens stored as SHA-256. No extra container; works over plain HTTP on `127.0.0.1` and Meshnet.
2. **Pocket ID** (passkey-only OIDC) as a third container: no passwords, proven code, but HTTPS is required everywhere and it's one more thing to install. Possible later through the login seam.
3. **Authentik / Authelia:** too heavy (PostgreSQL, Redis, 2 GB), or no admin page (YAML users).

## Decision

- An account is **always** required, even for one person on one machine.
- Roles **admin** and **user**, checked on every operation in one table. There's always at least one active admin.
- The first admin comes from a one-time **setup link** in the server log. Everyone else joins with a one-time **invite link** (24 h). Admins make password-reset links the same way.
- Each person's memory, chats, chat list and files live under their random **user id**. Paths come from the session, never from the browser. Admins can't read others' data through Axol.
- Sessions: HttpOnly, SameSite=Strict cookies, 7 days idle / 30 days absolute, re-checked on every socket message. Disabling closes open tabs.
- Login limits: 5 failures per username per 15 min, then a doubling wait. 50 per address, because in the container every client shares the gateway's address.
- Plugins need an admin's approval before users can load them. Debug operations are admin-only.
- The model belongs to the conversation. Memory entries record their source.
- Meshnet is a setup choice, and Axol binds only to that address and `127.0.0.1`.
- One login seam (`auth.current_user`) so OIDC can be added later.

## Consequences

- Positive: proven on 2026-11-25 in containers with a real browser (see Accounts, "Proven"). Old single-user data moves to the first admin.
- Negative: plain HTTP over Meshnet for now (no `Secure` cookie flag, a clipboard fallback). The chat list is saved as one JSON file per person, rewritten on each save. Invite links carry the admin's own address.
- Follow-ups: HTTPS (then passkeys / OIDC), sharing and shared projects, per-person quotas, the audit log (project 3).
