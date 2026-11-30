"""Database backups.

A backup is a consistent copy of the SQLite database (SQLite's own online
backup, so it is safe while the app runs), compressed with gzip. One backup
runs each night; old ones are deleted after CALMANAGE_BACKUP_KEEP_DAYS (the
newest 3 always stay).

The secret key (secret.key) is NOT in the backup. Keep a copy of it, or set
CALMANAGE_SECRET_KEY in .env, or you must enter the stored secrets again
after a restore.

Restore: stop the app, unpack the file over the database, start the app:
  gunzip -c calmanage-20261201-0330.db.gz > /data/calmanage.db
"""

from __future__ import annotations

import gzip
import logging
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlmodel import Session

from .config import Settings
from .models import AppMeta

log = logging.getLogger(__name__)

PREFIX = "calmanage-"
SUFFIX = ".db.gz"
KEEP_AT_LEAST = 3


class BackupError(RuntimeError):
    pass


@dataclass
class BackupFile:
    name: str
    size: int
    created: datetime


def db_path(settings: Settings) -> Path:
    url = settings.database_url
    if not url.startswith("sqlite:///") or url.endswith(":memory:"):
        raise BackupError("backups work only with a SQLite database file")
    return Path(url[len("sqlite:///"):])


def backup_dir(settings: Settings) -> Path:
    return settings.backup_dir or db_path(settings).parent / "backups"


def list_backups(settings: Settings) -> list[BackupFile]:
    d = backup_dir(settings)
    if not d.exists():
        return []
    out = []
    for p in d.glob(f"{PREFIX}*{SUFFIX}"):
        st = p.stat()
        out.append(BackupFile(p.name, st.st_size, datetime.fromtimestamp(st.st_mtime, timezone.utc)))
    return sorted(out, key=lambda b: b.name, reverse=True)


def make_backup(settings: Settings, now: datetime | None = None) -> BackupFile:
    now = (now or datetime.now(timezone.utc)).astimezone(settings.tz)
    src_path = db_path(settings)
    if not src_path.exists():
        raise BackupError(f"database not found: {src_path}")
    d = backup_dir(settings)
    d.mkdir(parents=True, exist_ok=True)
    name = f"{PREFIX}{now:%Y%m%d-%H%M%S}{SUFFIX}"
    with tempfile.TemporaryDirectory(dir=d) as tmp:
        raw = Path(tmp) / "copy.db"
        src = sqlite3.connect(src_path)
        dst = sqlite3.connect(raw)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        packed = Path(tmp) / name
        with raw.open("rb") as fin, gzip.open(packed, "wb", compresslevel=6) as fout:
            shutil.copyfileobj(fin, fout)
        packed.chmod(0o600)
        packed.replace(d / name)
    prune(settings, now)
    st = (d / name).stat()
    return BackupFile(name, st.st_size, datetime.fromtimestamp(st.st_mtime, timezone.utc))


def prune(settings: Settings, now: datetime | None = None) -> int:
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    files = list_backups(settings)
    limit = now - timedelta(days=settings.backup_keep_days)
    removed = 0
    for b in files[KEEP_AT_LEAST:]:
        if b.created < limit:
            (backup_dir(settings) / b.name).unlink(missing_ok=True)
            removed += 1
    return removed


def path_of(settings: Settings, name: str) -> Path:
    """A backup file by name; refuses anything that is not one of ours."""
    if "/" in name or "\\" in name or not (name.startswith(PREFIX) and name.endswith(SUFFIX)):
        raise BackupError("unknown backup")
    p = backup_dir(settings) / name
    if not p.is_file():
        raise BackupError("unknown backup")
    return p


def run_nightly(engine, settings: Settings) -> None:
    """The scheduled job. A failure is stored, so it shows as a problem."""
    from .db import session_scope
    try:
        b = make_backup(settings)
        error = ""
        log.info("backup made: %s (%d bytes)", b.name, b.size)
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"[:300]
        log.warning("backup failed: %s", error)
    with session_scope(engine) as s:
        _set(s, "backup_error", error)
        _set(s, "backup_tried", datetime.now(timezone.utc).isoformat())


def _set(session: Session, key: str, value: str) -> None:
    row = session.get(AppMeta, key) or AppMeta(key=key, value="")
    row.value = value
    session.add(row)


def last_error(session: Session) -> str:
    row = session.get(AppMeta, "backup_error")
    return row.value if row else ""
