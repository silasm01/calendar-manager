"""Decisions: share, skip, update and remove copies of events.

Every change to a target calendar goes through calmanage.targets as a
PlannedWrite, so it is a dry run unless both write locks are open.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlmodel import Session, col, select

from .config import CalendarConfig, Settings
from .copies import Effective, copy_uid, render_copy
from .models import Copy, Decision, Event, Route, Source, State, utcnow
from .targets import plan_delete, plan_put

log = logging.getLogger(__name__)

PRIVACY = ("busy", "title", "full")


class DecisionError(ValueError):
    pass


def routes_for(session: Session, source_key: str) -> list[Route]:
    return session.exec(select(Route).where(Route.source_key == source_key, Route.enabled == True)).all()  # noqa: E712


def effective(decision: Decision, route: Route) -> Effective:
    return Effective(
        privacy=decision.privacy or route.default_privacy,
        buffer_before=route.buffer_before if decision.buffer_before is None else decision.buffer_before,
        buffer_after=route.buffer_after if decision.buffer_after is None else decision.buffer_after,
    )


def series_keys(session: Session, event: Event) -> list[str]:
    """All present and future occurrences of the same series (or just the event)."""
    if not event.is_recurring:
        return [event.key]
    now = utcnow()
    rows = session.exec(select(Event.key).where(
        Event.source_key == event.source_key, Event.uid == event.uid,
        col(Event.removed_at).is_(None), Event.end > now)).all()
    return list(rows) or [event.key]


@dataclass
class Overlap:
    key: str
    title: str
    source: str
    start: datetime
    end: datetime

    def describe(self, tz) -> str:
        s = self.start.replace(tzinfo=timezone.utc).astimezone(tz)
        e = self.end.replace(tzinfo=timezone.utc).astimezone(tz)
        return f"{self.title or 'event'} ({self.source}, {s:%a %d %b %H:%M}-{e:%H:%M})"


def overlaps(session: Session, event: Event, eff: Effective) -> list[Overlap]:
    """Events that the new time of `event` would collide with.

    Counted: timed events that are shared (or changed) and go to a target
    that this event also goes to, and timed events from protected sources
    (for example work shifts). All-day events never count.
    """
    if event.all_day:
        return []
    start = event.start - timedelta(minutes=eff.buffer_before)
    end = event.end + timedelta(minutes=eff.buffer_after)
    my_targets = {r.target_key for r in routes_for(session, event.source_key)}
    protected = set(session.exec(select(Source.key).where(Source.protect == True)).all())  # noqa: E712

    q = (select(Event, Decision).join(Decision, Decision.event_key == Event.key, isouter=True)
         .where(Event.key != event.key, col(Event.removed_at).is_(None), Event.all_day == False,  # noqa: E712
                Event.busy == True, Event.start < end, Event.end > start))  # noqa: E712
    out = []
    for other, d in session.exec(q).all():
        if other.source_key == event.source_key and other.uid == event.uid:
            continue  # same series
        hit = other.source_key in protected
        if not hit and d is not None and d.state in (State.SHARED, State.CHANGED):
            other_targets = {r.target_key for r in routes_for(session, other.source_key)}
            hit = bool(my_targets & other_targets)
        if hit:
            src = session.get(Source, other.source_key)
            out.append(Overlap(other.key, other.title, src.name if src else other.source_key,
                               other.start, other.end))
    return out


def _write_copies(session: Session, settings: Settings, cfg: CalendarConfig, event: Event,
                  decision: Decision) -> int:
    planned = 0
    wanted_targets = set()
    for route in routes_for(session, event.source_key):
        try:
            target = cfg.target(route.target_key)
        except KeyError:
            continue
        wanted_targets.add(target.key)
        eff = effective(decision, route)
        uid = copy_uid(event.key, target.key)
        payload, rhash = render_copy(event, eff, uid)
        existing = session.get(Copy, (event.key, target.key))
        if existing and existing.render_hash == rhash:
            continue  # the copy is already like this
        plan_put(session, settings, target, event_key=event.key, copy_uid=uid, payload=payload,
                 summary=f"{eff.privacy}: {event.title!r} {_span(event)} buffers {eff.buffer_before}/{eff.buffer_after}")
        if existing:
            existing.render_hash, existing.updated_at = rhash, utcnow()
        else:
            existing = Copy(event_key=event.key, target_key=target.key, copy_uid=uid, render_hash=rhash)
        session.add(existing)
        planned += 1
    # Copies in targets that are no longer routed: remove them.
    for c in session.exec(select(Copy).where(Copy.event_key == event.key)).all():
        if c.target_key not in wanted_targets:
            planned += _delete_copy(session, settings, cfg, event, c)
    return planned


def _delete_copy(session: Session, settings: Settings, cfg: CalendarConfig, event: Event, c: Copy) -> int:
    try:
        target = cfg.target(c.target_key)
    except KeyError:
        session.delete(c)
        return 0
    plan_delete(session, settings, target, event_key=event.key, copy_uid=c.copy_uid,
                summary=f"delete copy of {event.title!r} {_span(event)}")
    session.delete(c)
    return 1


def _delete_all_copies(session, settings, cfg, event) -> int:
    return sum(_delete_copy(session, settings, cfg, event, c)
               for c in session.exec(select(Copy).where(Copy.event_key == event.key)).all())


def _span(event: Event) -> str:
    if event.all_day:
        return f"{event.start_date} all day"
    return f"{event.start:%Y-%m-%d %H:%M}Z-{event.end:%H:%M}Z"


def _get(session: Session, key: str) -> tuple[Event, Decision]:
    event = session.get(Event, key)
    if event is None:
        raise DecisionError("unknown event")
    decision = session.get(Decision, key) or Decision(event_key=key)
    return event, decision


def share(session: Session, settings: Settings, cfg: CalendarConfig, key: str, *, by: str,
          privacy: str | None = None, buffer_before: int | None = None, buffer_after: int | None = None,
          series: bool = False) -> list[str]:
    """Share one occurrence (or the whole series). Also used to change a shared copy."""
    if privacy is not None and privacy not in PRIVACY:
        raise DecisionError("privacy must be busy, title or full")
    for b in (buffer_before, buffer_after):
        if b is not None and not 0 <= b <= 720:
            raise DecisionError("buffers must be 0-720 minutes")
    event, _ = _get(session, key)
    if event.removed_at is not None:
        raise DecisionError("the event was deleted at the source")
    keys = series_keys(session, event) if series else [key]
    now = utcnow()
    for k in keys:
        ev, d = _get(session, k)
        if privacy is not None:
            d.privacy = privacy
        if buffer_before is not None:
            d.buffer_before = buffer_before
        if buffer_after is not None:
            d.buffer_after = buffer_after
        d.state, d.shared_hash, d.conflict = State.SHARED, ev.content_hash, None
        d.decided_at, d.decided_by, d.updated_at = now, by, now
        session.add(d)
        _write_copies(session, settings, cfg, ev, d)
    return keys


def skip(session: Session, settings: Settings, cfg: CalendarConfig, key: str, *, by: str,
         series: bool = False) -> list[str]:
    event, _ = _get(session, key)
    keys = series_keys(session, event) if series else [key]
    now = utcnow()
    for k in keys:
        ev, d = _get(session, k)
        _delete_all_copies(session, settings, cfg, ev)
        d.state, d.shared_hash, d.conflict = State.SKIPPED, None, None
        d.decided_at, d.decided_by, d.updated_at = now, by, now
        session.add(d)
    return keys


@dataclass
class AfterSyncReport:
    auto_updated: int = 0
    conflicts: int = 0
    copies_removed: int = 0


def after_sync(session: Session, settings: Settings, cfg: CalendarConfig) -> AfterSyncReport:
    """Handle changed and removed events after a sync.

    - CHANGED: update the copy, unless the new time overlaps something.
      Then it stays CHANGED with a conflict note, and you decide.
    - REMOVED: delete its copies.
    """
    rep = AfterSyncReport()
    now = utcnow()
    changed = session.exec(select(Event, Decision).join(Decision, Decision.event_key == Event.key)
                           .where(Decision.state == State.CHANGED, col(Event.removed_at).is_(None))).all()
    for ev, d in changed:
        if ev.end <= now:
            continue
        hits: list[Overlap] = []
        for route in routes_for(session, ev.source_key):
            hits.extend(overlaps(session, ev, effective(d, route)))
        if hits:
            text = "New time overlaps " + "; ".join(sorted({h.describe(settings.tz) for h in hits}))
            if d.conflict != text:
                d.conflict, d.updated_at = text, now
                session.add(d)
                rep.conflicts += 1
            continue
        d.state, d.shared_hash, d.conflict = State.SHARED, ev.content_hash, None
        d.decided_at, d.decided_by, d.updated_at = now, "auto-update", now
        session.add(d)
        _write_copies(session, settings, cfg, ev, d)
        rep.auto_updated += 1

    removed = session.exec(select(Event).join(Copy, Copy.event_key == Event.key)
                           .where(col(Event.removed_at).is_not(None))).all()
    for ev in {e.key: e for e in removed}.values():
        rep.copies_removed += _delete_all_copies(session, settings, cfg, ev)
        d = session.get(Decision, ev.key)
        if d is not None:
            d.shared_hash, d.updated_at = None, now
            session.add(d)
    return rep


def replan_all(session: Session, settings: Settings, cfg: CalendarConfig) -> int:
    """Plan a PUT for every future shared event, for example after you switch
    to live mode. Copies that are already planned the same way are written again."""
    now = utcnow()
    rows = session.exec(select(Event, Decision).join(Decision, Decision.event_key == Event.key)
                        .where(Decision.state == State.SHARED, col(Event.removed_at).is_(None),
                               Event.end > now)).all()
    n = 0
    for ev, d in rows:
        for c in session.exec(select(Copy).where(Copy.event_key == ev.key)).all():
            c.render_hash = ""  # force a new PUT
            session.add(c)
        session.flush()
        n += _write_copies(session, settings, cfg, ev, d)
    return n


def reset(session: Session, settings: Settings, cfg: CalendarConfig, key: str, *, by: str) -> None:
    """Put an event back in the inbox: delete its copies, state NEW."""
    event, d = _get(session, key)
    _delete_all_copies(session, settings, cfg, event)
    now = utcnow()
    d.state, d.shared_hash, d.conflict = State.NEW, None, None
    d.privacy = d.buffer_before = d.buffer_after = None
    d.decided_at, d.decided_by, d.updated_at = now, by, now
    session.add(d)
