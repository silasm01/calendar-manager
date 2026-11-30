"""Target calendars: plugins, and the two-lock write guard.

Every change to a target is first stored as a PlannedWrite. A planned
write is sent only when BOTH locks are open:
  1. CALMANAGE_WRITE_MODE=live
  2. "Allow writes" on that target (Settings → Calendars, or allow_writes in config.yaml)
In dry-run mode the planned writes stay in the database, with the exact
payload a write would send, so you can inspect them. They are never sent
later, even if you switch to live mode: a write is marked "live" when it is
planned, not when it is sent.

A target kind is a plugin. To add one (for example Outlook), subclass
TargetWriter in a new module, decorate it with @register("kind"), and
import the module at the end of this file.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from datetime import timedelta
from typing import Callable

import httpx
from sqlalchemy import and_, or_
from sqlmodel import Session, col, select

from ..config import CalendarConfig, Settings, TargetConfig, WriteMode
from ..copies import Effective
from ..fields import FieldSpec, PluginInfo
from ..models import Event, PlannedWrite, utcnow

log = logging.getLogger(__name__)

_REGISTRY: dict[str, type["TargetWriter"]] = {}

RETRY_HOURS = 24


def register(kind: str):
    def deco(cls):
        _REGISTRY[kind] = cls
        cls.kind = kind
        return cls
    return deco


class TargetWriter(ABC):
    """Writes copies into one target calendar."""

    kind: str = ""
    label: str = ""
    description: str = ""
    fields: list[FieldSpec] = []
    module: str | None = None

    session: Session | None = None

    @classmethod
    def info(cls) -> PluginInfo:
        return PluginInfo(kind=cls.kind, label=cls.label or cls.kind, description=cls.description,
                          fields=list(cls.fields), module=cls.module)

    @classmethod
    def prepare_options(cls, options: dict) -> dict:
        """Fill in options before they are saved (for example a new random token)."""
        return options

    def __init__(self, target: TargetConfig, settings: Settings, client: httpx.Client):
        self.target, self.settings, self.client = target, settings, client

    @staticmethod
    @abstractmethod
    def render(event: Event, eff: Effective, copy_uid: str) -> tuple[str, str]:
        """Return (payload text, render hash). Called at planning time, also in dry-run."""

    @abstractmethod
    def put(self, copy_uid: str, payload: str) -> None:
        """Create or replace the copy. Raise on failure."""

    @abstractmethod
    def delete(self, copy_uid: str) -> None:
        """Delete the copy. A copy that is already gone is not an error."""

    def check(self) -> str:
        """A read-only check of the settings and access. Return a short text."""
        return "not checked"

    @classmethod
    def client_for(cls, target: TargetConfig, settings: Settings) -> httpx.Client:
        return httpx.Client(timeout=settings.http_timeout_seconds)


def writer_class(kind: str) -> type[TargetWriter]:
    try:
        return _REGISTRY[kind]
    except KeyError:
        raise ValueError(f"no target plugin for kind {kind!r}") from None


def known_kinds() -> list[str]:
    return sorted(_REGISTRY)


def catalog() -> list[PluginInfo]:
    return [cls.info() for _, cls in sorted(_REGISTRY.items())]


def render_for(target: TargetConfig, event: Event, eff: Effective, copy_uid: str) -> tuple[str, str]:
    return writer_class(target.kind).render(event, eff, copy_uid)


def is_live(target: TargetConfig, settings: Settings) -> bool:
    return settings.write_mode == WriteMode.LIVE and target.allow_writes


def _supersede(session: Session, target_key: str, copy_uid: str) -> None:
    older = session.exec(select(PlannedWrite).where(
        PlannedWrite.target_key == target_key, PlannedWrite.copy_uid == copy_uid,
        col(PlannedWrite.status).in_(["planned", "failed"]))).all()
    for pw in older:
        pw.status = "superseded"
        session.add(pw)


def plan_put(session: Session, settings: Settings, target: TargetConfig, *, event_key: str,
             copy_uid: str, payload: str, summary: str) -> PlannedWrite:
    _supersede(session, target.key, copy_uid)
    pw = PlannedWrite(target_key=target.key, event_key=event_key, copy_uid=copy_uid, op="put",
                      summary=summary, payload=payload,
                      mode="live" if is_live(target, settings) else "dry-run")
    session.add(pw)
    log.info("[%s] PUT %s -> %s: %s", pw.mode, event_key, target.key, summary)
    return pw


def plan_delete(session: Session, settings: Settings, target: TargetConfig, *, event_key: str,
                copy_uid: str, summary: str) -> PlannedWrite:
    _supersede(session, target.key, copy_uid)
    pw = PlannedWrite(target_key=target.key, event_key=event_key, copy_uid=copy_uid, op="delete",
                      summary=summary, mode="live" if is_live(target, settings) else "dry-run")
    session.add(pw)
    log.info("[%s] DELETE %s -> %s", pw.mode, event_key, target.key)
    return pw


WriteClientFactory = Callable[[TargetConfig], httpx.Client]


def execute_pending(session: Session, settings: Settings, cfg: CalendarConfig,
                    client_factory: WriteClientFactory | None = None) -> dict[str, int]:
    """Send planned live writes. Does nothing in dry-run mode."""
    result = {"sent": 0, "failed": 0}
    if settings.write_mode != WriteMode.LIVE:
        return result
    # Failed writes are tried again at each sync for RETRY_HOURS; then they stay failed.
    retry_from = utcnow() - timedelta(hours=RETRY_HOURS)
    pending = session.exec(select(PlannedWrite).where(
        PlannedWrite.mode == "live",
        or_(PlannedWrite.status == "planned",
            and_(PlannedWrite.status == "failed", col(PlannedWrite.created_at) > retry_from)))
        .order_by(col(PlannedWrite.id))).all()
    by_target: dict[str, list[PlannedWrite]] = {}
    for pw in pending:
        by_target.setdefault(pw.target_key, []).append(pw)
    for tkey, writes in by_target.items():
        try:
            target = cfg.target(tkey)
        except KeyError:
            continue
        if not is_live(target, settings):
            continue  # the second lock was closed after planning
        cls = writer_class(target.kind)
        client = client_factory(target) if client_factory else cls.client_for(target, settings)
        with client:
            try:
                writer = cls(target, settings, client)
                writer.session = session   # for writers that store in the database (iCal feeds)
            except Exception as exc:  # noqa: BLE001 - bad settings: mark all, try again next time
                log.warning("target %s: %s", tkey, exc)
                continue
            for pw in writes:
                try:
                    if pw.op == "put":
                        writer.put(pw.copy_uid, pw.payload)
                    else:
                        writer.delete(pw.copy_uid)
                    pw.status, pw.sent_at, pw.error = "sent", utcnow(), ""
                    result["sent"] += 1
                except Exception as exc:  # noqa: BLE001
                    pw.status, pw.error = "failed", f"{type(exc).__name__}: {exc}"[:300]
                    result["failed"] += 1
                session.add(pw)
    return result


def check_target(target: TargetConfig, settings: Settings, client_factory: WriteClientFactory | None = None) -> str:
    """Read-only check (no event is written)."""
    cls = writer_class(target.kind)
    client = client_factory(target) if client_factory else cls.client_for(target, settings)
    with client:
        return cls(target, settings, client).check()


from . import caldav, google  # noqa: E402,F401  (register built-in plugins)
