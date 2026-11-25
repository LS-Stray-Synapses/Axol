"""Accounts: who may use Axol, and in which role. One SQLite file in the data folder.

What's stored, and how:
- passwords only as Argon2id hashes (argon2-cffi), never in readable form;
- session, invite and setup tokens only as their SHA-256. The browser holds the
  real token, so a copy of this database lets nobody in;
- users are known inside Axol by a random id. Folders use the id, never the
  username, so names never become paths and renaming moves nothing.

Rules this file enforces (see docs/Architecture/Accounts.md):
- usernames are lower-case, 1-32 of a-z 0-9 . _ - (leading letter or digit);
- passwords are at least 12 characters;
- a session ends after 7 days without use, and after 30 days in any case;
- invite, reset and setup links work once, for 24 hours;
- there is always at least one active admin.
"""

import hashlib
import re
import secrets
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

IDLE_SECONDS = 7 * 24 * 3600
ABSOLUTE_SECONDS = 30 * 24 * 3600
INVITE_SECONDS = 24 * 3600
MIN_PASSWORD = 12
MAX_PASSWORD = 1024  # hashing a megabyte "password" would be a cheap way to burn CPU
ROLES = ("admin", "user")
_USERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,31}$")

_hasher = PasswordHasher()  # Argon2id with the library's recommended settings
# Checked against when the username doesn't exist, so a wrong name takes as
# long as a wrong password and the timing doesn't reveal which names exist.
_DUMMY_HASH = _hasher.hash("not a real password, only for timing")


class UsernameTaken(ValueError):
    pass


class PasswordTooShort(ValueError):
    pass


class LastAdminError(ValueError):
    pass


@dataclass(frozen=True)
class User:
    id: str
    username: str
    role: str
    disabled: bool


