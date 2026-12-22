"""One local account. Only random session identifiers leave the server."""

import argparse
import getpass
import hashlib
import os
import re
import secrets
import sys
import time
from collections import Counter, deque
from contextlib import contextmanager
from threading import Lock
from urllib.parse import urlsplit

from argon2 import PasswordHasher, Type
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr, field_validator
from sqlalchemy import delete, select

from .db import Session, migrate, writer
from .models import Account, LoginSession

router = APIRouter(prefix="/api/auth")
LIFETIME = 30 * 86400
hasher = PasswordHasher(type=Type.ID, memory_cost=24576, time_cost=3, parallelism=1)
# One expensive password operation at a time on small hosts. Never hold the
# SQLite writer lock while doing password verification or hashing.
_password_slot = Lock()
_failures: deque[tuple[float, str]] = deque()


def clean_username(value):
    name = value.strip()
    if not name or len(name) > 64 or not name.isprintable():
        raise ValueError("Invalid username")
    return name


def install_account(username: str, password: str, *, reset=False):
    """Operator-only bootstrap. An environment change must never reset a saved account."""
    name = clean_username(username)
    if not 12 <= len(password) <= 256:
        raise ValueError("Use a password with 12 to 256 characters")
    encoded = hasher.hash(password)
    with writer, Session.begin() as db:
        if db.get(Account, 1) and not reset:
            raise ValueError("Account exists. Use Settings or the explicit offline reset command.")
        db.execute(delete(LoginSession))
        db.merge(Account(id=1, username=name, password_hash=encoded))


def _origin(name: str) -> str:
    origin = os.getenv(name, "")
    if not origin:
        return ""
    origin = origin.removesuffix("/")
    try:
        url = urlsplit(origin)
        host, port = url.hostname or "", url.port
    except ValueError:
        raise RuntimeError(f"{name} must be a valid HTTPS origin") from None
    if ":" in host:
        host = f"[{host}]"
    elif not re.fullmatch(r"[a-z0-9.-]+", host):
        raise RuntimeError(f"{name} must specify a single hostname")
    expected = f"https://{host}" + (f":{port}" if port else "")
    if origin != expected:
        raise RuntimeError(f"{name} must be an HTTPS origin without a path")
    return origin


def pages_origins():
    """Return one exact Pages origin and its designated HTTPS API origin."""
    frontend = _origin("GAMEDECK_PAGES_ORIGIN")
    backend = _origin("GAMEDECK_ORIGIN")
    if frontend and (not backend or frontend in (backend, _origin("GAMEDECK_ALT_ORIGIN"))):
        raise RuntimeError("GAMEDECK_PAGES_ORIGIN requires a distinct HTTPS backend")
    return frontend, backend


def initialize():
    primary = _origin("GAMEDECK_ORIGIN")
    alternate = _origin("GAMEDECK_ALT_ORIGIN")
    if alternate and not primary:
        raise RuntimeError("GAMEDECK_ALT_ORIGIN requires GAMEDECK_ORIGIN")
    _failures.clear()
    with Session() as db:
        exists = db.get(Account, 1) is not None
    if not exists:
        password = os.getenv("GAMEDECK_PASSWORD")
        if not password:
            raise RuntimeError("Initialize the GameDeck account first with python -m app.auth")
        install_account(os.getenv("GAMEDECK_USERNAME") or "admin", password)
    return frozenset(origin for origin in (primary, alternate) if origin)


def _cookie(request):
    if getattr(request.state, "pages", False):
        return "__Host-gamedeck-pages"
    return "__Host-gamedeck" if request.app.state.origins else "gamedeck_local"


