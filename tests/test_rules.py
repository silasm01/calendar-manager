from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError
from sqlmodel import Session, select

from calmanage import decisions, rules
from calmanage.db import session_scope
from calmanage.models import Copy, Decision, Event, PlannedWrite, RuleHit, State
from calmanage.rules import Conditions, RuleIn
from calmanage.sync import sync_all

from .conftest import FAMILY_URL, NOW

TZ = ZoneInfo("Europe/Copenhagen")
DENTIST = "family|dentist@test|"
BIRTHDAY = "family|birthday@test|"
FREE = "family|free@test|"
CLIMB_1 = "family|climbing@test|20261201T180000Z"


def ev(**kw) -> Event:
    base = dict(key="s|u|", source_key="family", uid="u", start=datetime(2026, 12, 3, 8, 0),
                end=datetime(2026, 12, 3, 9, 0), title="Dentist appointment", content_hash="h")
    base.update(kw)
    return Event(**base)


def m(event, **cond):
    return rules.matches(Conditions(**cond), event, TZ)


# ---------- matching ----------

def test_empty_conditions_match_everything():
    assert m(ev())


def test_title_words_ignore_case():
    assert m(ev(), title_any=["DENTIST"])
    assert not m(ev(), title_any=["yoga", "vagt"])
    assert not m(ev(), title_none=["appointment"])
    assert m(ev(title="Aftenvagt"), title_any=["vagt"])


def test_source_all_day_recurring_free():
    assert not m(ev(), sources=["ronja"])
    assert m(ev(), sources=["ronja", "family"])
    assert not m(ev(), all_day=True)
    assert m(ev(all_day=True, start_date="2026-12-06", end_date="2026-12-07"), all_day=True)
    assert not m(ev(), recurring=True)
    assert m(ev(busy=False), free=True)
    assert not m(ev(busy=True), free=True)


def test_weekday_and_time_use_local_time():
    # 08:00Z = 09:00 Copenhagen, Thursday
    assert m(ev(), weekdays=[3])
    assert not m(ev(), weekdays=[5, 6])
    assert m(ev(), start_after="09:00")
    assert not m(ev(), start_after="09:01")
    assert m(ev(), end_before="10:00")
    assert not m(ev(), end_before="09:59")
    # Late evening event: 22:00-23:59 local is still Thursday
    late = ev(start=datetime(2026, 12, 3, 21, 0), end=datetime(2026, 12, 3, 23, 0))  # 22:00-00:00 local
    assert m(late, weekdays=[3], end_before="23:59") is False  # ends at midnight = 24:00
    assert m(late, weekdays=[3])


def test_all_day_events_never_match_time_conditions():
    day = ev(all_day=True, start_date="2026-12-06", end_date="2026-12-07")
    assert not m(day, start_after="00:00")
    assert m(day, weekdays=[6])  # Sunday


def test_length():
    assert m(ev(), min_minutes=60, max_minutes=60)
    assert not m(ev(), min_minutes=61)
    assert not m(ev(), max_minutes=59)


def test_bad_conditions_are_refused():
    for bad in ({"start_after": "25:00"}, {"weekdays": [7]}, {"min_minutes": 10, "max_minutes": 5},
                {"title_any": ["x" * 101]}):
        with pytest.raises(ValidationError):
            Conditions(**bad)


# ---------- applying ----------

def sync(engine, settings, cfg, server):
    return sync_all(engine, settings, cfg, client_factory=server.client, now=NOW)


def add_rule(engine, cfg, **kw):
    with session_scope(engine) as s:
        r = rules.save_rule(s, RuleIn(**kw), cfg)
        return r.id


def state(engine, key):
    with Session(engine) as s:
        d = s.get(Decision, key)
        return d.state, d.decided_by


def test_first_matching_rule_wins_after_sync(engine, settings, cfg, server):
    exc = add_rule(engine, cfg, name="Birthdays: ask", conditions={"title_any": ["birthday"]}, action="ask")
    skip = add_rule(engine, cfg, name="All-day: skip", conditions={"all_day": True}, action="skip")
    share = add_rule(engine, cfg, name="Dentist: busy", conditions={"title_any": ["dentist"]},
                     action="share", privacy="busy", buffer_before=15, buffer_after=15)
    sync(engine, settings, cfg, server)
    assert state(engine, BIRTHDAY) == (State.NEW, None)              # "ask" rule stopped the skip rule
    assert state(engine, DENTIST) == (State.SHARED, f"rule:{share}")
    with Session(engine) as s:
        pw = s.exec(select(PlannedWrite)).one()
        assert pw.mode == "dry-run" and "DTSTART:20261203T074500Z" in pw.payload
        hits = {h.event_key: h.rule_id for h in s.exec(select(RuleHit)).all()}
    assert hits == {BIRTHDAY: exc, DENTIST: share}
    assert skip not in hits.values()


def test_rules_never_touch_manual_decisions(engine, settings, cfg, server):
    sync(engine, settings, cfg, server)
    with session_scope(engine) as s:
        decisions.skip(s, settings, cfg, DENTIST, by="web")
    add_rule(engine, cfg, name="Share all", conditions={}, action="share")
    with session_scope(engine) as s:
        rules.apply_rules(s, settings, cfg)
    assert state(engine, DENTIST) == (State.SKIPPED, "web")


