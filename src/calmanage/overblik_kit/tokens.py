"""Tokens with scopes, for the addresses under /overblik/.

Overblik holds one token per app. Home Assistant gets its own token. A token
has one or more scopes:

    read    read the summary, the tool list and call tools that only read
    write   call tools that change something (the per-app toggle in Overblik)
    hass    read /overblik/hass and press its buttons, nothing else

Only a hash of each token is stored, so the store holds no usable secret.
The app decides where the store lives (a JSON file, a database row).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Literal, Protocol

from fastapi import Depends, HTTPException, Request

Scope = Literal["read", "write", "hass"]
SCOPES: tuple[Scope, ...] = ("read", "write", "hass")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class TokenStore(Protocol):
    def load(self) -> dict[str, dict]: ...
    def save(self, data: dict[str, dict]) -> None: ...


@dataclass
class MemoryStore:
    data: dict[str, dict] = field(default_factory=dict)

    def load(self) -> dict[str, dict]:
        return dict(self.data)

    def save(self, data: dict[str, dict]) -> None:
        self.data = dict(data)


@dataclass
class FileStore:
    """Hashes in a JSON file (mode 600)."""

    path: Path

    def load(self) -> dict[str, dict]:
        try:
            return json.loads(self.path.read_text())
        except FileNotFoundError:
            return {}

    def save(self, data: dict[str, dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh, sort_keys=True)
        tmp.replace(self.path)


class ScopedTokens:
    """Make, check and remove tokens. Each token has a name, e.g. "overblik" or "hass"."""

    def __init__(self, store: TokenStore):
        self.store = store

    def issue(self, name: str, scopes: Iterable[Scope]) -> str:
        """Make a new token for name (an old one with that name stops working). Shown once."""
        scopes = sorted(set(scopes))
        bad = [s for s in scopes if s not in SCOPES]
        if bad or not scopes:
            raise ValueError(f"unknown or no scopes: {bad or scopes}")
        token = secrets.token_urlsafe(32)
        data = self.store.load()
        data[name] = {"hash": _hash(token), "scopes": scopes}
        self.store.save(data)
        return token

    def set_scopes(self, name: str, scopes: Iterable[Scope]) -> None:
        data = self.store.load()
        if name not in data:
            raise KeyError(name)
        data[name]["scopes"] = sorted(set(scopes))
        self.store.save(data)

    def revoke(self, name: str) -> None:
        data = self.store.load()
        data.pop(name, None)
        self.store.save(data)

    def check(self, token: str | None) -> tuple[str, set[str]] | None:
        """(name, scopes) for a valid token, else None."""
        if not token:
            return None
        h = _hash(token)
        for name, row in self.store.load().items():
            if hmac.compare_digest(row.get("hash", ""), h):
                return name, set(row.get("scopes", []))
        return None

    def require(self, scope: Scope):
        """A FastAPI dependency: 401 without a valid token, 403 without the scope."""
        def dep(request: Request) -> str:
            auth = request.headers.get("authorization", "")
            token = auth[7:].strip() if auth.lower().startswith("bearer ") else None
            got = self.check(token)
            if got is None:
                raise HTTPException(status_code=401, detail="missing or unknown token",
                                    headers={"WWW-Authenticate": "Bearer"})
            name, scopes = got
            if scope not in scopes:
                raise HTTPException(status_code=403, detail=f"token {name!r} has no {scope} scope")
            request.state.overblik_scopes = scopes
            return name
        return Depends(dep)
