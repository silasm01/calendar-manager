"""Work hours & pay."""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from calmanage.db import session_scope
from calmanage.models import Event, Source
from calmanage.modules.hours import PaySettings, period_of, shift_pay, summary

from .test_api import H, client_for

TZ = ZoneInfo("Europe/Copenhagen")

PS = PaySettings.model_validate({
    "hourly_rate": 150, "period_start_day": 20,
    "breaks": [{"min_shift_minutes": 360, "unpaid_minutes": 30}, {"min_shift_minutes": 240, "unpaid_minutes": 15}],
    "bonuses": [{"name": "Evening", "days": [0, 1, 2, 3, 4], "start": "18:00", "end": "24:00", "per_hour": 25},
                {"name": "Saturday", "days": [5], "start": "00:00", "end": "24:00", "per_hour": 40},
                {"name": "Night", "days": [0, 1, 2, 3, 4, 5, 6], "start": "23:00", "end": "06:00", "per_hour": 50}],
})


def local(y, m, d, h, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=TZ)


def test_periods_with_a_start_day():
    assert period_of(date(2026, 12, 5), 20) == (date(2026, 11, 20), date(2026, 12, 20))
    assert period_of(date(2026, 12, 20), 20) == (date(2026, 12, 20), date(2027, 1, 20))
    assert period_of(date(2026, 12, 5), 1) == (date(2026, 12, 1), date(2027, 1, 1))


def test_day_shift_with_break_and_no_bonus():
    p = shift_pay(local(2026, 12, 2, 9, 45), local(2026, 12, 2, 16, 0), PS, TZ)   # Wednesday, 6 h 15
    assert p["minutes"] == 375 and p["break"] == 30 and p["paid"] == 345
    assert p["bonuses"] == [] and p["pay"] == 862.5


def test_evening_bonus_with_the_break_shared():
    p = shift_pay(local(2026, 12, 3, 15, 0), local(2026, 12, 3, 21, 0), PS, TZ)   # Thursday 15–21: 3 h evening
    assert p["break"] == 30
    ev = p["bonuses"][0]
    assert ev["name"] == "Evening" and ev["minutes"] == 165.0   # 180 min × 330/360
    assert ev["amount"] == 68.75 and p["pay"] == 825 + 68.75


def test_saturday_and_night_past_midnight_add_up():
    p = shift_pay(local(2026, 12, 5, 20, 0), local(2026, 12, 6, 2, 0), PS, TZ)    # Saturday 20 – Sunday 02
    got = {b["name"]: b["minutes"] for b in p["bonuses"]}
    assert set(got) == {"Saturday", "Night"}
    assert got["Saturday"] == round(240 * 330 / 360, 1) and got["Night"] == round(180 * 330 / 360, 1)


def test_night_over_the_daylight_saving_change_counts_real_time():
    p = shift_pay(local(2026, 10, 24, 22, 0), local(2026, 10, 25, 6, 0), PS, TZ)  # clocks go back: 9 h
    assert p["minutes"] == 540


def test_summary_counts_work_sources_in_the_period(engine):
    with session_scope(engine) as s:
        s.add(Source(key="work", name="Work", kind="ics", color="#000", protect=True))
        s.flush()
        for i, (a, b) in enumerate([(local(2026, 11, 25, 9), local(2026, 11, 25, 17)),
                                    (local(2026, 12, 3, 15), local(2026, 12, 3, 21)),
                                    (local(2026, 12, 21, 9), local(2026, 12, 21, 12))]):   # next period
            s.add(Event(key=f"work|s{i}|", source_key="work", uid=f"s{i}", content_hash="h", title="Arbejde",
                        start=a.astimezone(timezone.utc).replace(tzinfo=None),
                        end=b.astimezone(timezone.utc).replace(tzinfo=None)))
    with session_scope(engine) as s:
        out = summary(s, PS, TZ, date(2026, 12, 1), now=datetime(2026, 11, 30, 12, tzinfo=timezone.utc))
    assert out["period"] == {"start": "2026-11-20", "end": "2026-12-19", "prev": "2026-10-20", "next": "2026-12-20"}
    assert out["totals"]["count"] == 2 and out["sources"] == ["work"]
    assert out["totals"]["paid"] == 450 + 330
    assert out["totals"]["done_pay"] == 1125.0     # only the 25 Nov shift is done
    assert out["bonuses"][0]["name"] == "Evening"


def test_hours_api(settings, cfg, server):
    c, _ = client_for(settings, cfg, server)
    with c:
        assert c.get("/api/m/hours/summary").status_code == 404           # module off
        c.put("/api/modules/hours", json={"enabled": True}, headers=H)
        bad = c.put("/api/m/hours/settings", json={"bonuses": [{"name": "x", "start": "25:00", "per_hour": 1}]},
                    headers=H)
        assert bad.status_code == 422
        ok = c.put("/api/m/hours/settings", json=PS.model_dump(), headers=H)
        assert ok.status_code == 200
        assert c.get("/api/m/hours/settings").json()["settings"]["hourly_rate"] == 150
        got = c.get("/api/m/hours/summary", params={"day": "2026-12-01"}).json()
        assert got["period"]["start"] == "2026-11-20" and len(got["history"]) == 6