def _digest(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def validate_session(request: Request):
    token = request.cookies.get(_cookie(request), "")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
        return None
    digest = _digest(token)
    with Session() as db:
        saved = db.get(LoginSession, digest)
        if saved and saved.expires_at > time.time():
            return digest
    return None


def _session_cookie(request, response, token: str):
    pages = request.state.pages
    response.set_cookie(
        _cookie(request),
        token,
        max_age=LIFETIME if token else 0,
        httponly=True,
        secure=bool(request.app.state.origins),
        samesite="none" if pages else "lax",
        path="/",
    )
    if pages:
        # Starlette's partitioned= option requires Python 3.14. The VPS runs 3.12.
        response.headers["set-cookie"] += "; Partitioned"


def _issue(db, request, response):
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    db.execute(delete(LoginSession).where(LoginSession.expires_at <= now))
    # Bound sessions even if a browser repeatedly clears its cookie.
    oldest = select(LoginSession.digest).order_by(LoginSession.expires_at.desc()).offset(11)
    db.execute(delete(LoginSession).where(LoginSession.digest.in_(oldest)))
    db.add(LoginSession(digest=_digest(token), expires_at=now + LIFETIME))
    _session_cookie(request, response, token)


@contextmanager
def _password_check(request: Request):
    # The HTTPS virtual host overwrites X-Real-IP. Never trust a client-supplied
    # forwarded address when running locally without that proxy.
    client = request.client.host if request.client else "local"
    if request.app.state.origins:
        client = request.headers.get("x-real-ip", client)
    limited = HTTPException(
        429, "Too many attempts. Try again shortly.", headers={"Retry-After": "60"}
    )
    if not _password_slot.acquire(blocking=False):
        raise limited
    try:
        now = time.monotonic()
        while _failures and _failures[0][0] <= now - 60:
            _failures.popleft()
        if len(_failures) >= 40 or Counter(ip for _, ip in _failures)[client] >= 8:
            raise limited
        try:
            yield
        except HTTPException as error:
            if error.status_code in (400, 401):
                _failures.append((now, client))
            raise
    finally:
        _password_slot.release()


class Login(BaseModel):
    username: str = Field(max_length=128)
    password: SecretStr = Field(max_length=256)


class AccountEdit(BaseModel):
    username: str
    current_password: SecretStr = Field(max_length=256)
    new_password: SecretStr | None = Field(default=None, min_length=12, max_length=256)

    @field_validator("username")
    @classmethod
    def validate_name(cls, value):
        return clean_username(value)


def _verify(password: SecretStr, username: str | None = None):
    with Session() as db:
        account = db.get(Account, 1)
    try:
        hasher.verify(account.password_hash, password.get_secret_value())
        valid = username is None or account.username == username.strip()
    except VerifyMismatchError:
        valid = False
    if not valid:
        if username is None:
            raise HTTPException(400, "Current password is incorrect.")
        raise HTTPException(401, "Incorrect username or password.")
    return account


@router.post("/login")
def login(request: Request, response: Response, body: Login):
    with _password_check(request):
        account = _verify(body.password, body.username)
        with writer, Session.begin() as db:
            _issue(db, request, response)
    return {"username": account.username}


@router.get("/session")
def current():
    with Session() as db:
        return {"username": db.get(Account, 1).username}


@router.put("/account")
def edit(request: Request, response: Response, body: AccountEdit):
    with _password_check(request):
        _verify(body.current_password)
        new_hash = hasher.hash(body.new_password.get_secret_value()) if body.new_password else None
        with writer, Session.begin() as db:
            # Logout or another account change may have completed since admission.
            saved = db.get(LoginSession, request.state.session_digest)
            if not saved or saved.expires_at <= time.time():
                raise HTTPException(401, "Sign in again.")
            account = db.get(Account, 1)
            account.username = body.username
            if new_hash:
                account.password_hash = new_hash
            db.execute(delete(LoginSession))
            _issue(db, request, response)
    return {"username": body.username}


@router.post("/logout")
def logout(request: Request, response: Response):
    with writer, Session.begin() as db:
        db.execute(delete(LoginSession).where(LoginSession.digest == request.state.session_digest))
    _session_cookie(request, response, "")
    return {"ok": True}


def main():
    parser = argparse.ArgumentParser(description="Provision GameDeck's single local account")
    parser.add_argument("--username", required=True)
    parser.add_argument(
        "--reset", action="store_true", help="Replace an existing login and revoke all sessions"
    )
    args = parser.parse_args()
    if sys.stdin.isatty():
        password = getpass.getpass("New password: ")
        if password != getpass.getpass("Repeat password: "):
            parser.error("Passwords differ")
    else:
        password = sys.stdin.readline().rstrip("\r\n")
    migrate()
    try:
        install_account(args.username, password, reset=args.reset)
    except ValueError as exc:
        parser.error(str(exc))
    print("Account saved.")


if __name__ == "__main__":
    main()
