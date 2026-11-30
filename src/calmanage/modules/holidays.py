"""Public holidays: a marker for you only.

Danish public holidays show in the inbox, the week view, the event details
and Who is busy, so you know the day when you decide. They are never events:
nothing is stored, routed or shared.

The 10 public holidays (helligdage) are worked out from the date of Easter.
Store bededag is a holiday only up to 2023 (it was abolished from 2024).
"Observed" days are not public holidays, but many people have them off:
Grundlovsdag (5 June), Juleaften (24 December) and Nytårsaften (31 December).
"""

from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, HTTPException, Query

from ..fields import FieldSpec
from . import Module, get_settings, register


def easter(year: int) -> date:
    """Easter Sunday (Gregorian calendar; the anonymous algorithm)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def holidays(year: int, observed: bool = True) -> list[dict]:
    e = easter(year)
    days = [
        (date(year, 1, 1), "Nytårsdag"),
        (e - timedelta(days=3), "Skærtorsdag"),
        (e - timedelta(days=2), "Langfredag"),
        (e, "Påskedag"),
        (e + timedelta(days=1), "2. påskedag"),
        (e + timedelta(days=39), "Kristi himmelfartsdag"),
        (e + timedelta(days=49), "Pinsedag"),
        (e + timedelta(days=50), "2. pinsedag"),
        (date(year, 12, 25), "Juledag"),
        (date(year, 12, 26), "2. juledag"),
    ]
    out = [{"date": d.isoformat(), "name": n, "kind": "public"} for d, n in days]
    if year <= 2023:
        out.append({"date": (e + timedelta(days=26)).isoformat(), "name": "Store bededag", "kind": "public"})
    if observed:
        out += [{"date": date(year, 6, 5).isoformat(), "name": "Grundlovsdag", "kind": "observed"},
                {"date": date(year, 12, 24).isoformat(), "name": "Juleaften", "kind": "observed"},
                {"date": date(year, 12, 31).isoformat(), "name": "Nytårsaften", "kind": "observed"}]
    return sorted(out, key=lambda x: x["date"])


def between(start: date, end: date, observed: bool = True) -> list[dict]:
    out = []
    for y in range(start.year, end.year + 1):
        out += [h for h in holidays(y, observed) if start.isoformat() <= h["date"] <= end.isoformat()]
    return out


@register
class HolidaysModule(Module):
    key = "holidays"
    name = "Public holidays"
    description = ("Shows Danish public holidays in the inbox, the week and the event details, so you know "
                   "the day when you decide. Only for you: holidays are never shared.")
    fields = [FieldSpec("observed", "Also show Grundlovsdag, Juleaften and Nytårsaften", "bool", default=True,
                        help="Not public holidays, but many people have them off.")]

    def router(self, ctx):
        r = APIRouter(prefix="/api/m/holidays", dependencies=[*ctx.protected, ctx.module_required(self.key)])

        @r.get("")
        def list_holidays(start: str = Query(..., description="YYYY-MM-DD"), end: str = Query(...)):
            try:
                a, b = date.fromisoformat(start), date.fromisoformat(end)
            except ValueError:
                raise HTTPException(status_code=400, detail="use YYYY-MM-DD") from None
            if b < a or (b - a).days > 800:
                raise HTTPException(status_code=400, detail="the range must be 0–800 days")
            with ctx.session() as s:
                observed = bool(get_settings(s, self.key).get("observed", True))
            return between(a, b, observed)

        return r
