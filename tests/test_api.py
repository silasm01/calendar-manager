from fastapi.testclient import TestClient

from calmanage.app import create_app

from .conftest import RONJA_URL


def client_for(settings, cfg, server, token=""):
    settings = settings.model_copy(update={"api_token": token})
    app = create_app(settings, cfg, client_factory=server.client, start_scheduler=False)
    return TestClient(app)


def test_health_shows_dry_run(settings, cfg, server):
    with client_for(settings, cfg, server) as c:
        r = c.get("/health")
    assert r.json()["write_mode"] == "dry-run"


def test_sync_then_inbox_and_events(settings, cfg, server):
    with client_for(settings, cfg, server) as c:
        runs = c.post("/api/sync").json()
        assert {r["source_key"] for r in runs} == {"family", "ronja"}
        inbox = c.get("/api/inbox").json()
        assert len(inbox) >= 9 and all(e["state"] == "new" for e in inbox)
        allday = [e for e in inbox if e["all_day"]]
        assert allday[0]["start_date"] == "2026-12-06"
        family = c.get("/api/events", params={"source": "family"}).json()
        assert all(e["source"] == "family" for e in family)
        sources = c.get("/api/sources").json()
        assert all(s["last_sync"]["ok"] for s in sources)
        assert c.get("/api/planned-writes").json() == []


def test_failed_source_shows_in_sync_runs(settings, cfg, server):
    server.status[RONJA_URL] = 500
    with client_for(settings, cfg, server) as c:
        c.post("/api/sync")
        runs = c.get("/api/sync-runs").json()
    ronja = [r for r in runs if r["source_key"] == "ronja"][0]
    assert ronja["ok"] is False and "500" in ronja["error"]


def test_token_is_required_when_set(settings, cfg, server):
    with client_for(settings, cfg, server, token="s3cret") as c:
        assert c.get("/api/inbox").status_code == 401
        assert c.get("/api/inbox", headers={"Authorization": "Bearer s3cret"}).status_code == 200
        assert c.get("/health").status_code == 200
