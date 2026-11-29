from sqlmodel import Session, select

from calmanage import decisions
from calmanage.config import CalendarConfig
from calmanage.db import seed_from_config, session_scope
from calmanage.models import Copy, Decision, PlannedWrite, State
from calmanage.sync import sync_all

from .conftest import FAMILY_URL, NOW, RONJA_URL

DENTIST = "family|dentist@test|"
CLIMB_1 = "family|climbing@test|20261201T180000Z"


def sync(engine, settings, cfg, server, now=NOW):
    return sync_all(engine, settings, cfg, client_factory=server.client, now=now)


def planned(engine):
    with Session(engine) as s:
        return s.exec(select(PlannedWrite).where(PlannedWrite.status == "planned")).all()


def test_share_plans_one_put_per_route_with_privacy(engine, settings, cfg, server):
    sync(engine, settings, cfg, server)
    with session_scope(engine) as s:
        decisions.share(s, settings, cfg, DENTIST, by="web", privacy="title")
    (pw,) = planned(engine)
    assert pw.target_key == "ronja-blocked" and pw.op == "put"
    assert "SUMMARY:Dentist" in pw.payload and "Clinic" not in pw.payload  # title only
    with Session(engine) as s:
        d = s.get(Decision, DENTIST)
        assert d.state == State.SHARED and d.privacy == "title"


def test_full_privacy_includes_location_and_busy_hides_all(engine, settings, cfg, server):
    sync(engine, settings, cfg, server)
    with session_scope(engine) as s:
        decisions.share(s, settings, cfg, DENTIST, by="web", privacy="full")
    assert "LOCATION:Clinic" in planned(engine)[0].payload
    with session_scope(engine) as s:
        decisions.share(s, settings, cfg, DENTIST, by="web", privacy="busy")
    (pw,) = planned(engine)
    assert "SUMMARY:Busy" in pw.payload and "Dentist" not in pw.payload


def test_buffers_extend_the_copy(engine, settings, cfg, server):
    sync(engine, settings, cfg, server)
    with session_scope(engine) as s:
        decisions.share(s, settings, cfg, DENTIST, by="web", buffer_before=15, buffer_after=30)
    p = planned(engine)[0].payload
    assert "DTSTART:20261203T074500Z" in p and "DTEND:20261203T091500Z" in p


def test_all_day_copy_stays_all_day(engine, settings, cfg, server):
    sync(engine, settings, cfg, server)
    with session_scope(engine) as s:
        decisions.share(s, settings, cfg, "family|birthday@test|", by="web", buffer_before=30)
    p = planned(engine)[0].payload
    assert "DTSTART;VALUE=DATE:20261206" in p and "DTEND;VALUE=DATE:20261207" in p


def test_sharing_again_without_change_plans_nothing(engine, settings, cfg, server):
    sync(engine, settings, cfg, server)
    with session_scope(engine) as s:
        decisions.share(s, settings, cfg, DENTIST, by="web")
    with session_scope(engine) as s:
        decisions.share(s, settings, cfg, DENTIST, by="web")
    with Session(engine) as s:
        assert len(s.exec(select(PlannedWrite)).all()) == 1


def test_series_share_and_skip(engine, settings, cfg, server):
    sync(engine, settings, cfg, server)
    with session_scope(engine) as s:
        keys = decisions.share(s, settings, cfg, CLIMB_1, by="web", series=True)
    assert len(keys) == 5
    with Session(engine) as s:
        assert len(s.exec(select(Copy)).all()) == 5
    with session_scope(engine) as s:
        decisions.skip(s, settings, cfg, CLIMB_1, by="web")  # only this one
    with Session(engine) as s:
        assert s.get(Decision, CLIMB_1).state == State.SKIPPED
        assert len(s.exec(select(Copy)).all()) == 4
        deletes = s.exec(select(PlannedWrite).where(PlannedWrite.op == "delete")).all()
    assert len(deletes) == 1


