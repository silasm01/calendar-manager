"""Rule suggestions (trial module)."""

from urllib.parse import quote

from .test_api import H, client_for


def test_suggests_after_three_same_decisions_and_can_make_the_rule(settings, cfg, server):
    c, app = client_for(settings, cfg, server)
    with c:
        assert c.get("/api/m/suggestions").status_code == 404          # off
        c.put("/api/modules/suggestions", json={"enabled": True}, headers=H)
        c.post("/api/sync")
        inbox = c.get("/api/inbox").json()
        singles = [e for e in inbox if not e["is_recurring"] and e["title"]][:3]
        assert len(singles) == 3
        assert c.get("/api/m/suggestions").json() == []
        # give three different events the same title from the same calendar, then skip them
        from sqlmodel import Session

        from calmanage.models import Event
        with Session(app.state.engine) as s:
            for e in singles:
                row = s.get(Event, e["key"])
                row.title = "Fodbold"
                s.add(row)
            s.commit()
        for e in singles:
            assert c.post(f"/api/events/{quote(e['key'], safe='')}/skip", json={}, headers=H).status_code == 200
        got = c.get("/api/m/suggestions").json()
        assert len(got) == 1 and got[0]["action"] == "skip" and got[0]["count"] == 3
        assert "Fodbold" in got[0]["text"]
        # min_count is a setting; saving it keeps the hidden list
        c.put("/api/modules/suggestions", json={"settings": {"min_count": 4}}, headers=H)
        assert c.get("/api/m/suggestions").json() == []
        c.put("/api/modules/suggestions", json={"settings": {"min_count": 3}}, headers=H)
        sid = c.get("/api/m/suggestions").json()[0]["id"]
        made = c.post("/api/m/suggestions/accept", json={"id": sid}, headers=H).json()
        assert made["ok"] and made["rule_id"]
        assert c.get("/api/m/suggestions").json() == []                 # the rule covers them now
        rules = c.get("/api/rules").json()
        assert rules[0]["action"] == "skip" and rules[0]["conditions"]["title_any"] == ["Fodbold"]


def test_dismiss_hides_a_suggestion(settings, cfg, server, monkeypatch):
    from calmanage.modules import suggestions as S
    fake = [{"id": "abc", "text": "x", "count": 3, "action": "skip", "rule": {}, "summary": ""}]
    monkeypatch.setattr(S, "find", lambda s, tz, n, dismissed: [x for x in fake if x["id"] not in dismissed])
    c, _ = client_for(settings, cfg, server)
    with c:
        c.put("/api/modules/suggestions", json={"enabled": True}, headers=H)
        assert len(c.get("/api/m/suggestions").json()) == 1
        c.post("/api/m/suggestions/dismiss", json={"id": "abc"}, headers=H)
        assert c.get("/api/m/suggestions").json() == []
