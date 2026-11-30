from urllib.parse import quote

from fastapi.testclient import TestClient
from sqlmodel import Session

from calmanage.app import create_app
from calmanage.auth import set_password

from .conftest import RONJA_URL

H = {"X-CalManage": "1"}
DENTIST = "family|dentist@test|"
CLIMB_1 = "family|climbing@test|20261201T180000Z"


def client_for(settings, cfg, server, *, token="", auth="disabled"):
    settings = settings.model_copy(update={"api_token": token, "auth": auth})
    app = create_app(settings, cfg, client_factory=server.client, start_scheduler=False)
    return TestClient(app), app


def k(key):
    return quote(key, safe="")


def test_health_shows_dry_run(settings, cfg, server):
    c, _ = client_for(settings, cfg, server)
    with c:
        assert c.get("/health").json()["write_mode"] == "dry-run"


def test_sync_then_inbox_and_events(settings, cfg, server):
    c, _ = client_for(settings, cfg, server)
    with c:
        runs = c.post("/api/sync").json()
        assert {r["source_key"] for r in runs} == {"family", "ronja"}
        inbox = c.get("/api/inbox").json()
        assert len(inbox) >= 9 and all(e["state"] == "new" for e in inbox)
        allday = [e for e in inbox if e["all_day"]]
        assert allday[0]["start_date"] == "2026-12-06"
        sources = c.get("/api/sources").json()
        assert all(s["last_sync"]["ok"] for s in sources)
        assert c.get("/api/planned-writes").json() == []


def test_share_and_skip_through_api(settings, cfg, server):
    c, _ = client_for(settings, cfg, server)
    with c:
        c.post("/api/sync")
        detail = c.get(f"/api/events/{k(DENTIST)}").json()
        assert detail["targets"][0]["target"] == "ronja-blocked"
        assert detail["targets"][0]["live"] is False
        r = c.post(f"/api/events/{k(DENTIST)}/share", json={"privacy": "busy", "buffer_before": 15})
        assert r.status_code == 200 and r.json()["write_mode"] == "dry-run"
        assert DENTIST not in {e["key"] for e in c.get("/api/inbox").json()}
        pw = c.get("/api/planned-writes", params={"include_payload": True}).json()
        assert pw[0]["op"] == "put" and "SUMMARY:Busy" in pw[0]["payload"]
        r = c.post(f"/api/events/{k(CLIMB_1)}/skip", json={"series": True})
        assert len(r.json()["keys"]) == 5
        assert c.post(f"/api/events/{k(DENTIST)}/share", json={"privacy": "secret"}).status_code == 422
        assert c.post("/api/events/nope/share", json={}).status_code == 400


def test_failed_source_shows_in_sync_runs(settings, cfg, server):
    server.status[RONJA_URL] = 500
    c, _ = client_for(settings, cfg, server)
    with c:
        c.post("/api/sync")
        runs = c.get("/api/sync-runs").json()
    ronja = [r for r in runs if r["source_key"] == "ronja"][0]
    assert ronja["ok"] is False and "500" in ronja["error"]


def test_login_flow_and_csrf_header(settings, cfg, server):
    c, app = client_for(settings, cfg, server, auth="required")
    with c:
        assert c.get("/api/inbox").status_code == 401
        assert c.post("/api/login", json={"password": "x"}).status_code == 409  # no password yet
        with Session(app.state.engine) as s:
            set_password(s, "correct horse")
            s.commit()
        assert c.get("/api/me").json() == {**c.get("/api/me").json(), "logged_in": False, "password_set": True}
        assert c.post("/api/login", json={"password": "wrong"}).status_code == 401
        r = c.post("/api/login", json={"password": "correct horse"})
        assert r.status_code == 200
        assert "httponly" in r.headers["set-cookie"].lower()
        assert c.get("/api/inbox").status_code == 200
        assert c.post("/api/sync").status_code == 403           # no CSRF header
        assert c.post("/api/sync", headers=H).status_code == 200
        c.post("/api/logout")
        c.cookies.clear()
        assert c.get("/api/inbox").status_code == 401