def test_removed_event_deletes_its_copy(engine, settings, cfg, server):
    sync(engine, settings, cfg, server)
    with session_scope(engine) as s:
        decisions.share(s, settings, cfg, DENTIST, by="web")
    original = server.files[FAMILY_URL]
    nl = b"\r\n" if b"\r\n" in original else b"\n"
    start = original.index(b"BEGIN:VEVENT" + nl + b"UID:dentist@test")
    end = original.index(b"END:VEVENT", start) + len(b"END:VEVENT")
    server.files[FAMILY_URL] = original[:start] + original[end:]
    sync(engine, settings, cfg, server)
    with Session(engine) as s:
        assert s.exec(select(Copy)).all() == []
        ops = [p.op for p in s.exec(select(PlannedWrite).where(PlannedWrite.status == "planned")).all()]
    assert ops == ["delete"]


def _with_work(cfg_dict_cfg: CalendarConfig, work_url: str) -> CalendarConfig:
    data = cfg_dict_cfg.model_dump()
    data["sources"].append({"key": "work", "name": "Work", "url": work_url, "protect": True})
    return CalendarConfig.model_validate(data)


WORK_URL = "https://feeds.test/work.ics"
WORK_ICS = (b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//t//EN\r\nBEGIN:VEVENT\r\nUID:shift-1\r\n"
            b"DTSTART:20261203T090000Z\r\nDTEND:20261203T130000Z\r\nSUMMARY:Arbejde\r\nEND:VEVENT\r\n"
            b"END:VCALENDAR\r\n")


def test_changed_event_that_overlaps_work_is_not_auto_updated(engine, settings, cfg, server):
    cfg = _with_work(cfg, WORK_URL)
    with session_scope(engine) as s:
        seed_from_config(s, cfg)
    server.files[WORK_URL] = WORK_ICS
    sync(engine, settings, cfg, server)
    with session_scope(engine) as s:
        decisions.share(s, settings, cfg, DENTIST, by="web")
    # Dentist moves from 09:00 to 11:00 CET (10:00Z), into the work shift.
    server.files[FAMILY_URL] = server.files[FAMILY_URL].replace(
        b"20261203T090000\r\nDTEND;TZID=Europe/Copenhagen:20261203T094500",
        b"20261203T110000\r\nDTEND;TZID=Europe/Copenhagen:20261203T114500").replace(
        b"20261203T090000\nDTEND;TZID=Europe/Copenhagen:20261203T094500",
        b"20261203T110000\nDTEND;TZID=Europe/Copenhagen:20261203T114500")
    sync(engine, settings, cfg, server)
    with Session(engine) as s:
        d = s.get(Decision, DENTIST)
        assert d.state == State.CHANGED
        assert "Arbejde" in d.conflict and "work" in d.conflict
    # You decide: share it anyway.
    with session_scope(engine) as s:
        decisions.share(s, settings, cfg, DENTIST, by="web")
    with Session(engine) as s:
        d = s.get(Decision, DENTIST)
        assert d.state == State.SHARED and d.conflict is None


def test_overlap_with_shared_event_to_same_target_counts(engine, settings, cfg, server):
    sync(engine, settings, cfg, server)
    with session_scope(engine) as s:
        decisions.share(s, settings, cfg, DENTIST, by="web")
        decisions.share(s, settings, cfg, "family|floating@test|", by="web")  # Wed 2 Dec 10:00-11:00
    # The floating event moves onto the dentist time (Thu 3 Dec 09:00-10:00 CET).
    server.files[FAMILY_URL] = server.files[FAMILY_URL].replace(
        b"DTSTART:20261202T100000", b"DTSTART:20261203T090000").replace(
        b"DTEND:20261202T110000", b"DTEND:20261203T100000")
    sync(engine, settings, cfg, server)
    with Session(engine) as s:
        assert s.get(Decision, "family|floating@test|").state == State.CHANGED


def test_events_of_other_source_do_not_route_to_their_own_blocked(engine, settings, cfg, server):
    server.files[RONJA_URL] = (b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//t//EN\r\nBEGIN:VEVENT\r\n"
                               b"UID:r1\r\nDTSTART:20261205T100000Z\r\nDTEND:20261205T110000Z\r\n"
                               b"SUMMARY:Ronja thing\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
    sync(engine, settings, cfg, server)
    with session_scope(engine) as s:
        decisions.share(s, settings, cfg, "ronja|r1|", by="web")
    assert [p.target_key for p in planned(engine)] == ["family-blocked"]
