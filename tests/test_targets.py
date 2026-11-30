import json
from datetime import datetime, timezone

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from calmanage import decisions
from calmanage.app import create_app
from calmanage.config import CalendarConfig, Settings, TargetConfig, WriteMode
from calmanage.copies import Effective
from calmanage.db import seed_from_config, session_scope
from calmanage.models import Copy, Decision, Event, PlannedWrite, Route, State
from calmanage.sync import sync_all
from calmanage.targets import check_target, execute_pending, google, known_kinds
from calmanage.targets.google import event_id, render_google

from .conftest import NOW, RONJA_URL

DENTIST = "family|dentist@test|"
WORK_URL = "https://feeds.test/work.ics"
WORK_ICS = (b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//t//EN\r\nBEGIN:VEVENT\r\nUID:shift-1\r\n"
            b"DTSTART:20261204T150000Z\r\nDTEND:20261204T200000Z\r\nSUMMARY:Arbejde\r\nEND:VEVENT\r\n"
            b"END:VCALENDAR\r\n")


def ev(**kw):
    base = dict(key="family|u|", source_key="family", uid="u", start=datetime(2026, 12, 3, 8, 0),
                end=datetime(2026, 12, 3, 9, 0), title="Dentist", location="Clinic", content_hash="h")
    base.update(kw)
    return Event(**base)


# ---------- Google rendering ----------

def test_plugins_are_registered():
    assert known_kinds() == ["caldav", "feed", "google"]


def test_google_render_privacy_buffers_and_no_reminders():
    body = json.loads(render_google(ev(), Effective("busy", 15, 30), "calmanage-" + "a" * 32)[0])
    assert body["summary"] == "Busy" and "location" not in body
    assert body["start"] == {"dateTime": "2026-12-03T07:45:00Z"} and body["end"] == {"dateTime": "2026-12-03T09:30:00Z"}
    assert body["reminders"] == {"useDefault": False, "overrides": []}
    assert body["id"] == "cm" + "a" * 32
    full = json.loads(render_google(ev(), Effective("full", 0, 0), "calmanage-" + "a" * 32)[0])
    assert full["summary"] == "Dentist" and full["location"] == "Clinic"


def test_google_all_day_and_valid_id():
    body = json.loads(render_google(ev(all_day=True, start_date="2026-12-06", end_date="2026-12-07"),
                                    Effective("title", 30, 30), "calmanage-0123456789abcdef0123456789abcdef")[0])
    assert body["start"] == {"date": "2026-12-06"} and body["end"] == {"date": "2026-12-07"}
    assert set(body["id"]) <= set("abcdefghijklmnopqrstuv0123456789")


# ---------- Google writer against a fake Google ----------

