"""Statistics: how you decide, how busy the calendars are, and how much you work.

All numbers come from the events and decisions that the app has stored, so
the history starts when the app started (plus CALMANAGE_SYNC_LOOKBACK_DAYS).
Only past time counts (up to now).
"""

from __future__ import annotations

import statistics as st
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from sqlmodel import Session, col, select

from ..models import Decision, Event, Source, State
from . import Module, register

METHODS = [("web", "In the app"), ("push", "From a push"), ("rule", "By a rule")]


def _method(decided_by: str | None) -> str | None:
    if not decided_by:
        return None
    if decided_by.startswith("rule"):
        return "rule"
    return decided_by if decided_by in ("web", "push") else None


def _buckets(start: date, end: date, unit: str) -> list[date]:
    out = []
    if unit == "week":
        d = start - timedelta(days=start.weekday())
        while d <= end:
            out.append(d)
            d += timedelta(days=7)
    else:
        d = start.replace(day=1)
        while d <= end:
            out.append(d)
            d = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


def _bucket_of(d: date, unit: str) -> date:
    return d - timedelta(days=d.weekday()) if unit == "week" else d.replace(day=1)


def _merge(spans):
    out = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _split_days(a: datetime, b: datetime, tz):
    """Pieces of [a, b) per local day: (local start, local end)."""
    s, e = a.astimezone(tz), b.astimezone(tz)
    while s < e:
        nxt = datetime.combine(s.date() + timedelta(days=1), time(0), tz)
        yield s, min(e, nxt)
        s = nxt


