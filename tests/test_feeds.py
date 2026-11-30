"""Shared feeds (iCal feed targets)."""

import icalendar

from calmanage.config import WriteMode

from .test_api import H, client_for, k


def test_feed_target_gets_copies_and_serves_them(settings, cfg, server):
    live = settings.model_copy(update={"write_mode": WriteMode.LIVE})
    c, app = client_for(live, cfg, server)
    with c:
        assert "feed" not in {t["kind"] for t in c.get("/api/catalog").json()["targets"]}
        c.put("/api/modules/feeds", json={"enabled": True}, headers=H)
        made = c.post("/api/config/targets", json={"key": "silas-feed", "name": "Silas busy", "kind": "feed",
                                                    "allow_writes": True, "options": {}}, headers=H).json()
        assert made["options"]["token"] == {"set": True} and made["live"]
        c.put("/api/routes", json={"source": "family", "target": "silas-feed", "enabled": True,
                                    "mode": "ask", "default_privacy": "busy"}, headers=H)
        c.post("/api/sync")
        ev = next(e for e in c.get("/api/inbox").json() if e["source"] == "family" and not e["is_recurring"])
        assert c.post(f"/api/events/{k(ev['key'])}/share", json={}, headers=H).status_code == 200
        feeds = c.get("/api/m/feeds").json()
        assert feeds[0]["events"] >= 1
        url = feeds[0]["url"]
        path = url[url.index("/feed/"):]
        got = c.get(path)
        assert got.status_code == 200 and got.headers["content-type"].startswith("text/calendar")
        cal = icalendar.Calendar.from_ical(got.text)
        events = [x for x in cal.walk("VEVENT")]
        assert events and str(events[0]["SUMMARY"]) == "Busy"
        assert c.get("/feed/wrong.ics").status_code == 404
        # a new address: the old one stops
        c.post("/api/m/feeds/silas-feed/new-address", headers=H)
        assert c.get(path).status_code == 404
        new = c.get("/api/m/feeds").json()[0]["url"].split("testserver")[-1]
        assert c.get(new).status_code == 200
        # module off: the feed answers 404
        c.put("/api/modules/feeds", json={"enabled": False}, headers=H)
        assert c.get(new).status_code == 404