def normalize_username(name: str) -> str:
    name = (name or "").strip().lower()
    if not _USERNAME.match(name):
        raise ValueError("a username is 1-32 letters, digits, '.', '_' or '-', starting with a letter or digit")
    return name


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _check_password_rules(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise PasswordTooShort(f"a password needs at least {MIN_PASSWORD} characters")
    if len(password) > MAX_PASSWORD:
        raise ValueError("that password is too long")


_SCHEMA = """
create table if not exists users (
    id text primary key,
    username text not null unique,
    role text not null check (role in ('admin', 'user')),
    pw_hash text,                      -- null until an invite is accepted
    disabled integer not null default 0,
    created real not null,
    last_login real
);
create table if not exists sessions (
    token_hash text primary key,
    user_id text not null references users(id) on delete cascade,
    created real not null,
    last_seen real not null
);
create table if not exists invites (
    token_hash text primary key,
    user_id text not null references users(id) on delete cascade,
    purpose text not null check (purpose in ('join', 'reset')),
    created real not null
);
create table if not exists setup (
    token_hash text primary key,
    created real not null
);
create table if not exists approved_plugins (
    name text primary key              -- plugins any user may turn on
);
"""


class Accounts:
    def __init__(self, db_path: Path, clock=time.time):
        self.db_path = Path(db_path)
        self.clock = clock
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.execute("pragma journal_mode = wal")
            db.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.db_path, timeout=10)
        db.execute("pragma foreign_keys = on")
        db.row_factory = sqlite3.Row
        return db

    def _query(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with closing(self._connect()) as db, db:
            return db.execute(sql, args).fetchall()

    @staticmethod
    def _user(row: sqlite3.Row | None) -> User | None:
        if row is None:
            return None
        return User(row["id"], row["username"], row["role"], bool(row["disabled"]))

    # ------------------------------------------------------------------ users

    def user_count(self) -> int:
        return self._query("select count(*) as n from users")[0]["n"]

    def get(self, user_id: str) -> User | None:
        rows = self._query("select * from users where id = ?", (user_id,))
        return self._user(rows[0] if rows else None)

    def by_name(self, username: str) -> User | None:
        try:
            name = normalize_username(username)
        except ValueError:
            return None
        rows = self._query("select * from users where username = ?", (name,))
        return self._user(rows[0] if rows else None)

    def list_users(self) -> list[dict]:
        """Every account, for the People page: no hashes, but whether it has a password yet."""
        rows = self._query("select id, username, role, disabled, pw_hash is not null as active, "
                           "created, last_login from users order by created")
        return [dict(r) | {"disabled": bool(r["disabled"]), "active": bool(r["active"])} for r in rows]

    def create_user(self, username: str, password: str | None, role: str) -> User:
        """password=None makes an account that can't log in until a join invite is used."""
        name = normalize_username(username)
        if role not in ROLES:
            raise ValueError(f"role must be one of {ROLES}")
        if password is not None:
            _check_password_rules(password)
        user = User(secrets.token_hex(8), name, role, False)
        try:
            self._query("insert into users (id, username, role, pw_hash, created) values (?, ?, ?, ?, ?)",
                        (user.id, name, role, _hasher.hash(password) if password else None, self.clock()))
        except sqlite3.IntegrityError:
            raise UsernameTaken(f"the username {name!r} is taken") from None
        return user

    def check_password(self, username: str, password: str) -> User | None:
        """The user, if the name and password are right and the account is usable."""
        try:
            name = normalize_username(username)
        except ValueError:
            name = ""
        rows = self._query("select * from users where username = ?", (name,)) if name else []
        row = rows[0] if rows else None
        stored = row["pw_hash"] if row and row["pw_hash"] else _DUMMY_HASH
        try:
            _hasher.verify(stored, password[:MAX_PASSWORD])
        except (VerificationError, InvalidHashError):
            return None
        if row is None or not row["pw_hash"] or row["disabled"]:
            return None
        if _hasher.check_needs_rehash(stored):  # the library's recommended settings moved on
            self._query("update users set pw_hash = ? where id = ?", (_hasher.hash(password), row["id"]))
        self._query("update users set last_login = ? where id = ?", (self.clock(), row["id"]))
        return self._user(row)

    def set_password(self, user_id: str, password: str, keep_session: str | None = None) -> None:
        """New password; every other session of this user ends."""
        _check_password_rules(password)
        self._query("update users set pw_hash = ? where id = ?", (_hasher.hash(password), user_id))
        keep = _digest(keep_session) if keep_session else ""
        self._query("delete from sessions where user_id = ? and token_hash != ?", (user_id, keep))

    def _other_active_admins(self, user_id: str) -> int:
        return self._query("select count(*) as n from users where role = 'admin' and disabled = 0 "
                           "and pw_hash is not null and id != ?", (user_id,))[0]["n"]

    def _guard_last_admin(self, user_id: str) -> None:
        u = self.get(user_id)
        if u and u.role == "admin" and not u.disabled and self._other_active_admins(user_id) == 0:
            raise LastAdminError("that's the last admin: make someone else an admin first")

    def set_role(self, user_id: str, role: str) -> None:
        if role not in ROLES:
            raise ValueError(f"role must be one of {ROLES}")
        if role != "admin":
            self._guard_last_admin(user_id)
        self._query("update users set role = ? where id = ?", (role, user_id))

    def set_disabled(self, user_id: str, disabled: bool) -> None:
        if disabled:
            self._guard_last_admin(user_id)
        self._query("update users set disabled = ? where id = ?", (int(disabled), user_id))
        if disabled:
            self.end_sessions(user_id)

    def delete_user(self, user_id: str) -> None:
        self._guard_last_admin(user_id)
        self._query("delete from users where id = ?", (user_id,))  # sessions and invites cascade

    # ------------------------------------------------------------------ sessions

    def start_session(self, user_id: str) -> str:
        token = secrets.token_urlsafe(32)
        now = self.clock()
        self._query("insert into sessions values (?, ?, ?, ?)", (_digest(token), user_id, now, now))
        return token

    def session_user(self, token: str | None) -> User | None:
        """Who this session belongs to, or None if it's unknown, expired or the user is disabled."""
        if not token:
            return None
        h = _digest(token)
        rows = self._query("select s.created, s.last_seen, u.* from sessions s join users u on u.id = s.user_id "
                           "where s.token_hash = ?", (h,))
        if not rows:
            return None
        row, now = rows[0], self.clock()
        if row["disabled"] or now - row["last_seen"] > IDLE_SECONDS or now - row["created"] > ABSOLUTE_SECONDS:
            self._query("delete from sessions where token_hash = ?", (h,))
            return None
        if now - row["last_seen"] > 60:  # don't write on every request
            self._query("update sessions set last_seen = ? where token_hash = ?", (now, h))
        return self._user(row)

    def end_session(self, token: str | None) -> None:
        if token:
            self._query("delete from sessions where token_hash = ?", (_digest(token),))

    def end_sessions(self, user_id: str) -> None:
        self._query("delete from sessions where user_id = ?", (user_id,))

    # ------------------------------------------------------------------ invites and setup

    def create_invite(self, user_id: str, purpose: str) -> str:
        """A one-time link token: 'join' sets the first password, 'reset' a new one.
        A new invite replaces any earlier one for the same person."""
        if purpose not in ("join", "reset"):
            raise ValueError("purpose must be 'join' or 'reset'")
        token = secrets.token_urlsafe(32)
        self._query("delete from invites where user_id = ?", (user_id,))
        self._query("insert into invites values (?, ?, ?, ?)", (_digest(token), user_id, purpose, self.clock()))
        return token

    def use_invite(self, token: str, password: str) -> User | None:
        _check_password_rules(password)
        h = _digest(token or "")
        rows = self._query("select * from invites where token_hash = ?", (h,))
        if not rows or self.clock() - rows[0]["created"] > INVITE_SECONDS:
            return None
        user_id = rows[0]["user_id"]
        self._query("delete from invites where token_hash = ?", (h,))
        self.set_password(user_id, password)  # also ends any old sessions (a reset)
        u = self.get(user_id)
        return None if u is None or u.disabled else u

    def setup_token(self) -> str | None:
        """While nobody has an account: a fresh one-time link for creating the first admin.
        Each call replaces the previous link. None once any account exists."""
        if self.user_count() > 0:
            return None
        token = secrets.token_urlsafe(32)
        self._query("delete from setup")
        self._query("insert into setup values (?, ?)", (_digest(token), self.clock()))
        return token

    def use_setup_token(self, token: str, username: str, password: str) -> User | None:
        if self.user_count() > 0:
            return None
        rows = self._query("select * from setup where token_hash = ?", (_digest(token or ""),))
        if not rows or self.clock() - rows[0]["created"] > INVITE_SECONDS:
            return None
        user = self.create_user(username, password, "admin")
        self._query("delete from setup")
        return user

    # ------------------------------------------------------------------ plugins

    def approved_plugins(self) -> set[str]:
        """Plugins an admin has approved for everyone (a plugin is code that runs in the page)."""
        return {r["name"] for r in self._query("select name from approved_plugins")}

    def approve_plugin(self, name: str) -> None:
        self._query("insert or ignore into approved_plugins values (?)", (name,))

    def unapprove_plugin(self, name: str) -> None:
        self._query("delete from approved_plugins where name = ?", (name,))
