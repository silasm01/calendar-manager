"""Encryption for secrets stored in the database (feed addresses, passwords).

The key is CALMANAGE_SECRET_KEY if it is set. If not, a random key is made
once and kept in a file next to the database (secret.key, mode 600).
A database backup alone (without the key) does not show the secrets.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from .config import Settings


class SecretError(RuntimeError):
    pass


def key_file(settings: Settings) -> Path:
    if settings.secret_key_file:
        return settings.secret_key_file
    url = settings.database_url
    if url.startswith("sqlite:///") and not url.endswith(":memory:"):
        return Path(url[len("sqlite:///"):]).parent / "secret.key"
    return Path("secret.key")


def _fernet(settings: Settings, create: bool) -> Fernet | None:
    if settings.secret_key:
        raw = hashlib.sha256(settings.secret_key.encode()).digest()
        return Fernet(base64.urlsafe_b64encode(raw))
    path = key_file(settings)
    if path.exists():
        return Fernet(path.read_bytes().strip())
    if not create:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    key = Fernet.generate_key()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(key)
    return Fernet(key)


def seal(settings: Settings, values: dict) -> str:
    if not values:
        return ""
    f = _fernet(settings, create=True)
    assert f is not None
    return f.encrypt(json.dumps(values, sort_keys=True).encode()).decode()


def unseal(settings: Settings, blob: str) -> dict:
    if not blob:
        return {}
    f = _fernet(settings, create=False)
    if f is None:
        raise SecretError(f"secret key missing ({key_file(settings)}); enter the secrets again")
    try:
        return json.loads(f.decrypt(blob.encode()))
    except InvalidToken:
        raise SecretError("cannot read stored secrets: the secret key changed; enter them again") from None
