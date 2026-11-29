import sqlite3

from sqlmodel import Session

from calmanage.legacy import import_legacy
from calmanage.models import Decision, State
from calmanage.sync import sync_all

from .conftest import EMPTY_CAL, FAMILY_BLOCKED_URL, NOW, RONJA_BLOCKED_URL


def blocked_cal(*events: str) -> bytes:
    body = "".join(events)
    return ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//CalManage//EN\r\n" + body + "END:VCALENDAR\r\n").encode()


def vevent(uid, start, end):
    return f"BEGIN:VEVENT\r\nUID:{uid}\r\nDTSTAMP:20261101T000000Z\r\nDTSTART:{start}\r\nDTEND:{end}\r\nSUMMARY:Busy\r\nEND:VEVENT\r\n"


def old_db(path):
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE event_buffers (id INTEGER PRIMARY KEY, event_uid TEXT, source TEXT,
            buffer_before INTEGER, buffer_after INTEGER);
        CREATE TABLE event_privacy (id INTEGER PRIMARY KEY, event_uid TEXT, source TEXT,
            use_generic_title BOOLEAN, use_generic_description BOOLEAN);
        CREATE TABLE ignored_events (id INTEGER PRIMARY KEY, event_uid TEXT UNIQUE);
        INSERT INTO event_buffers VALUES (1, 'dentist@test', 'family', 15, 30);
        INSERT INTO event_privacy VALUES (1, 'dentist@test', 'family', 1, 1);
        INSERT INTO ignored_events VALUES (1, 'free@test');
    """)
    con.commit()
    con.close()


def decision(engine, key):
    with Session(engine) as s:
        return s.get(Decision, key)


def test_import_reads_blocked_calendars_and_old_db(engine, settings, cfg, server, tmp_path):
    sync_all(engine, settings, cfg, client_factory=server.client, now=NOW)
    # Dentist 09:00-09:45 CET = 08:00-08:45Z, stored with 15/30 min buffers.
    # Birthday stored the old way: 00:00 UTC on the date.
    # Sunday dinner stored with an old time -> changed.
    server.files[RONJA_BLOCKED_URL] = blocked_cal(
        vevent("dentist@test", "20261203T074500Z", "20261203T091500Z"),
        vevent("birthday@test", "20261206T000000Z", "20261207T000000Z"),
        vevent("ongoing@test", "20261129T150000Z", "20261129T180000Z"),
        vevent("climbing@test", "20261103T180000Z", "20261103T200000Z"),
    )
    server.files[FAMILY_BLOCKED_URL] = EMPTY_CAL
    db = tmp_path / "old.db"
    old_db(db)
    before = len(server.requests)

    with Session(engine) as s:
        rep = import_legacy(s, cfg, settings, server.client(), db)
        s.commit()

    assert rep.errors == []
    d = decision(engine, "family|dentist@test|")
    assert d.state == State.SHARED and d.decided_by == "legacy-import"
    assert (d.buffer_before, d.buffer_after, d.privacy) == (15, 30, "busy")
    assert decision(engine, "family|birthday@test|").state == State.SHARED
    assert decision(engine, "family|ongoing@test|").state == State.CHANGED
    assert decision(engine, "family|climbing@test|20261201T180000Z").state == State.SHARED
    assert decision(engine, "family|free@test|").state == State.SKIPPED
    assert decision(engine, "family|floating@test|").state == State.NEW
    # Only GET requests, and the old database is untouched (opened read-only).
    assert {r.method for r in server.requests[before:]} == {"GET"}


def test_import_does_not_overwrite_newer_decisions(engine, settings, cfg, server):
    sync_all(engine, settings, cfg, client_factory=server.client, now=NOW)
    with Session(engine) as s:
        d = s.get(Decision, "family|dentist@test|")
        d.state, d.decided_by = State.SKIPPED, "web"
        s.add(d)
        s.commit()
    server.files[RONJA_BLOCKED_URL] = blocked_cal(vevent("dentist@test", "20261203T080000Z", "20261203T084500Z"))
    with Session(engine) as s:
        import_legacy(s, cfg, settings, server.client(), None)
        s.commit()
    assert decision(engine, "family|dentist@test|").state == State.SKIPPED
