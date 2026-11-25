"""The login seam, and the /api endpoints for signing in.

Everything else in Axol asks one question: `auth.current_user(request)`, "who is
this?". Today the answer comes from Axol's own accounts (accounts.py) through a
session cookie. A later login method (OIDC: Pocket ID, Authentik...) can answer
the same question without anything else changing.

The endpoints (all JSON):
    GET  /api/me        who am I? (401 + whether setup is needed, if nobody)
    GET  /api/setup     is a first admin still needed?
    POST /api/setup     {token, username, password}: create the first admin
    POST /api/login     {username, password}
    POST /api/logout
    POST /api/invite    {token, password}: accept a join or reset link
    POST /api/password  {old, new}: change your own password

Every POST checks the Origin header (as /ws does), and the cookie is HttpOnly
and SameSite=Strict, so another website can't sign in or out on your behalf.
"""

import logging
import re
from typing import Callable

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection

from .accounts import ABSOLUTE_SECONDS, Accounts, PasswordTooShort, User, UsernameTaken, normalize_username
from .origins import origin_allowed
from .ratelimit import LoginLimiter

COOKIE = "axol_session"
# Per client address: many people can share one address (the container network's
# gateway), so this only slows down someone trying many usernames.
ADDRESS_FREE_FAILURES = 50


class RedactLinkTokens(logging.Filter):
    """Keep one-time link tokens (?setup=, ?invite=) out of the request log."""

    _TOKEN = re.compile(r"\b(setup|invite)=[^&\s]+")

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(self._TOKEN.sub(r"\1=…", a) if isinstance(a, str) else a for a in record.args)
        return True


class Auth:
    def __init__(self, accounts: Accounts, limiter: LoginLimiter, allowed_origins: tuple[str, ...],
                 address_limiter: LoginLimiter | None = None):
        self.accounts = accounts
        self.limiter = limiter  # per username
        self.address_limiter = address_limiter or LoginLimiter(free=ADDRESS_FREE_FAILURES)
        self.allowed_origins = allowed_origins

    def token(self, conn: HTTPConnection) -> str | None:
        return conn.cookies.get(COOKIE)

    def current_user(self, conn: HTTPConnection) -> User | None:
        """The seam: who is behind this request or socket, or None."""
        return self.accounts.session_user(self.token(conn))


def _public(user: User) -> dict:
    return {"username": user.username, "role": user.role}


def _error(status: int, message: str, **extra) -> JSONResponse:
    return JSONResponse({"error": message, **extra}, status_code=status)


def _set_session(response: Response, request: Request, token: str) -> None:
    response.set_cookie(COOKIE, token, max_age=ABSOLUTE_SECONDS, path="/", httponly=True,
                        samesite="strict", secure=request.url.scheme == "https")


def router(auth: Auth, on_new_user: Callable[[User, bool], None]) -> APIRouter:
    """on_new_user(user, first_admin) runs after an account becomes usable (folders,
    moving the old single-user data to the first admin)."""
    api = APIRouter(prefix="/api")

    def same_site(request: Request) -> None:
        if not origin_allowed(request.headers.get("origin"), auth.allowed_origins):
            raise HTTPException(403, "requests from other sites are refused")

    async def body(request: Request) -> dict:
        try:
            data = await request.json()
        except Exception:
            data = None
        if not isinstance(data, dict):
            raise HTTPException(400, "expected a JSON object")
        return data

    def welcome(request: Request, user: User, status: int = 200) -> JSONResponse:
        response = JSONResponse({"user": _public(user)}, status_code=status)
        _set_session(response, request, auth.accounts.start_session(user.id))
        return response

    @api.get("/me")
    async def me(request: Request):
        user = auth.current_user(request)
        if user is None:
            return _error(401, "not logged in", setup=auth.accounts.user_count() == 0)
        return {"user": _public(user)}

    @api.get("/setup")
    async def setup_needed():
        return {"needed": auth.accounts.user_count() == 0}

    @api.post("/setup")
    async def setup(request: Request):
        same_site(request)
        data = await body(request)
        try:
            user = auth.accounts.use_setup_token(str(data.get("token", "")), str(data.get("username", "")),
                                                 str(data.get("password", "")))
        except (PasswordTooShort, UsernameTaken, ValueError) as e:
            return _error(400, str(e))
        if user is None:
            return _error(400, "this setup link isn't valid any more: restart Axol for a new one")
        on_new_user(user, True)
        return welcome(request, user)

    @api.post("/login")
    async def login(request: Request):
        same_site(request)
        data = await body(request)
        username, password = str(data.get("username", "")), str(data.get("password", ""))
        try:
            name_key = "user:" + normalize_username(username)
        except ValueError:
            name_key = "user:" + username.strip().lower()[:64]
        addr_key = "addr:" + (request.client.host if request.client else "?")
        wait = max(auth.limiter.check(name_key), auth.address_limiter.check(addr_key))
        if wait > 0:
            return _error(429, f"too many attempts: try again in {int(wait) + 1} seconds", retry_after=int(wait) + 1)
        user = auth.accounts.check_password(username, password)
        if user is None:
            auth.limiter.failure(name_key)
            auth.address_limiter.failure(addr_key)
            return _error(401, "wrong username or password")
        auth.limiter.success(name_key)
        return welcome(request, user)

    @api.post("/logout")
    async def logout(request: Request):
        same_site(request)
        auth.accounts.end_session(auth.token(request))
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE, path="/")
        return response

    @api.post("/invite")
    async def accept_invite(request: Request):
        same_site(request)
        data = await body(request)
        try:
            user = auth.accounts.use_invite(str(data.get("token", "")), str(data.get("password", "")))
        except (PasswordTooShort, ValueError) as e:
            return _error(400, str(e))
        if user is None:
            return _error(400, "this link isn't valid any more: ask an admin for a new one")
        on_new_user(user, False)
        return welcome(request, user)

    @api.post("/password")
    async def change_password(request: Request):
        same_site(request)
        user = auth.current_user(request)
        if user is None:
            return _error(401, "not logged in")
        data = await body(request)
        if auth.accounts.check_password(user.username, str(data.get("old", ""))) is None:
            return _error(400, "the current password is wrong")
        try:
            auth.accounts.set_password(user.id, str(data.get("new", "")), keep_session=auth.token(request))
        except (PasswordTooShort, ValueError) as e:
            return _error(400, str(e))
        return {"ok": True}

    return api
