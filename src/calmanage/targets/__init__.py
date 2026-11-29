"""Writes to target calendars, behind a two-lock write guard.

Every change to a target is first stored as a PlannedWrite. A planned
write is sent only when BOTH locks are open:
  1. CALMANAGE_WRITE_MODE=live
  2. allow_writes: true on that target in config.yaml
In dry-run mode the planned writes stay in the database, with the exact
iCalendar text a PUT would send, so you can inspect them. They are never
sent later, even if you switch to live mode: a write is marked "live" when
it is planned, not when it is sent.
"""

from __future__ import annotations

import logging
import os
from typing import Callable
from urllib.parse import quote

import httpx
from sqlmodel import Session, col, select

from ..config import CalendarConfig, Settings, TargetConfig, WriteMode
from ..models import PlannedWrite, utcnow

log = logging.getLogger(__name__)


def is_live(target: TargetConfig, settings: Settings) -> bool:
    return settings.write_mode == WriteMode.LIVE and target.allow_writes


def _supersede(session: Session, target_key: str, copy_uid: str) -> None:
    older = session.exec(select(PlannedWrite).where(
        PlannedWrite.target_key == target_key, PlannedWrite.copy_uid == copy_uid,
        PlannedWrite.status == "planned")).all()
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


class CalDAVWriter:
    """Writes one .ics resource per copy into a CalDAV collection."""

    def __init__(self, target: TargetConfig, client: httpx.Client):
        url = target.resolved_url()
        if not url:
            raise LookupError(f"target {target.key}: no URL")
        self.base = url if url.endswith("/") else url + "/"
        self.client = client

    def _url(self, copy_uid: str) -> str:
        return self.base + quote(copy_uid, safe="") + ".ics"

    def put(self, copy_uid: str, payload: str) -> None:
        r = self.client.put(self._url(copy_uid), content=payload.encode("utf-8"),
                            headers={"Content-Type": "text/calendar; charset=utf-8"})
        if r.status_code not in (200, 201, 204):
            raise RuntimeError(f"PUT HTTP {r.status_code}")

    def delete(self, copy_uid: str) -> None:
        r = self.client.delete(self._url(copy_uid))
        if r.status_code not in (200, 204, 404, 410):
            raise RuntimeError(f"DELETE HTTP {r.status_code}")


def write_client(target: TargetConfig, timeout: float) -> httpx.Client:
    auth = None
    if target.username_env and target.password_env:
        auth = httpx.BasicAuth(os.environ.get(target.username_env, ""), os.environ.get(target.password_env, ""))
    return httpx.Client(auth=auth, timeout=timeout)


WriteClientFactory = Callable[[TargetConfig], httpx.Client]


def execute_pending(session: Session, settings: Settings, cfg: CalendarConfig,
                    client_factory: WriteClientFactory | None = None) -> dict[str, int]:
    """Send planned live writes. Does nothing in dry-run mode."""
    result = {"sent": 0, "failed": 0}
    if settings.write_mode != WriteMode.LIVE:
        return result
    pending = session.exec(select(PlannedWrite).where(
        PlannedWrite.status == "planned", PlannedWrite.mode == "live").order_by(col(PlannedWrite.id))).all()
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
        factory = client_factory or (lambda t: write_client(t, settings.http_timeout_seconds))
        with factory(target) as client:
            writer = CalDAVWriter(target, client)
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
