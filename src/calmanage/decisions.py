"""Decisions: share, skip, update and remove copies of events.

A route has a mode:
- "ask":    the event goes to the target only when its decision is SHARED.
- "always": every event goes to the target, with no decision.
sync_copies() makes the copies of one event match its routes and decision.

Every change to a target calendar goes through calmanage.targets as a
PlannedWrite, so it is a dry run unless both write locks are open.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlmodel import Session, col, select

from .config import CalendarConfig, Settings
from .copies import Effective, copy_uid
from .models import Copy, Decision, Event, Route, Source, State, utcnow
from .targets import plan_delete, plan_put, render_for

log = logging.getLogger(__name__)

PRIVACY = ("busy", "title", "full")


class DecisionError(ValueError):
    pass


def routes_for(session: Session, source_key: str, mode: str | None = None) -> list[Route]:
    q = select(Route).where(Route.source_key == source_key, Route.enabled == True)  # noqa: E712
    if mode:
        q = q.where(Route.mode == mode)
    return session.exec(q).all()


def ask_sources(session: Session) -> set[str]:
    """Sources whose events need a decision (they have an enabled "ask" route)."""
    return set(session.exec(select(Route.source_key).where(Route.enabled == True,  # noqa: E712
                                                           Route.mode == "ask")).all())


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


def sync_copies(session: Session, settings: Settings, cfg: CalendarConfig, event: Event,
                decision: Decision) -> int:
    """Make this event's copies match its routes and decision. Returns planned writes."""
    planned = 0
    keep: set[str] = set()
    removed = event.removed_at is not None
    for route in routes_for(session, event.source_key):
        if route.mode == "ask" and decision.state == State.CHANGED:
            keep.add(route.target_key)  # waits for your decision: leave the old copy
            continue
        wanted = route.mode == "always" or decision.state == State.SHARED
        if removed or not wanted:
            continue
        try:
            target = cfg.target(route.target_key)
        except KeyError:
            continue
        keep.add(target.key)
        eff = effective(decision, route)
        uid = copy_uid(event.key, target.key)
        payload, rhash = render_for(target, event, eff, uid)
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
    # Copies that are no longer wanted (skipped, route off, event deleted): remove them.
    for c in session.exec(select(Copy).where(Copy.event_key == event.key)).all():
        if c.target_key not in keep:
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
        sync_copies(session, settings, cfg, ev, d)
    return keys


def skip(session: Session, settings: Settings, cfg: CalendarConfig, key: str, *, by: str,
         series: bool = False) -> list[str]:
    event, _ = _get(session, key)
    keys = series_keys(session, event) if series else [key]
    now = utcnow()
    for k in keys:
        ev, d = _get(session, k)
        d.state, d.shared_hash, d.conflict = State.SKIPPED, None, None
        d.decided_at, d.decided_by, d.updated_at = now, by, now
        session.add(d)
        sync_copies(session, settings, cfg, ev, d)  # "always" routes keep their copy
    return keys


@dataclass
class AfterSyncReport:
    auto_updated: int = 0
    conflicts: int = 0
    copies_removed: int = 0
    always: int = 0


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
        for route in routes_for(session, ev.source_key, mode="ask"):
            hits.extend(overlaps(session, ev, effective(d, route)))
        if hits:
            text = "New time overlaps " + "; ".join(sorted({h.describe(settings.tz) for h in hits}))
            if d.conflict != text:
                d.conflict, d.updated_at = text, now
                session.add(d)
                rep.conflicts += 1
            sync_copies(session, settings, cfg, ev, d)  # "always" routes still update
            continue
        d.state, d.shared_hash, d.conflict = State.SHARED, ev.content_hash, None
        d.decided_at, d.decided_by, d.updated_at = now, "auto-update", now
        session.add(d)
        sync_copies(session, settings, cfg, ev, d)
        rep.auto_updated += 1

    # "always" routes: new and changed events get their copies.
    rep.always = sync_always(session, settings, cfg)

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
    """Plan a write of every copy that should exist, for example after you
    switch to live mode. Copies that were planned before are written again."""
    for c in session.exec(select(Copy)).all():
        c.render_hash = ""  # force a new PUT
        session.add(c)
    session.flush()
    sources = set(session.exec(select(Route.source_key).where(Route.enabled == True)).all())  # noqa: E712
    return resync(session, settings, cfg, sources)


def reset(session: Session, settings: Settings, cfg: CalendarConfig, key: str, *, by: str) -> None:
    """Put an event back in the inbox: delete its copies, state NEW."""
    event, d = _get(session, key)
    now = utcnow()
    d.state, d.shared_hash, d.conflict = State.NEW, None, None
    d.privacy = d.buffer_before = d.buffer_after = None
    d.decided_at, d.decided_by, d.updated_at = now, by, now
    session.add(d)
    sync_copies(session, settings, cfg, event, d)


def sync_always(session: Session, settings: Settings, cfg: CalendarConfig,
                source_key: str | None = None) -> int:
    """Keep the copies on "always" routes current for all future events."""
    q = select(Route.source_key).where(Route.enabled == True, Route.mode == "always")  # noqa: E712
    sources = set(session.exec(q).all())
    if source_key:
        sources &= {source_key}
    return resync(session, settings, cfg, sources)


def resync(session: Session, settings: Settings, cfg: CalendarConfig, sources: set[str]) -> int:
    """Run sync_copies for every future event of these sources (after a route change)."""
    if not sources:
        return 0
    now = utcnow()
    rows = session.exec(select(Event).where(col(Event.source_key).in_(sources),
                                            col(Event.removed_at).is_(None), Event.end > now)).all()
    planned = 0
    for ev in rows:
        d = session.get(Decision, ev.key)
        if d is None:
            d = Decision(event_key=ev.key)
            session.add(d)
        planned += sync_copies(session, settings, cfg, ev, d)
    return planned


def snooze(session: Session, key: str, until: datetime, *, series: bool = False) -> list[str]:
    """Decide later: hide the event (or its series) from the inbox and pushes until `until`."""
    ev, d = _get(session, key)
    if d.state not in (State.NEW, State.CHANGED):
        raise DecisionError(f"already decided ({d.state.value})")
    until_n = until.astimezone(timezone.utc).replace(tzinfo=None)
    keys = series_keys(session, ev) if series else [key]
    done = []
    for k in keys:
        dd = session.get(Decision, k)
        if dd is None or dd.state not in (State.NEW, State.CHANGED):
            continue
        dd.snoozed_until = until_n
        dd.updated_at = utcnow()
        session.add(dd)
        done.append(k)
    return done
