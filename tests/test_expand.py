from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from calmanage.expand import expand_calendar

from .conftest import FIXTURES, NOW

TZ = ZoneInfo("Europe/Copenhagen")


def occs():
    return expand_calendar((FIXTURES / "family.ics").read_bytes(), source_key="family",
                           window_start=NOW, window_end=NOW + timedelta(days=90), tz=TZ)


def by_uid(uid):
    return [o for o in occs() if o.uid == uid]


def test_recurring_series_is_expanded_even_when_first_date_is_past():
    climbing = by_uid("climbing@test")
    # COUNT=10 from 3 Nov: 3,10,17,24 Nov (past), 1,8,15,22,29 Dec, 5 Jan.
    # 8 Dec is an EXDATE, so 5 remain in the window.
    starts = [o.start.astimezone(TZ).strftime("%m-%d %H:%M") for o in climbing]
    assert starts == ["12-01 19:00", "12-15 20:00", "12-22 19:00", "12-29 19:00", "01-05 19:00"]
    assert all(o.is_recurring for o in climbing)


def test_moved_occurrence_keeps_its_key():
    moved = [o for o in by_uid("climbing@test") if o.title == "Climbing (late)"][0]
    # The key uses the ORIGINAL start (19:00 local = 18:00Z), not the new one.
    assert moved.recurrence_id == "20261215T180000Z"
    assert moved.key == "family|climbing@test|20261215T180000Z"


def test_occurrences_have_unique_keys():
    keys = [o.key for o in occs()]
    assert len(keys) == len(set(keys))


def test_all_day_stays_all_day_with_local_midnight():
    (b,) = by_uid("birthday@test")
    assert b.all_day
    assert (b.start_date, b.end_date) == ("2026-12-06", "2026-12-07")
    assert b.start == datetime(2026, 12, 5, 23, 0, tzinfo=timezone.utc)  # 00:00 CET
    assert b.end == datetime(2026, 12, 6, 23, 0, tzinfo=timezone.utc)
    assert b.recurrence_id == "" and not b.is_recurring


def test_event_in_progress_is_kept():
    (o,) = by_uid("ongoing@test")
    assert o.start < NOW < o.end


def test_past_and_cancelled_events_are_left_out():
    assert by_uid("past@test") == []
    assert by_uid("cancelled@test") == []


def test_floating_time_uses_configured_zone():
    (o,) = by_uid("floating@test")
    assert o.start == datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)


def test_transparent_event_is_marked_free():
    (o,) = by_uid("free@test")
    assert o.busy is False
    (d,) = by_uid("dentist@test")
    assert d.busy is True and d.location == "Clinic"


def test_hash_changes_with_content_only():
    a = by_uid("dentist@test")[0]
    b = by_uid("dentist@test")[0]
    assert a.content_hash == b.content_hash
    data = (FIXTURES / "family.ics").read_bytes().replace(b"T094500", b"T100000")
    moved = [o for o in expand_calendar(data, source_key="family", window_start=NOW,
                                        window_end=NOW + timedelta(days=90), tz=TZ)
             if o.uid == "dentist@test"][0]
    assert moved.content_hash != a.content_hash
