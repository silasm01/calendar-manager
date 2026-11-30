"""Statistics module."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from calmanage.db import session_scope
from calmanage.models import Decision, Event, Source, State
from calmanage.modules.stats import compute

from .test_api import H, client_for

TZ = ZoneInfo("Europe/Copenhagen")
NOW = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)


def _ev(s, key, src, start, hours, title="x", state=None, by=None, wait_h=2):
    st = start.astimezone(timezone.utc).replace(tzinfo=None)
    s.add(Event(key=key, source_key=src, uid=key, content_hash="h", title=title, start=st,
                end=st + timedelta(hours=hours), first_seen=st - timedelta(days=3)))
    s.flush()
    if state:
        s.add(Decision(event_key=key, state=state, decided_by=by,
                       decided_at=st - timedelta(days=3) + timedelta(hours=wait_h)))


def test_numbers_add_up(engine):
    L = lambda d, h: datetime(2026, 11, d, h, tzinfo=TZ)  # noqa: E731
    with session_scope(engine) as s:
        s.add(Source(key="work", name="Work", kind="ics", color="#c2571a", protect=True))
        s.flush()
        _ev(s, "a", "family", L(20, 18), 2, "Fodbold", State.SHARED, "web", 1)
        _ev(s, "b", "family", L(23, 9), 1, "Fodbold", State.SKIPPED, "push", 3)
        _ev(s, "c", "ronja", L(24, 10), 3, "Skole", State.SHARED, "rule:1")
        _ev(s, "d", "work", L(21, 15), 6)                  # Saturday 15-21: 3 h evening, all weekend
        _ev(s, "e", "work", L(25, 9), 7)                   # Wednesday 09-16
    with session_scope(engine) as s:
        out = compute(s, TZ, 28, now=NOW)
    k = out["kpi"]
    assert (k["decided"], k["by_hand"], k["by_rule"]) == (3, 2, 1)
    assert k["rule_share"] == round(1 / 3, 3) and k["median_wait_hours"] == 2.0 and k["shared_share"] == round(2 / 3, 3)
    assert out["range"]["unit"] == "week"
    fam = next(x for x in out["busy"]["series"] if x["key"] == "family")
    assert sum(fam["values"]) == 3.0
    w = out["work"]
    assert w["hours"] == 13.0 and w["shifts"] == 2 and w["avg_shift_hours"] == 6.5
    assert w["weekend_share"] == round(6 / 13, 3) and w["evening_share"] == round(3 / 13, 3)
    assert out["top_titles"][0] == {"source": "Family", "title": "Fodbold", "shared": 1, "skipped": 1, "total": 2}
    # the heatmap leaves out protected sources by default; Saturday 18:00 has family time? no: Friday 20th
    assert out["heat"]["sources"] == ["family", "ronja"]
    assert out["heat"]["minutes"][4][18] > 0                # Friday 20 Nov 18-19
    rates = {x["key"]: (x["shared"], x["skipped"]) for x in out["share_rate"]}
    assert rates == {"family": (1, 1), "ronja": (1, 0)}


def test_stats_api_and_months(settings, cfg, server):
    c, _ = client_for(settings, cfg, server)
    with c:
        assert c.get("/api/m/stats").status_code == 404
        c.put("/api/modules/stats", json={"enabled": True}, headers=H)
        got = c.get("/api/m/stats", params={"days": 365}).json()
        assert got["range"]["unit"] == "month" and len(got["methods"]["buckets"]) in (12, 13)
