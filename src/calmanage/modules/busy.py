"""Who is busy: all calendars side by side, and the times when everyone is free.

Busy time is every event that is not marked "free", from the calendars you
choose. An all-day event counts as busy only when it is marked busy (most
all-day events, like birthdays, are "free"). Free time is looked for between
a start and an end time each day, and only gaps of at least a minimum
length are shown.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from sqlmodel import Session, col, select

from ..fields import FieldSpec
from ..models import Event, Source
from . import Module, get_settings, register


def _merge(spans: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    out: list[list[datetime]] = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _hm(v: str) -> tuple[int, int]:
    h, m = v.split(":")
    return int(h), int(m)


def week(session: Session, tz, start: date, sources: list[str], day_start: str, day_end: str,
         min_free: int, days: int = 7) -> dict:
    names = {s.key: s for s in session.exec(select(Source).order_by(Source.name)).all()}
    keys = [k for k in sources if k in names] or [k for k, s in names.items() if s.enabled]
    a = datetime.combine(start, time(0), tz)
    b = datetime.combine(start + timedelta(days=days), time(0), tz)
    a_n = a.astimezone(timezone.utc).replace(tzinfo=None)
    b_n = b.astimezone(timezone.utc).replace(tzinfo=None)
    rows = session.exec(select(Event).where(col(Event.source_key).in_(keys), col(Event.removed_at).is_(None),
                                            Event.start < b_n, Event.end > a_n)
                        .order_by(col(Event.start))).all() if keys else []
    sh, sm = _hm(day_start)
    eh, em = _hm(day_end)
    out_days = []
    for i in range(days):
        d = start + timedelta(days=i)
        d0 = datetime.combine(d, time(0), tz)
        d1 = datetime.combine(d + timedelta(days=1), time(0), tz)
        lanes = []
        busy_all: list[tuple[datetime, datetime]] = []
        for k in keys:
            blocks, labels = [], []
            for ev in rows:
                if ev.source_key != k:
                    continue
                if ev.all_day:
                    if ev.start_date and ev.end_date and ev.start_date <= d.isoformat() < ev.end_date:
                        labels.append({"title": ev.title, "busy": ev.busy})
                        if ev.busy:
                            blocks.append((d0, d1, ev.title, True))
                    continue
                st = ev.start.replace(tzinfo=timezone.utc).astimezone(tz)
                en = ev.end.replace(tzinfo=timezone.utc).astimezone(tz)
                if en <= d0 or st >= d1:
                    continue
                if ev.busy:
                    blocks.append((max(st, d0), min(en, d1), ev.title, False))
            busy_all += [(x[0], x[1]) for x in blocks]
            lanes.append({"source": k, "name": names[k].name, "color": names[k].color, "all_day": labels,
                          "blocks": [{"start": x[0].isoformat(), "end": x[1].isoformat(), "title": x[2],
                                      "all_day": x[3]} for x in blocks]})
        w0 = d0 + timedelta(hours=sh, minutes=sm)
        w1 = d0 + timedelta(hours=eh, minutes=em) if (eh, em) != (24, 0) else d1
        free, cur = [], w0
        for x0, x1 in _merge([(max(x0, w0), min(x1, w1)) for x0, x1 in busy_all if x1 > w0 and x0 < w1]):
            if (x0.astimezone(timezone.utc) - cur.astimezone(timezone.utc)).total_seconds() / 60 >= min_free:
                free.append((cur, x0))
            cur = max(cur, x1)
        if (w1.astimezone(timezone.utc) - cur.astimezone(timezone.utc)).total_seconds() / 60 >= min_free:
            free.append((cur, w1))
        out_days.append({"date": d.isoformat(), "lanes": lanes,
                         "free": [{"start": f0.isoformat(), "end": f1.isoformat(),
                                   "minutes": round((f1.astimezone(timezone.utc) - f0.astimezone(timezone.utc))
                                                    .total_seconds() / 60)} for f0, f1 in free]})
    return {"start": start.isoformat(), "sources": keys, "day_start": day_start, "day_end": day_end,
            "min_free": min_free, "days": out_days,
            "all_sources": [{"key": s.key, "name": s.name, "color": s.color} for s in names.values() if s.enabled]}


@register
class BusyModule(Module):
    key = "busy"
    name = "Who is busy"
    description = "All calendars side by side for a week, and the times when everyone is free."
    nav = [{"path": "/busy", "label": "Busy", "icon": "people"}]
    fields = [
        FieldSpec("day_start", "Look for free time from (HH:MM)", default="08:00", placeholder="08:00"),
        FieldSpec("day_end", "Until (HH:MM)", default="22:00", placeholder="22:00", help="Use 24:00 for midnight."),
        FieldSpec("min_free", "Shortest free time to show (minutes)", "number", default=60),
    ]

    def router(self, ctx):
        r = APIRouter(prefix="/api/m/busy", dependencies=[*ctx.protected, ctx.module_required(self.key)])
        tz = ctx.settings.tz

        @r.get("/week")
        def get_week(start: Optional[str] = Query(None, description="first day, YYYY-MM-DD; default: this Monday"),
                     sources: Optional[str] = Query(None, description="comma-separated source keys"),
                     day_start: Optional[str] = None, day_end: Optional[str] = None,
                     min_free: Optional[int] = Query(None, ge=15, le=24 * 60)):
            with ctx.session() as s:
                st = get_settings(s, self.key)
                try:
                    first = date.fromisoformat(start) if start else None
                except ValueError:
                    raise HTTPException(status_code=400, detail="use YYYY-MM-DD") from None
                if first is None:
                    today = datetime.now(tz).date()
                    first = today - timedelta(days=today.weekday())
                ds, de = day_start or st.get("day_start") or "08:00", day_end or st.get("day_end") or "22:00"
                for v in (ds, de):
                    try:
                        h, m = _hm(v)
                        assert 0 <= h <= 24 and 0 <= m < 60 and (h < 24 or m == 0)
                    except (ValueError, AssertionError):
                        raise HTTPException(status_code=400, detail="use HH:MM") from None
                if _hm(de) <= _hm(ds):
                    raise HTTPException(status_code=400, detail="the end must be after the start")
                keys = [k for k in (sources or "").split(",") if k]
                return week(s, tz, first, keys, ds, de, int(min_free or st.get("min_free") or 60))

        return r
