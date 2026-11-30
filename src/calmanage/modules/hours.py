"""Work hours & pay: hours and pay per pay period, from your work shifts.

Settings (all in the app):
- which sources hold work shifts (default: the protected sources)
- hourly rate
- the first day of a pay period (1 = calendar month; 20 = the 20th to the 19th)
- unpaid break rules: for example 30 minutes on shifts of 6 hours or more
  (the rule with the longest shift length that fits is used)
- bonuses: extra kr per hour on some weekdays between two times, for
  example +25 kr/h Monday–Friday 18:00–24:00. An end before the start goes
  past midnight. Bonuses that overlap are added together.

The unpaid break is taken from the bonus time and the other time in the same
proportion, because the app does not know when you had your break.
Only shifts that are not all-day count. The amounts are estimates before tax.
"""

from __future__ import annotations

import calendar as _cal
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlmodel import Session, col, select

from ..models import Event, Source
from . import Module, get_settings, register, save


def _hhmm(v: str) -> str:
    h, _, m = (v or "").partition(":")
    if not (h.isdigit() and m.isdigit() and len(m) == 2 and 0 <= int(h) <= 24 and 0 <= int(m) < 60):
        raise ValueError("use HH:MM")
    if int(h) == 24 and int(m) != 0:
        raise ValueError("use HH:MM")
    return f"{int(h):02d}:{m}"


class BreakRule(BaseModel):
    min_shift_minutes: int = Field(ge=0, le=24 * 60)
    unpaid_minutes: int = Field(ge=0, le=240)


class Bonus(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    days: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4])   # 0 = Monday
    start: str = "18:00"
    end: str = "24:00"
    per_hour: float = Field(ge=0, le=10000)

    @field_validator("start", "end")
    @classmethod
    def _t(cls, v: str) -> str:
        return _hhmm(v)

    @field_validator("days")
    @classmethod
    def _d(cls, v: list[int]) -> list[int]:
        if not v or any(d < 0 or d > 6 for d in v):
            raise ValueError("days are 0 (Monday) to 6 (Sunday)")
        return sorted(set(v))


class PaySettings(BaseModel):
    sources: list[str] = []            # empty: the protected sources
    hourly_rate: float = Field(default=0, ge=0, le=10000)
    currency: str = Field(default="kr", max_length=8)
    period_start_day: int = Field(default=1, ge=1, le=28)
    breaks: list[BreakRule] = []
    bonuses: list[Bonus] = []


# ---------- periods ----------

def _add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    return date(y, m, min(d.day, _cal.monthrange(y, m)[1]))


def period_of(day: date, start_day: int) -> tuple[date, date]:
    """(first day, first day of the next period)."""
    first = day.replace(day=start_day) if day.day >= start_day else _add_months(day.replace(day=start_day), -1)
    return first, _add_months(first, 1)


# ---------- one shift ----------

def _windows(b: Bonus, day0: date, day1: date, tz: ZoneInfo):
    """The bonus windows (aware datetimes) that touch the days day0..day1."""
    sh, sm = map(int, b.start.split(":"))
    eh, em = map(int, b.end.split(":"))
    d = day0 - timedelta(days=1)
    while d <= day1:
        if d.weekday() in b.days:
            start = datetime.combine(d, time(0), tz) + timedelta(hours=sh, minutes=sm)
            end_day = d if (eh, em) > (sh, sm) else d + timedelta(days=1)
            end = datetime.combine(end_day, time(0), tz) + timedelta(hours=eh, minutes=em)
            yield start, end
        d += timedelta(days=1)


def _utc(d: datetime) -> datetime:
    return d.astimezone(timezone.utc)   # real elapsed time, also over a daylight saving change


def _overlap(a0, a1, b0, b1) -> float:
    return max(0.0, (min(_utc(a1), _utc(b1)) - max(_utc(a0), _utc(b0))).total_seconds() / 60)


def shift_pay(start: datetime, end: datetime, ps: PaySettings, tz: ZoneInfo) -> dict:
    s, e = start.astimezone(tz), end.astimezone(tz)
    minutes = max(0.0, (_utc(e) - _utc(s)).total_seconds() / 60)
    unpaid = 0
    fitting = [r for r in ps.breaks if minutes >= r.min_shift_minutes]
    if fitting:
        unpaid = max(fitting, key=lambda r: r.min_shift_minutes).unpaid_minutes
    unpaid = min(unpaid, minutes)
    paid = minutes - unpaid
    share = paid / minutes if minutes else 0
    bonuses = []
    for b in ps.bonuses:
        bm = sum(_overlap(s, e, w0, w1) for w0, w1 in _windows(b, s.date(), e.date(), tz)) * share
        if bm > 0:
            bonuses.append({"name": b.name, "minutes": round(bm, 1), "amount": round(bm / 60 * b.per_hour, 2)})
    base = paid / 60 * ps.hourly_rate
    return {"minutes": round(minutes, 1), "break": round(unpaid, 1), "paid": round(paid, 1),
            "base": round(base, 2), "bonuses": bonuses,
            "pay": round(base + sum(x["amount"] for x in bonuses), 2)}


