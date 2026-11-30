"""Public holidays."""

from datetime import date

from calmanage.modules.holidays import between, easter, holidays

from .test_api import H, client_for


def test_easter_and_the_moving_holidays():
    assert easter(2026) == date(2026, 4, 5) and easter(2027) == date(2027, 3, 28)
    got = {h["name"]: h["date"] for h in holidays(2027, observed=False)}
    assert len(got) == 10
    assert got["Skærtorsdag"] == "2027-03-25" and got["Kristi himmelfartsdag"] == "2027-05-06"
    assert got["2. pinsedag"] == "2027-05-17" and "Store bededag" not in got


def test_store_bededag_only_until_2023_and_observed_days():
    assert any(h["name"] == "Store bededag" and h["date"] == "2023-05-05" for h in holidays(2023))
    days = between(date(2026, 12, 20), date(2027, 1, 2))
    assert [h["name"] for h in days] == ["Juleaften", "Juledag", "2. juledag", "Nytårsaften", "Nytårsdag"]
    assert days[0]["kind"] == "observed" and days[1]["kind"] == "public"


def test_holidays_api(settings, cfg, server):
    c, _ = client_for(settings, cfg, server)
    with c:
        assert c.get("/api/m/holidays", params={"start": "2026-12-01", "end": "2026-12-31"}).status_code == 404
        c.put("/api/modules/holidays", json={"enabled": True, "settings": {"observed": False}}, headers=H)
        got = c.get("/api/m/holidays", params={"start": "2026-12-01", "end": "2026-12-31"}).json()
        assert [h["name"] for h in got] == ["Juledag", "2. juledag"]
