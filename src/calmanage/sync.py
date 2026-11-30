"""Sync engine: fetch each source and keep events and decision states current.

Rules:
- A new occurrence gets a Decision in state NEW.
- If a SHARED occurrence changes, it becomes CHANGED. (Phase 2 updates the
  copy automatically unless the new time overlaps something.)
- If an occurrence is gone from a feed that was fetched without error, it
  becomes REMOVED. A failed fetch never removes anything.
- If a REMOVED occurrence comes back, its earlier state comes back.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Callable

import httpx
from sqlmodel import Session, select

from .config import CalendarConfig, Settings
from .db import session_scope
from .expand import Occurrence
from .http import read_only_client
from .models import Decision, Event, State, SyncRun, utcnow
from .sources import SourcePlugin, plugin_for

log = logging.getLogger(__name__)

_sync_lock = threading.Lock()

ClientFactory = Callable[[], httpx.Client]


def _naive(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def _apply_occurrence(row: Event, occ: Occurrence) -> None:
    row.start, row.end = _naive(occ.start), _naive(occ.end)
    row.all_day, row.start_date, row.end_date = occ.all_day, occ.start_date, occ.end_date
    row.title, row.description, row.location = occ.title, occ.description, occ.location
    row.busy, row.is_recurring = occ.busy, occ.is_recurring
    row.content_hash = occ.content_hash


def _safe_error(exc: Exception, secrets: list[str]) -> str:
    text = f"{type(exc).__name__}: {exc}"
    for s in secrets:
        if s:
            text = text.replace(s, "<secret-url>")
    return text[:500]


def sync_source(session: Session, plugin: SourcePlugin, client: httpx.Client, settings: Settings,
                now: datetime | None = None) -> SyncRun:
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    now_n = _naive(now)
    window_end = now + timedelta(days=settings.sync_window_days)
    run = SyncRun(source_key=plugin.key, started_at=now_n)

    try:
        occurrences = plugin.fetch(client, window_start=now - timedelta(days=settings.sync_lookback_days),
                                   window_end=window_end, tz=settings.tz)
    except Exception as exc:  # noqa: BLE001 - every failure is recorded, nothing is removed
        try:
            secrets = plugin.secrets()
        except Exception:  # noqa: BLE001
            secrets = []
        run.error = _safe_error(exc, secrets)
        run.finished_at = utcnow()
        session.add(run)
        log.warning("sync %s failed: %s", plugin.key, run.error)
        return run

    existing = {e.key: e for e in session.exec(select(Event).where(Event.source_key == plugin.key)).all()}
    decisions = {
        d.event_key: d
        for d in session.exec(
            select(Decision).where(Decision.event_key.in_(list(existing)))  # type: ignore[attr-defined]
        ).all()
    } if existing else {}

    seen: set[str] = set()
    new_decisions: list[Decision] = []
    for occ in occurrences:
        key = occ.key
        seen.add(key)
        row = existing.get(key)
        if row is None:
            row = Event(key=key, source_key=plugin.key, uid=occ.uid, recurrence_id=occ.recurrence_id,
                        content_hash=occ.content_hash, start=now_n, end=now_n,
                        first_seen=now_n, last_seen=now_n)
            _apply_occurrence(row, occ)
            session.add(row)
            new_decisions.append(Decision(event_key=key, state=State.NEW, updated_at=now_n))
            run.new += 1
            continue

        decision = decisions.get(key)
        if decision is None:
            decision = Decision(event_key=key, state=State.NEW)
            decisions[key] = decision

        content_changed = row.content_hash != occ.content_hash
        if content_changed:
            _apply_occurrence(row, occ)
        row.last_seen = now_n

        if row.removed_at is not None:  # came back
            row.removed_at = None
            decision.state = decision.state_before_removal or State.NEW
            decision.state_before_removal = None
            decision.updated_at = now_n

        if decision.state in (State.SHARED, State.CHANGED):
            target_state = State.SHARED if decision.shared_hash == row.content_hash else State.CHANGED
            if target_state != decision.state:
                if target_state == State.CHANGED:
                    run.changed += 1
                decision.state = target_state
                decision.updated_at = now_n

        session.add(row)
        session.add(decision)

    # Events first, then their decisions (foreign key order).
    session.flush()
    session.add_all(new_decisions)

    window_end_n = _naive(window_end)
    for key, row in existing.items():
        if key in seen or row.removed_at is not None:
            continue
        if row.end <= now_n or row.start >= window_end_n:
            continue  # ended in the past, or outside the window: not a removal
        row.removed_at = now_n
        decision = decisions.get(key) or Decision(event_key=key)
        decision.state_before_removal = decision.state
        decision.state = State.REMOVED
        decision.updated_at = now_n
        session.add(row)
        session.add(decision)
        run.removed += 1

    run.ok = True
    run.seen = len(occurrences)
    run.finished_at = utcnow()
    session.add(run)
    log.info("sync %s ok: seen=%d new=%d changed=%d removed=%d",
             plugin.key, run.seen, run.new, run.changed, run.removed)
    return run


def sync_all(engine, settings: Settings, cfg: CalendarConfig, *,
             client_factory: ClientFactory | None = None,
             only: str | None = None, now: datetime | None = None,
             write_client_factory=None, push_sender=None,
             after_hooks: Callable[[], None] | None = None) -> list[SyncRun] | None:
    """Sync every enabled source (or only one).

    Returns None if another sync is running (syncs run one at a time).
    """
    factory = client_factory or (lambda: read_only_client(settings.http_timeout_seconds))
    runs: list[SyncRun] = []
    if not _sync_lock.acquire(blocking=False):
        log.info("sync already running; skipped")
        return None
    try:
        from . import modules
        from .sources import source_class
        with factory() as client:
            for src in cfg.sources:
                if not src.enabled or (only and src.key != only):
                    continue
                try:
                    mod = source_class(src.kind).module
                except ValueError:
                    mod = None
                with session_scope(engine) as session:
                    if not modules.kind_enabled(session, mod):
                        continue  # its module is off
                with session_scope(engine) as session:
                    run = sync_source(session, plugin_for(src, settings), client, settings, now=now)
                    session.flush()
                    session.refresh(run)
                    session.expunge(run)
                runs.append(run)
        # Changed and removed events: update or delete their copies.
        # These are dry-run planned writes unless both write locks are open.
        from .decisions import after_sync
        from .targets import execute_pending
        with session_scope(engine) as session:
            rep = after_sync(session, settings, cfg)
            if rep.auto_updated or rep.conflicts or rep.copies_removed:
                log.info("after sync: auto-updated=%d conflicts=%d copies-removed=%d",
                         rep.auto_updated, rep.conflicts, rep.copies_removed)
        # New events: let the rules decide (the rest waits in the inbox).
        from .rules import apply_rules
        with session_scope(engine) as session:
            apply_rules(session, settings, cfg)
        # Tell you about what still needs a decision. A push failure never
        # stops the sync.
        try:
            from .push import notify
            with session_scope(engine) as session:
                notify(session, settings, now=now, sender=push_sender)
        except Exception:  # noqa: BLE001
            log.exception("push notifications failed")
        with session_scope(engine) as session:
            execute_pending(session, settings, cfg, client_factory=write_client_factory)
        if after_hooks:
            try:
                after_hooks()
            except Exception:  # noqa: BLE001
                log.exception("after-sync hooks failed")
    finally:
        _sync_lock.release()
    return runs
