from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from calmanage import push
from calmanage.app import create_app
from calmanage.db import session_scope
from calmanage.models import Decision, PlannedWrite, PushNotice, PushSubscription, State
from calmanage.push import Gone, PushPrefs, in_quiet
from calmanage.sync import sync_all

from .conftest import FAMILY_URL, NOW, RONJA_URL

DENTIST = "family|dentist@test|"


class FakePush:
    def __init__(self, gone: set[str] = frozenset()):
        self.sent: list[tuple[str, dict]] = []
        self.gone = gone

    def __call__(self, sub, payload):
        if sub.endpoint in self.gone:
            raise Gone()
        self.sent.append((sub.endpoint, payload))


def subscribe(engine, endpoint="https://push.test/abc"):
    with session_scope(engine) as s:
        s.add(PushSubscription(endpoint=endpoint, p256dh="p" * 20, auth="a" * 16))


def set_prefs(engine, **kw):
    with session_scope(engine) as s:
        push.save_prefs(s, PushPrefs(**kw))


def sync(engine, settings, cfg, server, fake, now=NOW):
    return sync_all(engine, settings, cfg, client_factory=server.client, now=now, push_sender=fake)


ONE_EVENT = (b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//t//EN\r\nBEGIN:VEVENT\r\nUID:r1\r\n"
             b"DTSTART:20261205T100000Z\r\nDTEND:20261205T110000Z\r\nSUMMARY:Yoga\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
EMPTY = b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//t//EN\r\nEND:VCALENDAR\r\n"


def test_quiet_hours_wrap_midnight():
    p = PushPrefs(quiet_start="22:00", quiet_end="07:00")
    at = lambda h, m=0: datetime(2026, 12, 1, h, m)  # noqa: E731
    assert in_quiet(p, at(23)) and in_quiet(p, at(3)) and in_quiet(p, at(6, 59))
    assert not in_quiet(p, at(7)) and not in_quiet(p, at(12))
    assert not in_quiet(PushPrefs(quiet_start=None, quiet_end=None), at(3))
    assert in_quiet(PushPrefs(quiet_start="13:00", quiet_end="14:00"), at(13, 30))


def test_no_device_means_no_push_and_no_backlog_later(engine, settings, cfg, server):
    fake = FakePush()
    set_prefs(engine, quiet_start=None, quiet_end=None)
    sync(engine, settings, cfg, server, fake)
    subscribe(engine)
    sync(engine, settings, cfg, server, fake)
    assert fake.sent == []  # old events are not sent when you turn push on


def test_few_new_events_get_one_push_each_with_buttons(engine, settings, cfg, server):
    fake = FakePush()
    set_prefs(engine, quiet_start=None, quiet_end=None, summary_over=3)
    subscribe(engine)
    server.files[FAMILY_URL] = EMPTY
    server.files[RONJA_URL] = ONE_EVENT
    sync(engine, settings, cfg, server, fake)
    (endpoint, p), = fake.sent
    assert p["title"] == "Ronja: Yoga" and "Sat 5 Dec 11:00–12:00" in p["body"]
    assert [a["action"] for a in p["actions"]] == ["share", "skip", "later"]
    assert p["actions"][0]["title"] == "Share as busy"
    assert p["url"] == "/?event=ronja|r1|" and p["token"]
    sync(engine, settings, cfg, server, fake)
    assert len(fake.sent) == 1  # told only once


def test_many_new_events_get_one_summary(engine, settings, cfg, server):
    fake = FakePush()
    set_prefs(engine, quiet_start=None, quiet_end=None, summary_over=3)
    subscribe(engine)
    sync(engine, settings, cfg, server, fake)
    (_, p), = fake.sent
    assert p["tag"] == "summary" and "need a decision" in p["body"]


def test_series_is_one_item(engine, settings, cfg, server):
    fake = FakePush()
    set_prefs(engine, quiet_start=None, quiet_end=None, summary_over=10)
    subscribe(engine)
    sync(engine, settings, cfg, server, fake)
    climbing = [p for _, p in fake.sent if "Climbing" in p["title"]]
    assert len(climbing) == 1 and "5 dates" in climbing[0]["body"]
    assert climbing[0]["actions"][0]["title"] == "Share all"


def test_quiet_hours_hold_then_morning_summary(engine, settings, cfg, server):
    fake = FakePush()
    set_prefs(engine, quiet_start="22:00", quiet_end="07:00", summary_over=3)
    subscribe(engine)
    server.files[FAMILY_URL] = EMPTY
    server.files[RONJA_URL] = ONE_EVENT
    night = datetime(2026, 11, 29, 23, 30, tzinfo=timezone.utc)  # 00:30 local
    sync(engine, settings, cfg, server, fake, now=night)
    assert fake.sent == []
    with Session(engine) as s:
        assert s.exec(select(PushNotice).where(PushNotice.held == True)).one()  # noqa: E712
    morning = datetime(2026, 11, 30, 6, 30, tzinfo=timezone.utc)  # 07:30 local
    sync(engine, settings, cfg, server, fake, now=morning)
    (_, p), = fake.sent
    assert p["title"] == "Good morning" and p["body"].startswith("1 event needs")
    sync(engine, settings, cfg, server, fake, now=morning + timedelta(minutes=10))
    assert len(fake.sent) == 1


def test_gone_subscription_is_removed(engine, settings, cfg, server):
    fake = FakePush(gone={"https://push.test/old"})
    set_prefs(engine, quiet_start=None, quiet_end=None)
    subscribe(engine, "https://push.test/old")
    subscribe(engine, "https://push.test/new")
    server.files[FAMILY_URL] = EMPTY
    server.files[RONJA_URL] = ONE_EVENT
    sync(engine, settings, cfg, server, fake)
    with Session(engine) as s:
        assert [x.endpoint for x in s.exec(select(PushSubscription)).all()] == ["https://push.test/new"]
    assert len(fake.sent) == 1


def test_sync_failure_is_told_after_three_in_a_row(engine, settings, cfg, server):
    fake = FakePush()
    set_prefs(engine, quiet_start=None, quiet_end=None, summary_over=10)
    subscribe(engine)
    server.files[FAMILY_URL] = EMPTY
    sync(engine, settings, cfg, server, fake)
    server.status[RONJA_URL] = 500
    for i in range(4):
        sync(engine, settings, cfg, server, fake, now=NOW + timedelta(minutes=10 * (i + 1)))
    failed = [p for _, p in fake.sent if p["title"].startswith("Sync failed")]
    assert len(failed) == 1 and "Ronja" in failed[0]["title"]


def test_push_errors_never_stop_the_sync(engine, settings, cfg, server):
    def broken(sub, payload):
        raise RuntimeError("network down")
    set_prefs(engine, quiet_start=None, quiet_end=None)
    subscribe(engine)
    runs = sync(engine, settings, cfg, server, broken)
    assert all(r.ok for r in runs)


# ---------- action tokens and the API ----------

def test_action_token(engine):
    with Session(engine) as s:
        t = push.make_action_token(s, DENTIST, ["share", "skip"])
        assert push.read_action_token(s, t)["e"] == DENTIST
        body, sig = t.split(".")
        assert push.read_action_token(s, body + "." + sig[:-2] + "xx") is None
        assert push.read_action_token(s, "nonsense") is None


def client(settings, cfg, server, fake):
    settings = settings.model_copy(update={"auth": "required"})
    app = create_app(settings, cfg, client_factory=server.client, push_sender=fake, start_scheduler=False)
    return TestClient(app), app


def test_action_endpoint_shares_without_login(settings, cfg, server):
    fake = FakePush()
    c, app = client(settings, cfg, server, fake)
    with c:
        sync_all(app.state.engine, app.state.settings, cfg, client_factory=server.client, now=NOW)
        with Session(app.state.engine) as s:
            token = push.make_action_token(s, DENTIST, ["share", "skip"])
        r = c.post("/api/push/action", json={"token": token, "action": "share"})
        assert r.status_code == 200 and r.json()["write_mode"] == "dry-run"
        with Session(app.state.engine) as s:
            assert s.get(Decision, DENTIST).state == State.SHARED
            assert s.get(Decision, DENTIST).decided_by == "push"
            assert s.exec(select(PlannedWrite)).one().mode == "dry-run"
        again = c.post("/api/push/action", json={"token": token, "action": "skip"})
        assert again.status_code == 400 and "already decided" in again.json()["detail"]
        assert c.post("/api/push/action", json={"token": "x.y", "action": "share"}).status_code == 400
        assert c.get("/api/push").status_code == 401  # everything else still needs login


def test_push_settings_api(settings, cfg, server):
    fake = FakePush()
    settings = settings.model_copy(update={"auth": "disabled"})
    app = create_app(settings, cfg, client_factory=server.client, push_sender=fake, start_scheduler=False)
    with TestClient(app) as c:
        info = c.get("/api/push").json()
        assert len(info["public_key"]) > 80 and info["devices"] == []
        assert c.post("/api/push/test").status_code == 400
        sub = {"endpoint": "https://push.test/xyz", "keys": {"p256dh": "p" * 20, "auth": "a" * 16}, "label": "Phone"}
        assert c.post("/api/push/subscribe", json=sub).json()["ok"]
        assert c.post("/api/push/subscribe", json=sub).json()["ok"]  # same device twice: one row
        assert len(c.get("/api/push").json()["devices"]) == 1
        assert c.post("/api/push/test").json() == {"sent": 1}
        assert c.post("/api/push/subscribe", json={**sub, "endpoint": "http://insecure"}).status_code == 422
        r = c.put("/api/push/prefs", json={"enabled": True, "quiet_start": "23:00", "quiet_end": "06:30", "summary_over": 5})
        assert r.json()["quiet_start"] == "23:00"
        assert c.put("/api/push/prefs", json={"quiet_start": "25:00"}).status_code == 422
        c.post("/api/push/unsubscribe", json={"endpoint": sub["endpoint"]})
        assert c.get("/api/push").json()["devices"] == []
        assert c.get("/api/push").json()["public_key"] == info["public_key"]  # keys are kept


def test_real_webpush_encryption_path(engine, settings, monkeypatch):
    """The real sender encrypts and signs; only the HTTP call is fake."""
    import pywebpush
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    import base64
    import os

    calls = []

    class Resp:
        status_code = 201
        text = ""
        headers: dict = {}

    def fake_post(url, data=None, headers=None, timeout=None, **kw):
        calls.append((url, headers, data))
        return Resp()

    monkeypatch.setattr(pywebpush.requests, "post", fake_post)
    client_key = ec.generate_private_key(ec.SECP256R1())
    p256dh = base64.urlsafe_b64encode(client_key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)).rstrip(b"=").decode()
    auth = base64.urlsafe_b64encode(os.urandom(16)).rstrip(b"=").decode()
    with session_scope(engine) as s:
        s.add(PushSubscription(endpoint="https://fcm.googleapis.com/fcm/send/abc", p256dh=p256dh, auth=auth))
    with session_scope(engine) as s:
        assert push.send_test(s, settings) == 1
    (url, headers, data), = calls
    assert url.startswith("https://fcm.googleapis.com/")
    assert headers["content-encoding"] == "aes128gcm" and headers["authorization"].startswith("vapid t=")
    assert b"notifications work" not in data  # the payload is encrypted