def compute(session: Session, tz, days: int, now: datetime | None = None,
            heat_sources: list[str] | None = None) -> dict:
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    start_local = (now.astimezone(tz) - timedelta(days=days - 1)).date()
    a = datetime.combine(start_local, time(0), tz).astimezone(timezone.utc)
    a_n, now_n = a.replace(tzinfo=None), now.replace(tzinfo=None)
    unit = "week" if days <= 120 else "month"
    buckets = _buckets(start_local, now.astimezone(tz).date(), unit)
    bkeys = [b.isoformat() for b in buckets]

    sources = {s.key: s for s in session.exec(select(Source).order_by(Source.name)).all()}
    protected = [k for k, s in sources.items() if s.protect]

    # ---------- decisions ----------
    rows = session.exec(select(Event, Decision).join(Decision, Decision.event_key == Event.key)
                        .where(col(Decision.decided_at).is_not(None), Decision.decided_at >= a_n,
                               Decision.decided_at <= now_n)).all()
    by_method = {m: Counter() for m, _ in METHODS}
    waits, shared, decided = [], 0, 0
    per_source: dict[str, Counter] = defaultdict(Counter)
    titles: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for ev, d in rows:
        m = _method(d.decided_by)
        if m is None or d.state not in (State.SHARED, State.SKIPPED, State.CHANGED):
            continue
        decided += 1
        is_shared = d.state != State.SKIPPED
        shared += is_shared
        by_method[m][_bucket_of(d.decided_at.replace(tzinfo=timezone.utc).astimezone(tz).date(), unit).isoformat()] += 1
        per_source[ev.source_key]["shared" if is_shared else "skipped"] += 1
        if m in ("web", "push") and ev.first_seen and d.decided_at >= ev.first_seen:
            waits.append((d.decided_at - ev.first_seen).total_seconds() / 3600)
        if ev.title.strip():
            titles[(ev.source_key, ev.title.strip())]["shared" if is_shared else "skipped"] += 1
    by_hand = sum(sum(c.values()) for m, c in by_method.items() if m != "rule")
    by_rule = sum(by_method["rule"].values())

    # ---------- busy time (past only) ----------
    evs = session.exec(select(Event).where(col(Event.removed_at).is_(None), Event.busy == True,  # noqa: E712
                                           Event.all_day == False, Event.end > a_n, Event.start < now_n)).all()
    spans: dict[str, list] = defaultdict(list)
    for ev in evs:
        s0 = max(ev.start, a_n).replace(tzinfo=timezone.utc)
        e0 = min(ev.end, now_n).replace(tzinfo=timezone.utc)
        if e0 > s0:
            spans[ev.source_key].append((s0, e0))
    busy_week: dict[str, Counter] = {}
    heat = [[0.0] * 24 for _ in range(7)]
    heat_keys = heat_sources or [k for k in sources if k not in protected] or list(sources)
    for key, sp in spans.items():
        c = Counter()
        for s0, e0 in _merge(sp):
            for ls, le in _split_days(s0, e0, tz):
                minutes = (le.astimezone(timezone.utc) - ls.astimezone(timezone.utc)).total_seconds() / 60
                c[_bucket_of(ls.date(), unit).isoformat()] += minutes / 60
                if key in heat_keys:
                    h = ls
                    while h < le:
                        nxt = min(le, (h.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)))
                        heat[h.weekday()][h.hour] += (nxt - h).total_seconds() / 60
                        h = nxt
        busy_week[key] = c
    weeks_in_range = max(1.0, days / 7)
    heat = [[round(v / weeks_in_range, 1) for v in row] for row in heat]   # minutes busy per week in that hour

    # ---------- work ----------
    work = None
    if protected:
        ws = [x for k in protected for x in spans.get(k, [])]
        shifts = []
        for ev in evs:
            if ev.source_key in protected and ev.end <= now_n:
                shifts.append((ev.start.replace(tzinfo=timezone.utc), ev.end.replace(tzinfo=timezone.utc)))
        hours_per = Counter()
        evening = weekend = total = 0.0
        for s0, e0 in _merge(ws):
            for ls, le in _split_days(s0, e0, tz):
                m = (le.astimezone(timezone.utc) - ls.astimezone(timezone.utc)).total_seconds() / 60
                total += m
                hours_per[ls.date().replace(day=1).isoformat()] += m / 60
                if ls.weekday() >= 5:
                    weekend += m
                ev18 = datetime.combine(ls.date(), time(18), tz)
                if le > ev18:
                    evening += (le.astimezone(timezone.utc) - max(ls, ev18).astimezone(timezone.utc)).total_seconds() / 60
        lengths = [(e - s).total_seconds() / 3600 for s, e in shifts]
        months = _buckets(start_local, now.astimezone(tz).date(), "month")
        work = {"sources": [sources[k].name for k in protected],
                "shifts": len(shifts), "hours": round(total / 60, 1),
                "avg_shift_hours": round(st.mean(lengths), 2) if lengths else None,
                "evening_share": round(evening / total, 3) if total else None,
                "weekend_share": round(weekend / total, 3) if total else None,
                "per_month": [{"month": m.isoformat(), "hours": round(hours_per[m.isoformat()], 1)} for m in months]}

    ask_like = [k for k in sources if k not in protected]
    return {
        "range": {"start": start_local.isoformat(), "end": now.astimezone(tz).date().isoformat(), "days": days,
                  "unit": unit},
        "kpi": {"decided": decided, "by_hand": by_hand, "by_rule": by_rule,
                "rule_share": round(by_rule / decided, 3) if decided else None,
                "median_wait_hours": round(st.median(waits), 1) if waits else None,
                "shared_share": round(shared / decided, 3) if decided else None},
        "methods": {"buckets": bkeys, "series": [{"key": m, "name": n, "values": [by_method[m][b] for b in bkeys]}
                                                  for m, n in METHODS]},
        "busy": {"buckets": bkeys, "series": [{"key": k, "name": sources[k].name, "color": sources[k].color,
                                               "values": [round(busy_week.get(k, Counter())[b], 1) for b in bkeys]}
                                              for k in sources if sources[k].enabled]},
        "heat": {"sources": heat_keys, "minutes": heat},
        "share_rate": [{"key": k, "name": sources[k].name, "color": sources[k].color,
                        "shared": per_source[k]["shared"], "skipped": per_source[k]["skipped"]}
                       for k in ask_like if sum(per_source[k].values())],
        "work": work,
        "top_titles": [{"source": sources[s].name if s in sources else s, "title": t, "shared": c["shared"],
                        "skipped": c["skipped"], "total": c["shared"] + c["skipped"]}
                       for (s, t), c in sorted(titles.items(), key=lambda x: -sum(x[1].values()))[:10]],
        "all_sources": [{"key": k, "name": s.name, "color": s.color, "protect": s.protect}
                        for k, s in sources.items() if s.enabled],
    }


@register
class StatsModule(Module):
    key = "stats"
    name = "Statistics"
    description = ("Charts of how you decide (by hand, by push, by rules), how busy each calendar is, when in "
                   "the week you are busy, and how much you work.")
    nav = [{"path": "/stats", "label": "Stats", "icon": "chart"}]

    def router(self, ctx):
        r = APIRouter(prefix="/api/m/stats", dependencies=[*ctx.protected, ctx.module_required(self.key)])

        @r.get("")
        def get_stats(days: int = Query(28, ge=7, le=400), heat: Optional[str] = None):
            keys = [k for k in (heat or "").split(",") if k]
            with ctx.session() as s:
                try:
                    return compute(s, ctx.settings.tz, days, heat_sources=keys or None)
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from None

        return r