def test_disabled_rule_does_nothing(engine, settings, cfg, server):
    add_rule(engine, cfg, name="Off", enabled=False, conditions={}, action="skip")
    sync(engine, settings, cfg, server)
    assert state(engine, DENTIST) == (State.NEW, None)


def test_new_occurrence_of_series_is_decided_by_rule(engine, settings, cfg, server):
    add_rule(engine, cfg, name="Climbing", conditions={"title_any": ["climbing"]}, action="share")
    sync(engine, settings, cfg, server)
    with Session(engine) as s:
        climbs = s.exec(select(Decision).where(Decision.event_key.like("family|climbing@test|%"))).all()
    assert len(climbs) == 5 and all(d.state == State.SHARED for d in climbs)


def test_undo_puts_event_back_and_deletes_copy(engine, settings, cfg, server):
    rid = add_rule(engine, cfg, name="Dentist", conditions={"title_any": ["dentist"]}, action="share")
    sync(engine, settings, cfg, server)
    with Session(engine) as s:
        hit = s.exec(select(RuleHit).where(RuleHit.rule_id == rid)).one()
    with session_scope(engine) as s:
        rules.undo(s, settings, cfg, hit.id)
    assert state(engine, DENTIST) == (State.NEW, "undo")
    with Session(engine) as s:
        assert s.exec(select(Copy)).all() == []
        assert [p.op for p in s.exec(select(PlannedWrite).where(PlannedWrite.status == "planned")).all()] == ["delete"]
    # The rule does not decide the same event again.
    sync(engine, settings, cfg, server)
    assert state(engine, DENTIST) == (State.NEW, "undo")
    with session_scope(engine) as s, pytest.raises(rules.UndoError):
        rules.undo(s, settings, cfg, hit.id)


def test_undo_after_manual_change_keeps_manual_decision(engine, settings, cfg, server):
    rid = add_rule(engine, cfg, name="Dentist", conditions={"title_any": ["dentist"]}, action="share")
    sync(engine, settings, cfg, server)
    with session_scope(engine) as s:
        decisions.skip(s, settings, cfg, DENTIST, by="web")
    with Session(engine) as s:
        hit = s.exec(select(RuleHit).where(RuleHit.rule_id == rid)).one()
    with session_scope(engine) as s:
        rules.undo(s, settings, cfg, hit.id)
    assert state(engine, DENTIST) == (State.SKIPPED, "web")


def test_preview_shows_matches_and_which_are_open(engine, settings, cfg, server):
    sync(engine, settings, cfg, server)
    with session_scope(engine) as s:
        decisions.skip(s, settings, cfg, CLIMB_1, by="web")
    with Session(engine) as s:
        found = rules.preview(s, Conditions(title_any=["climbing"]), TZ)
    assert len(found) == 5
    open_flags = {e.key: flag for e, _, flag in found}
    assert open_flags[CLIMB_1] is False and sum(open_flags.values()) == 4


def test_apply_to_existing_inbox_only_for_one_rule(engine, settings, cfg, server):
    sync(engine, settings, cfg, server)                         # no rules yet: all in inbox
    first = add_rule(engine, cfg, name="Ask birthdays", conditions={"title_any": ["birthday"]}, action="ask")
    second = add_rule(engine, cfg, name="Skip all-day", conditions={"all_day": True}, action="skip")
    with session_scope(engine) as s:
        rules.apply_rules(s, settings, cfg, only_rule=second)
    # The birthday matches the earlier "ask" rule, so the new rule leaves it alone.
    assert state(engine, BIRTHDAY) == (State.NEW, None)
    with Session(engine) as s:
        assert s.exec(select(RuleHit)).all() == []


def test_free_events_rule(engine, settings, cfg, server):
    add_rule(engine, cfg, name="Free: skip", conditions={"free": True}, action="skip")
    sync(engine, settings, cfg, server)
    assert state(engine, FREE)[0] == State.SKIPPED
    assert state(engine, DENTIST)[0] == State.NEW


def test_move_and_unknown_source(engine, settings, cfg, server):
    a = add_rule(engine, cfg, name="A", action="ask")
    b = add_rule(engine, cfg, name="B", action="ask")
    with session_scope(engine) as s:
        rules.move_rule(s, b, "up")
    with Session(engine) as s:
        assert [r.id for r in rules.ordered_rules(s)] == [b, a]
    with session_scope(engine) as s, pytest.raises(ValueError):
        rules.save_rule(s, RuleIn(name="X", conditions={"sources": ["nope"]}), cfg)


def test_removed_series_dates_are_not_candidates(engine, settings, cfg, server):
    sync(engine, settings, cfg, server)
    server.files[FAMILY_URL] = server.files[FAMILY_URL].replace(b"COUNT=10", b"COUNT=5")
    sync(engine, settings, cfg, server)
    add_rule(engine, cfg, name="Climb", conditions={"title_any": ["climbing"]}, action="skip")
    with session_scope(engine) as s:
        rep = rules.apply_rules(s, settings, cfg)
    # 1 Dec is left (COUNT=5 ends then), plus the moved 15 Dec date, which the
    # feed still lists as its own VEVENT.
    assert rep.skipped == 2