def test_login_is_throttled(settings, cfg, server):
    c, app = client_for(settings, cfg, server, auth="required")
    with c:
        with Session(app.state.engine) as s:
            set_password(s, "correct horse")
            s.commit()
        codes = [c.post("/api/login", json={"password": "bad"}).status_code for _ in range(6)]
        assert codes[:5] == [401] * 5 and codes[5] == 429


def test_forged_cookie_is_refused(settings, cfg, server):
    c, _ = client_for(settings, cfg, server, auth="required")
    with c:
        c.cookies.set("calmanage_session", "eyJ1IjoxLCJleHAiOjk5OTk5OTk5OTl9.forged")
        assert c.get("/api/inbox").status_code == 401


def test_api_token_works_without_cookie(settings, cfg, server):
    c, _ = client_for(settings, cfg, server, token="s3cret", auth="required")
    with c:
        assert c.get("/api/inbox", headers={"Authorization": "Bearer s3cret"}).status_code == 200
        assert c.post("/api/sync", headers={"Authorization": "Bearer s3cret"}).status_code == 200
        assert c.get("/health").status_code == 200


def test_ui_fallback_when_not_built(settings, cfg, server, tmp_path):
    settings = settings.model_copy(update={"frontend_dir": tmp_path / "nope"})
    c, _ = client_for(settings, cfg, server)
    with c:
        assert c.get("/").status_code == 404
        assert c.get("/api/unknown").status_code == 404


def test_ui_serves_index_and_blocks_path_escape(settings, cfg, server, tmp_path):
    web = tmp_path / "web"
    (web / "_app").mkdir(parents=True)
    (web / "index.html").write_text("<html>app</html>")
    (web / "_app" / "x.js").write_text("js")
    (tmp_path / "secret.txt").write_text("secret")
    settings = settings.model_copy(update={"frontend_dir": web})
    c, _ = client_for(settings, cfg, server)
    with c:
        assert c.get("/").text == "<html>app</html>"
        assert c.get("/week").text == "<html>app</html>"     # SPA route
        assert c.get("/_app/x.js").text == "js"
        assert "secret" not in c.get("/..%2fsecret.txt").text


def test_rules_api_flow(settings, cfg, server):
    c, _ = client_for(settings, cfg, server)
    with c:
        c.post("/api/sync")
        p = c.post("/api/rules/preview", json={"conditions": {"title_any": ["climbing"]}}).json()
        assert p["count"] == 5 and p["open"] == 5
        r = c.post("/api/rules", json={"name": "Climbing", "conditions": {"title_any": ["climbing"]},
                                       "action": "share", "privacy": "title", "apply_now": True}).json()
        assert r["applied"]["shared"] == 5 and r["summary"] == 'title has "climbing"'
        assert all(e["title"].lower().find("climbing") < 0 for e in c.get("/api/inbox").json())
        second = c.post("/api/rules", json={"name": "Skip", "action": "skip"}).json()
        assert second["applied"] is None
        c.post(f"/api/rules/{second['id']}/move", json={"direction": "up"})
        assert [x["name"] for x in c.get("/api/rules").json()] == ["Skip", "Climbing"]
        log = c.get("/api/rule-log").json()
        assert len(log) == 5 and log[0]["rule_name"] == "Climbing"
        assert c.post(f"/api/rule-log/{log[0]['id']}/undo").json()["ok"]
        assert c.post(f"/api/rule-log/{log[0]['id']}/undo").status_code == 400
        assert log[0]["event_key"] in {e["key"] for e in c.get("/api/inbox").json()}
        bad = c.post("/api/rules", json={"name": "x", "conditions": {"sources": ["nope"]}})
        assert bad.status_code == 400
        assert c.post("/api/rules", json={"name": "x", "conditions": {"start_after": "9"}}).status_code == 422
        assert c.delete(f"/api/rules/{second['id']}").json()["ok"]
        assert c.put("/api/rules/999", json={"name": "x"}).status_code == 404
