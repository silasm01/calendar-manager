"""Sources and targets in the database, set up in the app, and modules."""

from sqlmodel import Session, select

from calmanage import store
from calmanage.config import CalendarConfig
from calmanage.db import init_db, make_engine, seed_from_config, session_scope
from calmanage.models import Event, Source, Target

from .conftest import FAMILY_URL, RONJA_URL
from .test_api import H, client_for

NEW_URL = "https://feeds.test/new-secret-789.ics"


def _engine(settings):
    eng = make_engine(settings.database_url)
    init_db(eng)
    return eng


def test_seed_encrypts_secrets_and_db_wins_later(settings, cfg):
    eng = _engine(settings)
    with session_scope(eng) as s:
        seed_from_config(s, cfg, settings)
    with Session(eng) as s:
        fam = s.get(Source, "family")
        assert FAMILY_URL not in fam.settings and FAMILY_URL not in fam.secrets and fam.secrets
        assert store.config_from_db(s, settings).source("family").resolved_url() == FAMILY_URL
    # config.yaml changes later: the database keeps its value
    other = CalendarConfig.model_validate({"sources": [{"key": "family", "name": "X", "url": NEW_URL}]})
    with session_scope(eng) as s:
        seed_from_config(s, other, settings)
    with Session(eng) as s:
        live = store.config_from_db(s, settings).source("family")
        assert live.resolved_url() == FAMILY_URL and live.name == "Family"


def test_old_rows_without_options_are_filled_from_config(settings, cfg, monkeypatch):
    eng = _engine(settings)
    with session_scope(eng) as s:
        s.add(Source(key="family", name="Family", kind="ics", color="#000"))
        s.add(Target(key="ronja-blocked", name="R", kind="caldav"))
    with session_scope(eng) as s:
        seed_from_config(s, cfg, settings)
    with Session(eng) as s:
        live = store.config_from_db(s, settings)
        assert live.source("family").resolved_url() == FAMILY_URL
        # an $env: reference is stored as the reference, and read when used
        assert s.get(Target, "ronja-blocked").settings == '{"url": "$env:T_RONJA_BLOCKED"}'
        monkeypatch.setenv("T_RONJA_BLOCKED", "https://changed.test/")
        assert store.config_from_db(s, settings).target("ronja-blocked").resolved_url() == "https://changed.test/"


def test_add_test_change_and_delete_a_source_in_the_app(settings, cfg, server):
    server.files[NEW_URL] = server.files[FAMILY_URL]
    c, app = client_for(settings, cfg, server)
    with c:
        cat = c.get("/api/catalog").json()
        assert "ics" in {k["kind"] for k in cat["sources"]}
        assert "samesystem" not in {k["kind"] for k in cat["sources"]}  # its module is off
        body = {"key": "extra", "name": "Extra", "kind": "ics", "color": "#123456", "options": {"url": NEW_URL}}
        t = c.post("/api/config/sources/test", json=body, headers=H).json()
        assert t["ok"] and t["count"] >= 9
        bad = c.post("/api/config/sources/test", json={**body, "options": {"url": "https://feeds.test/nope.ics"}},
                     headers=H).json()
        assert bad["ok"] is False and "404" in bad["error"]
        made = c.post("/api/config/sources", json=body, headers=H).json()
        assert made["options"]["url"] == {"set": True}       # never sent back
        assert made["last_sync"]["ok"] and made["last_sync"]["new"] >= 9
        # change the name; the secret comes back as {"set": true} and is kept
        # test the saved source: the stored secret comes back as {"set": true} and is used
        again = c.post("/api/config/sources/test", json={**made, "name": "Extra"}, headers=H).json()
        assert again["ok"] and again["count"] >= 9
        tt = c.post("/api/config/targets/test", json={"key": "ronja-blocked", "name": "R", "options": {}},
                    headers=H)
        assert tt.status_code == 200
        ch = c.put("/api/config/sources/extra", json={**made, "name": "Extra 2"}, headers=H).json()
        assert ch["name"] == "Extra 2"
        assert app.state.cfg.source("extra").resolved_url() == NEW_URL
        assert c.post("/api/config/sources", json=body, headers=H).status_code == 400  # key used
        assert c.delete("/api/config/sources/extra", headers=H).json()["ok"]
        with Session(app.state.engine) as s:
            assert s.exec(select(Event).where(Event.source_key == "extra")).first() is None
        assert "extra" not in {x.key for x in app.state.cfg.sources}


def test_targets_in_the_app(settings, cfg, server):
    c, app = client_for(settings, cfg, server)
    with c:
        body = {"key": "nc", "name": "Nextcloud", "kind": "caldav",
                "options": {"url": "https://nc.test/cal/", "username": "me", "password": "pw-123"}}
        assert c.post("/api/config/targets", json={**body, "options": {"url": "ftp://x"}},
                      headers=H).status_code == 400
        made = c.post("/api/config/targets", json=body, headers=H).json()
        assert made["options"] == {"url": "https://nc.test/cal/", "username": "me", "password": {"set": True}}
        assert made["live"] is False
        assert app.state.cfg.target("nc").opt("password") == "pw-123"
        routes = c.get("/api/routes").json()
        assert "nc" in {t["key"] for t in routes["targets"]}
        assert c.delete("/api/config/targets/nc", headers=H).json()["ok"]


def test_modules_turn_on_and_off(settings, cfg, server):
    c, app = client_for(settings, cfg, server)
    with c:
        mods = {m["key"]: m for m in c.get("/api/modules").json()}
        assert set(mods) >= {"samesystem", "hours", "suggestions", "busy"}
        assert not mods["samesystem"]["enabled"]
        assert c.get("/api/m/samesystem/status").status_code == 404
        assert "modules" in c.get("/api/me").json()
        on = c.put("/api/modules/samesystem", json={"enabled": True}, headers=H).json()
        assert on["enabled"]
        assert c.get("/api/m/samesystem/status").json() == []
        cat = c.get("/api/catalog").json()
        assert "samesystem" in {k["kind"] for k in cat["sources"]}
        keys = [m["key"] for m in c.get("/api/me").json()["modules"]]
        assert "samesystem" in keys


def test_source_of_a_module_that_is_off_is_not_synced(settings, cfg, server, monkeypatch):
    monkeypatch.setenv("SCRAPER_TOKEN", "tok-1")
    server.files["http://scraper.test/work.ics?token=tok-1"] = server.files[RONJA_URL]
    c, app = client_for(settings, cfg, server)
    with c:
        c.put("/api/modules/samesystem", json={"enabled": True}, headers=H)
        body = {"key": "work", "name": "Work", "kind": "samesystem", "protect": True,
                "options": {"scraper_url": "http://scraper.test", "token": "$env:SCRAPER_TOKEN"}}
        made = c.post("/api/config/sources", json=body, headers=H).json()
        assert made["last_sync"]["ok"], made
        c.put("/api/modules/samesystem", json={"enabled": False}, headers=H)
        runs = c.post("/api/sync").json()
        assert "work" not in {r["source_key"] for r in runs}
