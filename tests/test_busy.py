"""Who is busy."""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from calmanage.db import session_scope
from calmanage.models import Event, Source
from calmanage.modules.busy import week

from .test_api import H, client_for

TZ = ZoneInfo("Europe/Copenhagen")


def _ev(key, src, a, b, busy=True, title="x"):
    return Event(key=f"{src}|{key}|", source_key=src, uid=key, content_hash="h", title=title, busy=busy,
                 start=a.astimezone(timezone.utc).replace(tzinfo=None), end=b.astimezone(timezone.utc).replace(tzinfo=None))


def test_free_time_is_the_gaps_everyone_shares(engine):
    L = lambda h, m=0: datetime(2026, 12, 1, h, m, tzinfo=TZ)  # noqa: E731  Tuesday
    with session_scope(engine) as s:
        s.add(_ev("a", "family", L(9), L(11)))
        s.add(_ev("b", "ronja", L(10), L(12, 30)))
        s.add(_ev("c", "ronja", L(14), L(14, 30)))
        s.add(_ev("d", "ronja", L(16), L(20), busy=False))          # free: does not block
        s.add(Event(key="family|trip|", source_key="family", uid="trip", content_hash="h", title="Trip",
                    all_day=True, start_date="2026-12-02", end_date="2026-12-03", busy=True,
                    start=datetime(2026, 12, 1, 23), end=datetime(2026, 12, 2, 23)))
    with session_scope(engine) as s:
        got = week(s, TZ, date(2026, 12, 1), [], "08:00", "22:00", 60, days=2)
    tue, wed = got["days"]
    free = [(f["start"][11:16], f["end"][11:16]) for f in tue["free"]]
    assert free == [("08:00", "09:00"), ("12:30", "14:00"), ("14:30", "22:00")]
    assert {lane["source"] for lane in tue["lanes"]} == {"family", "ronja"}
    assert wed["free"] == []                        # the busy all-day trip fills the day
    fam = next(lane for lane in wed["lanes"] if lane["source"] == "family")
    assert fam["all_day"] == [{"title": "Trip", "busy": True}]


def test_busy_api(settings, cfg, server):
    c, _ = client_for(settings, cfg, server)
    with c:
        assert c.get("/api/m/busy/week").status_code == 404
        c.put("/api/modules/busy", json={"enabled": True}, headers=H)
        c.post("/api/sync")
        got = c.get("/api/m/busy/week", params={"start": "2026-11-30", "sources": "family"}).json()
        assert got["sources"] == ["family"] and len(got["days"]) == 7
        assert c.get("/api/m/busy/week", params={"day_start": "20:00", "day_end": "08:00"}).status_code == 400
