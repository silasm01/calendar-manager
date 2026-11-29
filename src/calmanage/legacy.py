"""Read-only import of decisions from the old calendar-manager.

What it reads:
- The old blocked calendars (HTTP GET through the read-only client). A UID
  in the blocked calendar of target T means: events with that UID from a
  source that routes to T were approved.
- Optionally the old SQLite file: buffers, privacy flags and ignored UIDs.

It never writes to any calendar. It only changes this app's database.
The old app decided per UID (per series), so a legacy decision applies to
every occurrence with that UID.
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import icalendar
from sqlmodel import Session, select

from .config import CalendarConfig, Settings
from .models import Decision, Event, State, utcnow

log = logging.getLogger(__name__)


@dataclass
class LegacyReport:
    blocked_uids: dict[str, int] = field(default_factory=dict)   # target -> count
    shared: int = 0
    changed: int = 0
    skipped: int = 0
    buffers: int = 0
    privacy: int = 0
    errors: list[str] = field(default_factory=list)


@dataclass
class _OldPrefs:
    buffers: dict[tuple[str, str], tuple[int, int]] = field(default_factory=dict)   # (uid, legacy source)
    privacy: dict[str, tuple[bool, bool]] = field(default_factory=dict)            # uid -> (title, desc)
    ignored: set[str] = field(default_factory=set)


def _read_old_db(path: Path) -> _OldPrefs:
    prefs = _OldPrefs()
    # mode=ro: the old database file is opened read-only.
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        cur = con.cursor()
        tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "event_buffers" in tables:
            for uid, src, before, after in cur.execute(
                    "SELECT event_uid, source, buffer_before, buffer_after FROM event_buffers"):
                prefs.buffers[(uid, src)] = (int(before or 0), int(after or 0))
        if "event_privacy" in tables:
            for uid, _src, t, d in cur.execute(
                    "SELECT event_uid, source, use_generic_title, use_generic_description FROM event_privacy"):
                prefs.privacy[uid] = (bool(t), bool(d))
        if "ignored_events" in tables:
            prefs.ignored = {r[0] for r in cur.execute("SELECT event_uid FROM ignored_events")}
    finally:
        con.close()
    return prefs


def _privacy_level(generic_title: bool, generic_desc: bool) -> str:
    if generic_title:
        return "busy"
    if generic_desc:
        return "title"
    return "full"


def _blocked_times(data: bytes) -> dict[str, tuple[datetime, datetime]]:
    """UID -> (start, end) in UTC, as the old app stored them (with buffers)."""
    out: dict[str, tuple[datetime, datetime]] = {}
    cal = icalendar.Calendar.from_ical(data)
    for comp in cal.walk("VEVENT"):
        uid = str(comp.get("UID", "")).strip()
        if not uid or comp.get("DTSTART") is None:
            continue
        start = comp["DTSTART"].dt
        end = comp["DTEND"].dt if comp.get("DTEND") is not None else start

        def utc(v):
            if isinstance(v, datetime):
                return (v if v.tzinfo else v.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
            return datetime(v.year, v.month, v.day, tzinfo=timezone.utc)

        out[uid] = (utc(start), utc(end))
    return out


def import_legacy(session: Session, cfg: CalendarConfig, settings: Settings, client: httpx.Client,
                  old_db: Path | None = None) -> LegacyReport:
    report = LegacyReport()
    prefs = _read_old_db(old_db) if old_db else _OldPrefs()
    legacy_name = {s.key: (s.legacy_name or s.key) for s in cfg.sources}

    # target key -> blocked UIDs with times
    blocked: dict[str, dict[str, tuple[datetime, datetime]]] = {}
    for t in cfg.targets:
        url = t.resolved_url()
        if not url:
            continue
        try:
            resp = client.get(url)
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}")
            blocked[t.key] = _blocked_times(resp.content)
            report.blocked_uids[t.key] = len(blocked[t.key])
        except Exception as exc:  # noqa: BLE001
            report.errors.append(f"target {t.key}: {type(exc).__name__}: {str(exc).replace(url, '<url>')[:200]}")

    now = utcnow()
    events = session.exec(select(Event).where(Event.removed_at.is_(None))).all()  # type: ignore[union-attr]
    for ev in events:
        decision = session.get(Decision, ev.key) or Decision(event_key=ev.key)
        if decision.decided_by not in (None, "legacy-import"):
            continue  # a newer decision exists; do not overwrite it

        src_legacy = legacy_name.get(ev.source_key, ev.source_key)
        before, after = prefs.buffers.get((ev.uid, src_legacy), (0, 0))
        if (ev.uid, src_legacy) in prefs.buffers:
            decision.buffer_before, decision.buffer_after = before, after
            report.buffers += 1
        if ev.uid in prefs.privacy:
            decision.privacy = _privacy_level(*prefs.privacy[ev.uid])
            report.privacy += 1

        routes = [r for r in cfg.routes if r.source == ev.source_key and r.enabled]
        hits = [blocked[r.target][ev.uid] for r in routes if r.target in blocked and ev.uid in blocked[r.target]]

        if ev.uid in prefs.ignored:
            decision.state = State.SKIPPED
            report.skipped += 1
        elif hits:
            b_start, b_end = hits[0]
            orig_start = b_start + timedelta(minutes=before)
            orig_end = b_end - timedelta(minutes=after)
            ev_start = ev.start.replace(tzinfo=timezone.utc)
            ev_end = ev.end.replace(tzinfo=timezone.utc)
            if ev.all_day:
                # The old app stored all-day events as 00:00 UTC; compare the dates.
                same = orig_start.date().isoformat() == ev.start_date
            else:
                same = (abs((orig_start - ev_start).total_seconds()) +
                        abs((orig_end - ev_end).total_seconds())) <= 60
            # Recurring series: the old app stored one copy for the whole
            # series, so only the first occurrence can match its times.
            if same or ev.is_recurring:
                decision.state = State.SHARED
                decision.shared_hash = ev.content_hash
                report.shared += 1
            else:
                decision.state = State.CHANGED
                decision.shared_hash = "legacy-time-mismatch"
                report.changed += 1
        else:
            if decision.decided_by is None:
                session.add(decision)
            continue

        decision.decided_by = "legacy-import"
        decision.decided_at = now
        decision.updated_at = now
        decision.note = "imported from old calendar-manager"
        session.add(decision)

    return report
