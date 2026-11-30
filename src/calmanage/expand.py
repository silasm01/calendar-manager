"""Turn iCalendar data into a flat list of occurrences in a time window.

Fixes from the old app:
- Recurring events are expanded (RRULE, RDATE, EXDATE, moved instances).
- All-day events stay all-day; their UTC times use local midnight.
- Events that already started but have not ended are kept.
- Floating times (no time zone) use the configured time zone.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events


@dataclass(frozen=True)
class Occurrence:
    source_key: str
    uid: str
    recurrence_id: str
    is_recurring: bool
    start: datetime          # aware, UTC
    end: datetime            # aware, UTC
    all_day: bool
    start_date: str | None
    end_date: str | None
    title: str
    description: str
    location: str
    busy: bool
    content_hash: str = field(compare=False)

    @property
    def key(self) -> str:
        return make_key(self.source_key, self.uid, self.recurrence_id)


def make_key(source_key: str, uid: str, recurrence_id: str) -> str:
    return f"{source_key}|{uid}|{recurrence_id}"


def content_hash(*, start: datetime, end: datetime, all_day: bool, title: str,
                 description: str, location: str, busy: bool) -> str:
    payload = json.dumps(
        [start.isoformat(), end.isoformat(), all_day, title, description, location, busy],
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def _to_utc(value: date | datetime, tz: ZoneInfo) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=tz)  # floating time
        return value.astimezone(timezone.utc)
    return datetime(value.year, value.month, value.day, tzinfo=tz).astimezone(timezone.utc)


def _rid_string(value: date | datetime, tz: ZoneInfo) -> str:
    if isinstance(value, datetime):
        return _to_utc(value, tz).strftime("%Y%m%dT%H%M%SZ")
    return value.strftime("%Y%m%d")


def _text(component, name: str) -> str:
    value = component.get(name)
    return "" if value is None else str(value).strip()


def expand_calendar(
    data: bytes | str,
    *,
    source_key: str,
    window_start: datetime,
    window_end: datetime,
    tz: ZoneInfo,
) -> list[Occurrence]:
    """Return every occurrence that overlaps [window_start, window_end).

    window_start/window_end must be aware datetimes.
    """
    cal = icalendar.Calendar.from_ical(data)

    # UIDs that belong to a series. The library also sets RECURRENCE-ID on
    # single events, so this set decides if the RECURRENCE-ID is real.
    recurring_uids: set[str] = set()
    for comp in cal.walk("VEVENT"):
        if comp.get("RRULE") or comp.get("RDATE") or comp.get("RECURRENCE-ID"):
            recurring_uids.add(_text(comp, "UID"))

    out: dict[str, Occurrence] = {}
    for comp in recurring_ical_events.of(cal).between(window_start, window_end):
        if _text(comp, "STATUS").upper() == "CANCELLED":
            continue
        uid = _text(comp, "UID")
        if not uid or comp.get("DTSTART") is None:
            continue

        raw_start = comp["DTSTART"].dt
        all_day = not isinstance(raw_start, datetime)
        raw_end = comp["DTEND"].dt if comp.get("DTEND") is not None else None
        if raw_end is None:
            raw_end = raw_start + timedelta(days=1) if all_day else raw_start

        start = _to_utc(raw_start, tz)
        end = _to_utc(raw_end, tz)
        if end < start:
            end = start

        is_recurring = uid in recurring_uids
        rid = ""
        if is_recurring and comp.get("RECURRENCE-ID") is not None:
            rid = _rid_string(comp["RECURRENCE-ID"].dt, tz)

        title = _text(comp, "SUMMARY")
        description = _text(comp, "DESCRIPTION")
        location = _text(comp, "LOCATION")
        busy = _text(comp, "TRANSP").upper() != "TRANSPARENT"

        occ = Occurrence(
            source_key=source_key,
            uid=uid,
            recurrence_id=rid,
            is_recurring=is_recurring,
            start=start,
            end=end,
            all_day=all_day,
            start_date=raw_start.isoformat() if all_day else None,
            end_date=raw_end.isoformat() if all_day else None,
            title=title,
            description=description,
            location=location,
            busy=busy,
            content_hash=content_hash(start=start, end=end, all_day=all_day, title=title,
                                      description=description, location=location, busy=busy),
        )
        out[occ.key] = occ
    return sorted(out.values(), key=lambda o: (o.start, o.key))
