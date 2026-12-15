"""Overblik module: the contract v1 under /overblik/."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from calmanage.db import session_scope
from calmanage.models import Decision, Event, State

from .test_api import H, client_for


def test_overblik_module(settings, cfg, server, monkeypatch):
    c, app = client_for(settings, cfg, server)
    with c:
        assert c.get("/overblik/manifest.json").status_code == 404           # module off
        c.put("/api/modules/overblik", json={"enabled": True}, headers=H)
        c.post("/api/sync")
        m = c.get("/overblik/manifest.json", headers={"Host": "cal.test", "X-Forwarded-Proto": "https"}).json()
        assert m["id"] == "calmanage" and m["url"] == "https://cal.test" and m["color"] == "blue"
        assert c.get("/api/m/overblik/info").json()["token"] is False
        tok = c.post("/api/m/overblik/token", json={"write": False, "hass": True}, headers=H).json()["token"]
        assert c.get("/api/m/overblik/info").json()["scopes"] == ["hass", "read"]
        anon = TestClient(app)
        assert anon.get("/overblik/summary").status_code == 401
        h = {"Authorization": f"Bearer {tok}"}
        blocks = anon.get("/overblik/summary", headers=h).json()["blocks"]
        assert blocks[0]["type"] == "headline"
        tools = {t["name"]: t for t in anon.get("/overblik/tools", headers=h).json()["tools"]}
        assert set(tools) == {"waiting", "upcoming", "problems", "share", "skip", "sync"}
        assert tools["share"]["write"] and not tools["waiting"]["write"]
        wait = anon.post("/overblik/tools/waiting", json={"arguments": {}}, headers=h).json()
        assert wait["ok"]
        up = anon.post("/overblik/tools/upcoming", json={"arguments": {"days": 60}}, headers=h).json()["result"]["events"]
        assert isinstance(up, list)
        # a read token cannot decide
        if wait["result"]["events"]:
            key = wait["result"]["events"][0]["key"]
            assert anon.post("/overblik/tools/skip", json={"arguments": {"key": key}}, headers=h).status_code == 403
        ents = {e["key"] for e in anon.get("/overblik/hass", headers=h).json()["entities"]}
        assert {"waiting", "problems", "next_event"} <= ents
        # with write: skip an event
        tok = c.post("/api/m/overblik/token", json={"write": True, "hass": False}, headers=H).json()["token"]
        h = {"Authorization": f"Bearer {tok}"}
        now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
        with session_scope(app.state.engine) as s:
            src = cfg.sources[0].key
            s.add(Event(key=f"{src}|ov|", source_key=src, uid="ov", content_hash="h", title="Tandlæge",
                        start=now + timedelta(days=2), end=now + timedelta(days=2, hours=1)))
            s.flush()
            s.add(Decision(event_key=f"{src}|ov|", state=State.NEW))
        # an all-day event today and a timed one: the card shows both (the time field holds at most 8 characters)
        with session_scope(app.state.engine) as s:
            today = now.date()
            s.add(Event(key=f"{src}|allday|", source_key=src, uid="allday", content_hash="h", title="Juleaften",
                        all_day=True, start_date=today.isoformat(), end_date=(today + timedelta(days=1)).isoformat(),
                        start=now.replace(hour=0, minute=0, second=0), end=now.replace(hour=0, minute=0, second=0) + timedelta(days=1)))
        blocks = anon.get("/overblik/summary", headers=h)
        assert blocks.status_code == 200, blocks.text
        rows = next(b for b in blocks.json()["blocks"] if b["type"] == "rows")["rows"]
        assert any(r["time"] == "Hele dag" for r in rows)
        # with problems: a badge (it gave HTTP 500 with a tone the contract does not know)
        from types import SimpleNamespace
        from calmanage import problems
        monkeypatch.setattr(problems, "find", lambda *a, **k: [SimpleNamespace(title="Kilden svarer ikke", detail="")] * 2)
        res = anon.get("/overblik/summary", headers=h)
        assert res.status_code == 200, res.text
        assert {"type": "badge", "text": "2 problemer", "tone": "warn"} in res.json()["blocks"]
        monkeypatch.undo()
        r = anon.post("/overblik/tools/skip", json={"arguments": {"key": f"{src}|ov|"}}, headers=h).json()
        assert r["ok"], r
        with session_scope(app.state.engine) as s:
            assert s.get(Decision, f"{src}|ov|").state == State.SKIPPED
            assert s.get(Decision, f"{src}|ov|").decided_by == "overblik"
        r = anon.post("/overblik/tools/share", json={"arguments": {"key": "nope"}}, headers=h).json()
        assert not r["ok"] and "no event" in r["error"]
        assert anon.get("/overblik/hass", headers=h).status_code == 403
        # module off again: 404
        c.put("/api/modules/overblik", json={"enabled": False}, headers=H)
        assert anon.get("/overblik/summary", headers=h).status_code == 404
