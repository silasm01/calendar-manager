from datetime import timedelta

from sqlmodel import Session, select

from calmanage.models import Decision, Event, State, SyncRun
from calmanage.sync import sync_all

from .conftest import FAMILY_URL, NOW, RONJA_URL


def run(engine, settings, cfg, server, now=NOW):
    return {r.source_key: r for r in sync_all(engine, settings, cfg, client_factory=server.client, now=now)}


def state_of(engine, key):
    with Session(engine) as s:
        return s.get(Decision, key).state


def set_shared(engine, key):
    with Session(engine) as s:
        ev = s.get(Event, key)
        d = s.get(Decision, key)
        d.state, d.shared_hash = State.SHARED, ev.content_hash
        s.add(d)
        s.commit()


DENTIST = "family|dentist@test|"


def test_first_sync_creates_new_events(engine, settings, cfg, server):
    runs = run(engine, settings, cfg, server)
    assert runs["family"].ok and runs["ronja"].ok
    assert runs["family"].new == runs["family"].seen == 10
    with Session(engine) as s:
        states = {d.state for d in s.exec(select(Decision)).all()}
    assert states == {State.NEW}


def test_second_sync_changes_nothing(engine, settings, cfg, server):
    run(engine, settings, cfg, server)
    r = run(engine, settings, cfg, server)["family"]
    assert (r.new, r.changed, r.removed) == (0, 0, 0)


def test_shared_event_that_moves_becomes_changed(engine, settings, cfg, server):
    run(engine, settings, cfg, server)
    set_shared(engine, DENTIST)
    server.files[FAMILY_URL] = server.files[FAMILY_URL].replace(b"T094500", b"T101500")
    r = run(engine, settings, cfg, server)["family"]
    assert r.changed == 1
    # Nothing overlaps the new time, so the copy is updated automatically.
    with Session(engine) as s:
        d = s.get(Decision, DENTIST)
        assert (d.state, d.decided_by) == (State.SHARED, "auto-update")


def test_changed_event_back_to_shared_time_is_shared_again(engine, settings, cfg, server):
    run(engine, settings, cfg, server)
    set_shared(engine, DENTIST)
    original = server.files[FAMILY_URL]
    server.files[FAMILY_URL] = original.replace(b"T094500", b"T101500")
    run(engine, settings, cfg, server)
    server.files[FAMILY_URL] = original
    run(engine, settings, cfg, server)
    assert state_of(engine, DENTIST) == State.SHARED


def test_new_event_that_moves_stays_new_with_new_time(engine, settings, cfg, server):
    run(engine, settings, cfg, server)
    server.files[FAMILY_URL] = server.files[FAMILY_URL].replace(b"T094500", b"T101500")
    r = run(engine, settings, cfg, server)["family"]
    assert r.changed == 0
    assert state_of(engine, DENTIST) == State.NEW
    with Session(engine) as s:
        assert s.get(Event, DENTIST).end.strftime("%H:%M") == "09:15"  # 10:15 CET


def test_deleted_event_becomes_removed_and_comes_back(engine, settings, cfg, server):
    run(engine, settings, cfg, server)
    set_shared(engine, DENTIST)
    original = server.files[FAMILY_URL]
    start = original.index(b"BEGIN:VEVENT\r\nUID:dentist@test") if b"\r\n" in original else original.index(b"BEGIN:VEVENT\nUID:dentist@test")
    end = original.index(b"END:VEVENT", start) + len(b"END:VEVENT")
    server.files[FAMILY_URL] = original[:start] + original[end:]
    r = run(engine, settings, cfg, server)["family"]
    assert r.removed == 1
    assert state_of(engine, DENTIST) == State.REMOVED
    server.files[FAMILY_URL] = original
    run(engine, settings, cfg, server)
    assert state_of(engine, DENTIST) == State.SHARED


def test_failed_fetch_removes_nothing(engine, settings, cfg, server):
    run(engine, settings, cfg, server)
    server.status[FAMILY_URL] = 500
    r = run(engine, settings, cfg, server)["family"]
    assert not r.ok and r.removed == 0
    assert "500" in r.error
    assert "secret" not in r.error  # the feed URL is never stored
    with Session(engine) as s:
        assert all(d.state == State.NEW for d in s.exec(select(Decision)).all())


def test_html_instead_of_calendar_is_a_failure(engine, settings, cfg, server):
    run(engine, settings, cfg, server)
    server.files[FAMILY_URL] = b"<html>login</html>"
    r = run(engine, settings, cfg, server)["family"]
    assert not r.ok and r.removed == 0


def test_event_that_ended_is_not_a_removal(engine, settings, cfg, server):
    run(engine, settings, cfg, server)
    later = NOW + timedelta(hours=3)  # Sunday dinner has ended by then
    r = run(engine, settings, cfg, server, now=later)["family"]
    assert r.removed == 0


def test_one_failing_source_does_not_stop_the_others(engine, settings, cfg, server):
    server.status[RONJA_URL] = 503
    runs = run(engine, settings, cfg, server)
    assert runs["family"].ok and not runs["ronja"].ok
    with Session(engine) as s:
        assert len(s.exec(select(SyncRun)).all()) == 2


def test_sync_only_reads(engine, settings, cfg, server):
    run(engine, settings, cfg, server)
    assert {r.method for r in server.requests} == {"GET"}


def test_plain_text_reason_from_feed_is_shown(engine, settings, cfg, server):
    import httpx

    def handler(request):
        if "family" in str(request.url):
            return httpx.Response(503, content=b"last good scrape is 30 h old: TimeoutError",
                                  headers={"content-type": "text/plain; charset=utf-8"})
        return server.handler(request)

    from calmanage.http import read_only_client
    runs = sync_all(engine, settings, cfg, now=NOW,
                    client_factory=lambda: read_only_client(transport=httpx.MockTransport(handler)))
    family = [r for r in runs if r.source_key == "family"][0]
    assert not family.ok and "30 h old" in family.error and "secret" not in family.error


def test_lookback_stores_past_events_without_deciding_them(engine, settings, cfg, server):
    """Past events are read and kept (for Work hours & pay), but get no rule, copy or inbox place."""
    from calmanage.models import Copy
    from calmanage.sync import sync_all
    back = settings.model_copy(update={"sync_lookback_days": 35})
    sync_all(engine, back, cfg, client_factory=server.client, now=NOW)
    with Session(engine) as s:
        past = s.exec(select(Event).where(Event.end <= NOW.replace(tzinfo=None))).all()
        assert past, "the fixture has past dates"
        assert all(s.get(Decision, e.key).state == State.NEW for e in past)
        assert s.exec(select(Copy)).first() is None