# ---------- a period ----------

def work_sources(session: Session, ps: PaySettings) -> list[str]:
    if ps.sources:
        return ps.sources
    return list(session.exec(select(Source.key).where(Source.protect == True)).all())  # noqa: E712


def summary(session: Session, ps: PaySettings, tz: ZoneInfo, day: date, now: datetime) -> dict:
    first, nxt = period_of(day, ps.period_start_day)
    a = datetime.combine(first, time(0), tz).astimezone(timezone.utc).replace(tzinfo=None)
    b = datetime.combine(nxt, time(0), tz).astimezone(timezone.utc).replace(tzinfo=None)
    keys = work_sources(session, ps)
    rows = session.exec(select(Event).where(col(Event.source_key).in_(keys), col(Event.removed_at).is_(None),
                                            Event.all_day == False, Event.start >= a, Event.start < b)  # noqa: E712
                        .order_by(col(Event.start))).all() if keys else []
    now_n = now.astimezone(timezone.utc).replace(tzinfo=None)
    shifts, totals = [], {"minutes": 0.0, "break": 0.0, "paid": 0.0, "base": 0.0, "pay": 0.0,
                          "done_pay": 0.0, "done_paid": 0.0, "count": 0}
    bonus_totals: dict[str, dict] = {}
    for ev in rows:
        st = ev.start.replace(tzinfo=timezone.utc)
        en = ev.end.replace(tzinfo=timezone.utc)
        p = shift_pay(st, en, ps, tz)
        done = ev.end <= now_n
        shifts.append({"key": ev.key, "source": ev.source_key, "title": ev.title, "start": st.isoformat(),
                       "end": en.isoformat(), "done": done, **p})
        totals["count"] += 1
        for k in ("minutes", "break", "paid", "base", "pay"):
            totals[k] += p[k]
        if done:
            totals["done_pay"] += p["pay"]
            totals["done_paid"] += p["paid"]
        for x in p["bonuses"]:
            t = bonus_totals.setdefault(x["name"], {"name": x["name"], "minutes": 0.0, "amount": 0.0})
            t["minutes"] += x["minutes"]
            t["amount"] += x["amount"]
    totals = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in totals.items()}
    return {"period": {"start": first.isoformat(), "end": (nxt - timedelta(days=1)).isoformat(),
                       "prev": _add_months(first, -1).isoformat(), "next": nxt.isoformat()},
            "sources": keys, "currency": ps.currency, "rate": ps.hourly_rate, "shifts": shifts, "totals": totals,
            "bonuses": [{**t, "minutes": round(t["minutes"], 1), "amount": round(t["amount"], 2)}
                        for t in bonus_totals.values()]}


def history(session: Session, ps: PaySettings, tz: ZoneInfo, day: date, now: datetime, n: int = 6) -> list[dict]:
    first, _ = period_of(day, ps.period_start_day)
    out = []
    for i in range(n - 1, -1, -1):
        d = _add_months(first, -i)
        sm = summary(session, ps, tz, d, now)
        out.append({"start": sm["period"]["start"], "end": sm["period"]["end"],
                    "paid_hours": round(sm["totals"]["paid"] / 60, 2), "pay": sm["totals"]["pay"]})
    return out


# ---------- the module ----------

@register
class HoursModule(Module):
    key = "hours"
    name = "Work hours & pay"
    description = ("Hours and pay per pay period from your work shifts, with your hourly rate, "
                   "unpaid breaks, and evening or weekend bonuses.")
    nav = [{"path": "/hours", "label": "Hours", "icon": "clock"}]

    @staticmethod
    def pay_settings(session: Session) -> PaySettings:
        return PaySettings.model_validate(get_settings(session, "hours"))

    def router(self, ctx):
        r = APIRouter(prefix="/api/m/hours", dependencies=[*ctx.protected, ctx.module_required(self.key)])
        tz = ctx.settings.tz

        @r.get("/settings")
        def get_pay():
            with ctx.session() as s:
                ps = self.pay_settings(s)
                sources = [{"key": x.key, "name": x.name, "protect": x.protect}
                           for x in s.exec(select(Source).order_by(Source.name)).all()]
            return {"settings": ps.model_dump(), "sources": sources}

        @r.put("/settings")
        def put_pay(body: PaySettings):
            from ..db import session_scope
            with session_scope(ctx.engine) as s:
                save(s, self.key, settings=body.model_dump(), raw=True)
            return body.model_dump()

        def _day(value: Optional[str]) -> date:
            if not value:
                return datetime.now(tz).date()
            try:
                return date.fromisoformat(value)
            except ValueError:
                raise HTTPException(status_code=400, detail="use YYYY-MM-DD") from None

        @r.get("/summary")
        def get_summary(day: Optional[str] = Query(None, description="any day in the period")):
            now = datetime.now(timezone.utc)
            with ctx.session() as s:
                ps = self.pay_settings(s)
                out = summary(s, ps, tz, _day(day), now)
                out["history"] = history(s, ps, tz, _day(day), now)
            return out

        return r