# ---------- decide later, daily summary ----------

def test_snooze_hides_and_pushes_again_later(settings, cfg, server):
    from datetime import datetime, timedelta, timezone

    from sqlmodel import Session

    from calmanage import push as P
    from calmanage.models import Decision

    from .test_api import H, client_for, k
    c, app = client_for(settings, cfg, server)
    with c:
        c.post("/api/sync")
        key = c.get("/api/inbox").json()[0]["key"]
        r = c.post(f"/api/events/{k(key)}/snooze", json={"until": "3h"}, headers=H)
        assert r.status_code == 200 and r.json()["keys"] == [key]
        assert key not in {e["key"] for e in c.get("/api/inbox").json()}
        assert key in {e["key"] for e in c.get("/api/inbox", params={"include_snoozed": 1}).json()}
        assert c.post(f"/api/events/{k(key)}/snooze", json={"until": "yesterday"}, headers=H).status_code == 400
        with Session(app.state.engine) as s:
            d = s.get(Decision, key)
            d.snoozed_until = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=1)
            s.add(d)
            s.commit()
            items = P.collect(s, settings, datetime.now(timezone.utc))
        assert any(i.dedupe.startswith(f"again|{key}|") for i in items)
        assert key in {e["key"] for e in c.get("/api/inbox").json()}


def test_daily_summary_once_a_day(settings, engine, monkeypatch):
    from datetime import datetime, timezone

    from calmanage import push as P
    from calmanage.db import session_scope
    from calmanage.models import PushSubscription
    sent = []
    with session_scope(engine) as s:
        P.save_prefs(s, P.PushPrefs(daily_at="08:00", quiet_start=None, quiet_end=None))
        s.add(PushSubscription(endpoint="https://push.test/1", p256dh="x" * 20, auth="y" * 12))
    monkeypatch.setattr(P, "waiting_count", lambda session, now: 4)
    early = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)    # 07:00 local
    late = datetime(2026, 12, 1, 7, 5, tzinfo=timezone.utc)     # 08:05 local
    for when, expect in ((early, False), (late, True), (late, False)):
        with session_scope(engine) as s:
            assert P.daily_summary(s, settings, now=when, sender=lambda sub, p: sent.append(p)) is expect
    assert len(sent) == 1 and "4 events need a decision" in sent[0]["body"]
