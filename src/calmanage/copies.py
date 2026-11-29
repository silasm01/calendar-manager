"""Render the copy of an event that goes to a target calendar."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import icalendar

from .models import Event

PRODID = "-//calmanage//copy//EN"


@dataclass(frozen=True)
class Effective:
    privacy: str          # busy | title | full
    buffer_before: int    # minutes
    buffer_after: int


def copy_uid(event_key: str, target_key: str) -> str:
    """Stable UID for the copy of one occurrence in one target.

    It does not show the source UID, so the other calendar learns nothing
    from it. It is also safe as a file name on the CalDAV server.
    """
    digest = hashlib.sha256(f"{event_key}|{target_key}".encode()).hexdigest()[:32]
    return f"calmanage-{digest}"


def copy_times(event: Event, eff: Effective) -> tuple[datetime | date, datetime | date]:
    if event.all_day:
        # Buffers make no sense on all-day events; they stay all-day.
        return date.fromisoformat(event.start_date), date.fromisoformat(event.end_date)
    start = event.start.replace(tzinfo=timezone.utc) - timedelta(minutes=eff.buffer_before)
    end = event.end.replace(tzinfo=timezone.utc) + timedelta(minutes=eff.buffer_after)
    return start, end


def render_copy(event: Event, eff: Effective, uid: str, now: datetime | None = None) -> tuple[str, str]:
    """Return (iCalendar text, render hash). The hash ignores DTSTAMP."""
    start, end = copy_times(event, eff)
    if eff.privacy == "busy":
        summary, description, location = "Busy", "", ""
    elif eff.privacy == "title":
        summary, description, location = event.title or "Busy", "", ""
    else:
        summary, description, location = event.title or "Busy", event.description, event.location

    cal = icalendar.Calendar()
    cal.add("prodid", PRODID)
    cal.add("version", "2.0")
    ve = icalendar.Event()
    ve.add("uid", uid)
    ve.add("dtstamp", (now or datetime.now(timezone.utc)).replace(microsecond=0))
    ve.add("dtstart", start)
    ve.add("dtend", end)
    ve.add("summary", summary)
    if description:
        ve.add("description", description)
    if location:
        ve.add("location", location)
    ve.add("transp", "OPAQUE")
    ve.add("x-calmanage-privacy", eff.privacy)
    cal.add_component(ve)
    text = cal.to_ical().decode("utf-8")

    stable = "|".join([uid, str(start), str(end), summary, description, location, eff.privacy])
    return text, hashlib.sha256(stable.encode("utf-8")).hexdigest()[:32]
