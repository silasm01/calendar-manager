"""Single-user login with a signed session cookie.

The user table exists from the start, so more users later need no rewrite.
Passwords: PBKDF2-SHA256. Cookie: base64(JSON) + HMAC-SHA256, key kept in
the database (made on first use).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time

from sqlmodel import Session, select

from .models import AppMeta, User

COOKIE = "calmanage_session"
ITERATIONS = 600_000


def hash_password(password: str) -> str:
    if len(password) < 8:
        raise ValueError("use at least 8 characters")
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        algo, iters, salt, digest = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), int(iters))
        return hmac.compare_digest(dk.hex(), digest)
    except (ValueError, TypeError):
        return False


def owner(session: Session) -> User | None:
    return session.exec(select(User).order_by(User.id)).first()


def set_password(session: Session, password: str) -> None:
    user = owner(session) or User(name="owner")
    user.password_hash = hash_password(password)
    session.add(user)


def _key(session: Session) -> bytes:
    row = session.get(AppMeta, "cookie_key")
    if row is None:
        row = AppMeta(key="cookie_key", value=secrets.token_hex(32))
        session.add(row)
        session.commit()
    return bytes.fromhex(row.value)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def make_token(session: Session, user_id: int, days: int) -> str:
    body = _b64(json.dumps({"u": user_id, "exp": int(time.time()) + days * 86400}).encode())
    sig = _b64(hmac.new(_key(session), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def read_token(session: Session, token: str | None) -> int | None:
    if not token or "." not in token:
        return None
    body, sig = token.rsplit(".", 1)
    good = _b64(hmac.new(_key(session), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, good):
        return None
    try:
        data = json.loads(_unb64(body))
    except (ValueError, json.JSONDecodeError):
        return None
    if int(data.get("exp", 0)) < time.time():
        return None
    return int(data["u"])


class LoginThrottle:
    """At most `limit` failed logins in `window` seconds."""

    def __init__(self, limit: int = 5, window: int = 300):
        self.limit, self.window = limit, window
        self._fails: list[float] = []
        self._lock = threading.Lock()

    def blocked(self) -> bool:
        now = time.time()
        with self._lock:
            self._fails = [t for t in self._fails if now - t < self.window]
            return len(self._fails) >= self.limit

    def fail(self) -> None:
        with self._lock:
            self._fails.append(time.time())

    def reset(self) -> None:
        with self._lock:
            self._fails.clear()