@pytest.fixture
def key_file(tmp_path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    path = tmp_path / "sa.json"
    path.write_text(json.dumps({"type": "service_account", "client_email": "bot@proj.iam.gserviceaccount.com",
                                "private_key": pem, "private_key_id": "k1",
                                "token_uri": "https://oauth2.googleapis.com/token"}))
    google._tokens.clear()
    return path, key.public_key()


class FakeGoogle:
    def __init__(self, public_key):
        self.public_key = public_key
        self.events: dict[str, dict] = {}
        self.calls: list[tuple[str, str]] = []

    def handle(self, req: httpx.Request) -> httpx.Response:
        self.calls.append((req.method, req.url.path))
        if req.url.host == "oauth2.googleapis.com":
            from urllib.parse import parse_qs
            jwt = parse_qs(req.content.decode())["assertion"][0]
            head, claims, sig = jwt.split(".")
            import base64
            from cryptography.hazmat.primitives import hashes
            from cryptography.hazmat.primitives.asymmetric import padding
            pad = lambda s: s + "=" * (-len(s) % 4)  # noqa: E731
            self.public_key.verify(base64.urlsafe_b64decode(pad(sig)), f"{head}.{claims}".encode(),
                                   padding.PKCS1v15(), hashes.SHA256())
            assert json.loads(base64.urlsafe_b64decode(pad(claims)))["iss"] == "bot@proj.iam.gserviceaccount.com"
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        assert req.headers["authorization"] == "Bearer tok"
        parts = req.url.path.split("/")
        if req.method == "GET" and parts[-2] == "calendars":
            return httpx.Response(200, json={"summary": "Ronja calendar"})
        eid = parts[-1] if parts[-1] != "events" else None
        if req.method == "PUT":
            if eid not in self.events:
                return httpx.Response(404, json={"error": {"message": "Not Found"}})
            self.events[eid] = json.loads(req.content)
            return httpx.Response(200, json=self.events[eid])
        if req.method == "POST":
            body = json.loads(req.content)
            self.events[body["id"]] = body
            return httpx.Response(200, json=body)
        if req.method == "DELETE":
            return httpx.Response(204 if self.events.pop(eid, None) else 410)
        return httpx.Response(400)


def google_cfg(cfg: CalendarConfig, key_path) -> CalendarConfig:
    data = cfg.model_dump()
    data["targets"] = [{"key": "ronja-calendar", "name": "Ronja calendar", "kind": "google",
                        "calendar_id": "abc@group.calendar.google.com", "credentials_file": str(key_path),
                        "allow_writes": True},
                       {"key": "family-calendar", "name": "Family calendar", "kind": "google",
                        "calendar_id": "def@group.calendar.google.com", "credentials_file": str(key_path),
                        "allow_writes": True}]
    data["routes"] = [{"source": "family", "target": "ronja-calendar"},
                      {"source": "ronja", "target": "family-calendar"}]
    return CalendarConfig.model_validate(data)


def test_google_live_write_update_delete(engine, settings, cfg, server, key_file):
    path, pub = key_file
    gcfg = google_cfg(cfg, path)
    with session_scope(engine) as s:
        seed_from_config(s, gcfg)
    fake = FakeGoogle(pub)
    live = settings.model_copy(update={"write_mode": WriteMode.LIVE})
    factory = lambda t: httpx.Client(transport=httpx.MockTransport(fake.handle))  # noqa: E731
    sync_all(engine, live, gcfg, client_factory=server.client, now=NOW, write_client_factory=factory)
    with session_scope(engine) as s:
        decisions.share(s, live, gcfg, DENTIST, by="test", privacy="title")
    with session_scope(engine) as s:
        assert execute_pending(s, live, gcfg, client_factory=factory) == {"sent": 1, "failed": 0}
    (eid, body), = fake.events.items()
    assert body["summary"] == "Dentist" and ("PUT" in [m for m, _ in fake.calls])  # PUT 404 -> POST
    with session_scope(engine) as s:
        decisions.share(s, live, gcfg, DENTIST, by="test", privacy="busy")
    with session_scope(engine) as s:
        execute_pending(s, live, gcfg, client_factory=factory)
    assert fake.events[eid]["summary"] == "Busy" and len(fake.events) == 1   # same event, updated
    with session_scope(engine) as s:
        decisions.skip(s, live, gcfg, DENTIST, by="test")
    with session_scope(engine) as s:
        execute_pending(s, live, gcfg, client_factory=factory)
    assert fake.events == {}
    assert sum(1 for m, p in fake.calls if p != "/token" and m == "POST") == 1  # one insert, then updates
    token_calls = [c for c in fake.calls if c[0] == "POST" and c[1] == "/token"]
    assert len(token_calls) == 1  # the token is reused


def test_google_dry_run_sends_nothing(engine, settings, cfg, server, key_file):
    path, pub = key_file
    gcfg = google_cfg(cfg, path)
    with session_scope(engine) as s:
        seed_from_config(s, gcfg)
    fake = FakeGoogle(pub)
    factory = lambda t: httpx.Client(transport=httpx.MockTransport(fake.handle))  # noqa: E731
    sync_all(engine, settings, gcfg, client_factory=server.client, now=NOW, write_client_factory=factory)
    with session_scope(engine) as s:
        decisions.share(s, settings, gcfg, DENTIST, by="test")
        execute_pending(s, settings, gcfg, client_factory=factory)
    with Session(engine) as s:
        pw = s.exec(select(PlannedWrite).where(PlannedWrite.target_key == "ronja-calendar")).one()
    assert pw.mode == "dry-run" and json.loads(pw.payload)["summary"] == "Busy"
    assert fake.calls == []


def test_google_check_is_read_only(settings, key_file):
    path, pub = key_file
    fake = FakeGoogle(pub)
    t = TargetConfig(key="x", name="X", kind="google", calendar_id="abc@group.calendar.google.com",
                     credentials_file=str(path))
    out = check_target(t, settings, client_factory=lambda _: httpx.Client(transport=httpx.MockTransport(fake.handle)))
    assert out.startswith('OK: can read "Ronja calendar"')
    assert [m for m, p in fake.calls if p != "/token"] == ["GET"]


def test_google_target_needs_calendar_id():
    with pytest.raises(ValueError):
        TargetConfig(key="x", name="X", kind="google")


# ---------- route modes ----------

def with_work(cfg):
    data = cfg.model_dump()
    data["sources"].append({"key": "work", "name": "Work", "url": WORK_URL, "protect": True})
    data["routes"] += [{"source": "work", "target": "ronja-blocked", "mode": "always", "default_privacy": "title"},
                       {"source": "work", "target": "family-blocked", "mode": "always", "default_privacy": "title"}]
    return CalendarConfig.model_validate(data)


def test_always_route_copies_every_event_with_no_decision(engine, settings, cfg, server):
    wcfg = with_work(cfg)
    with session_scope(engine) as s:
        seed_from_config(s, wcfg)
    server.files[WORK_URL] = WORK_ICS
    sync_all(engine, settings, wcfg, client_factory=server.client, now=NOW)
    with Session(engine) as s:
        copies = s.exec(select(Copy).where(Copy.event_key == "work|shift-1|")).all()
        assert {c.target_key for c in copies} == {"ronja-blocked", "family-blocked"}
        payload = s.exec(select(PlannedWrite).where(PlannedWrite.event_key == "work|shift-1|")).first().payload
    assert "SUMMARY:Arbejde" in payload
    c = TestClient(create_app(settings.model_copy(update={"auth": "disabled"}), wcfg,
                              client_factory=server.client, start_scheduler=False))
    with c:
        assert "work|shift-1|" not in {e["key"] for e in c.get("/api/inbox").json()}  # no decision needed


def test_always_copy_moves_with_the_shift_even_if_it_overlaps(engine, settings, cfg, server):
    wcfg = with_work(cfg)
    with session_scope(engine) as s:
        seed_from_config(s, wcfg)
    server.files[WORK_URL] = WORK_ICS
    sync_all(engine, settings, wcfg, client_factory=server.client, now=NOW)
    server.files[WORK_URL] = WORK_ICS.replace(b"T200000Z", b"T210000Z")
    sync_all(engine, settings, wcfg, client_factory=server.client, now=NOW)
    with Session(engine) as s:
        planned = s.exec(select(PlannedWrite).where(PlannedWrite.event_key == "work|shift-1|",
                                                    PlannedWrite.status == "planned")).all()
    assert len(planned) == 2 and all("21:00Z" in p.summary for p in planned)


def test_routes_api_turns_routes_on_and_off(settings, cfg, server):
    app = create_app(settings.model_copy(update={"auth": "disabled"}), cfg, client_factory=server.client,
                     start_scheduler=False)
    with TestClient(app) as c:
        c.post("/api/sync")
        c.post(f"/api/events/{DENTIST.replace('|', '%7C').replace('@', '%40')}/share", json={})
        state = c.get("/api/routes").json()
        assert {s["key"] for s in state["sources"]} == {"family", "ronja"}
        # Family -> family-blocked as "always": every family event gets a copy there.
        r = c.put("/api/routes", json={"source": "family", "target": "family-blocked", "mode": "always"}).json()
        assert r["planned"] >= 1
        # Turn the original route off: the dentist copy in ronja-blocked is deleted.
        c.put("/api/routes", json={"source": "family", "target": "ronja-blocked", "enabled": False})
        assert DENTIST not in {e["key"] for e in c.get("/api/inbox").json()}
        with Session(app.state.engine) as s:
            assert s.get(Copy, (DENTIST, "ronja-blocked")) is None
            dels = s.exec(select(PlannedWrite).where(PlannedWrite.op == "delete")).all()
        assert [d.target_key for d in dels] == ["ronja-blocked"]
        assert c.put("/api/routes", json={"source": "nope", "target": "ronja-blocked"}).status_code == 400


def test_app_route_choices_survive_a_restart(engine, settings, cfg):
    with session_scope(engine) as s:
        r = s.exec(select(Route).where(Route.source_key == "family")).one()
        r.enabled, r.mode = False, "always"
        s.add(r)
    with session_scope(engine) as s:
        seed_from_config(s, cfg)
    with Session(engine) as s:
        r = s.exec(select(Route).where(Route.source_key == "family")).one()
        assert (r.enabled, r.mode) == (False, "always")


def test_skip_keeps_always_copies(engine, settings, cfg, server):
    with session_scope(engine) as s:
        s.add(Route(source_key="family", target_key="family-blocked", mode="always"))
    sync_all(engine, settings, cfg, client_factory=server.client, now=NOW)
    with session_scope(engine) as s:
        decisions.share(s, settings, cfg, DENTIST, by="web")
        decisions.skip(s, settings, cfg, DENTIST, by="web")
    with Session(engine) as s:
        assert {c.target_key for c in s.exec(select(Copy).where(Copy.event_key == DENTIST)).all()} == {"family-blocked"}
