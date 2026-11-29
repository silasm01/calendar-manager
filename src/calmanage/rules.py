"""Rules: decide new events automatically.

- Rules are tested by position, top first. The first enabled rule that
  matches decides: share, skip, or ask (leave it in the inbox).
- Only NEW events that nobody decided are tested. An event that already
  has a rule hit (also an undone one) is not tested again.
- Every decision is logged as a RuleHit and can be undone.
- All times in conditions are local times in the configured time zone.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlmodel import Session, col, select

from . import decisions
from .config import CalendarConfig, Settings
from .models import Decision, Event, Route, Rule, RuleHit, State, utcnow

log = logging.getLogger(__name__)

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
Action = Literal["share", "skip", "ask"]


class Conditions(BaseModel):
    """All set conditions must be true. An empty condition matches all."""

    sources: list[str] = []
    title_any: list[str] = []      # title contains any of these (case-insensitive)
    title_none: list[str] = []     # title contains none of these
    all_day: Optional[bool] = None
    recurring: Optional[bool] = None
    free: Optional[bool] = None    # True: only "free" (transparent) events; False: only busy
    weekdays: list[int] = []       # 0 = Monday ... 6 = Sunday
    start_after: Optional[str] = None   # "HH:MM", local
    end_before: Optional[str] = None    # "HH:MM", local
    min_minutes: Optional[int] = Field(default=None, ge=0, le=100_000)
    max_minutes: Optional[int] = Field(default=None, ge=0, le=100_000)

    @field_validator("title_any", "title_none")
    @classmethod
    def _words(cls, v: list[str]) -> list[str]:
        words = [w.strip() for w in v if w and w.strip()]
        if len(words) > 20:
            raise ValueError("at most 20 words")
        if any(len(w) > 100 for w in words):
            raise ValueError("a word is too long")
        return words

    @field_validator("weekdays")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        if any(d < 0 or d > 6 for d in v):
            raise ValueError("weekdays are 0 (Monday) to 6 (Sunday)")
        return sorted(set(v))

    @field_validator("start_after", "end_before")
    @classmethod
    def _hhmm(cls, v: Optional[str]) -> Optional[str]:
        if v in (None, ""):
            return None
        if not _HHMM.match(v):
            raise ValueError("use HH:MM")
        return v

    @model_validator(mode="after")
    def _range(self) -> "Conditions":
        if self.min_minutes is not None and self.max_minutes is not None and self.min_minutes > self.max_minutes:
            raise ValueError("min length is more than max length")
        return self


class RuleIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    enabled: bool = True
    conditions: Conditions = Conditions()
    action: Action = "ask"
    privacy: Optional[Literal["busy", "title", "full"]] = None
    buffer_before: Optional[int] = Field(default=None, ge=0, le=720)
    buffer_after: Optional[int] = Field(default=None, ge=0, le=720)


def conditions_of(rule: Rule) -> Conditions:
    return Conditions.model_validate(json.loads(rule.conditions or "{}"))


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def matches(c: Conditions, ev: Event, tz: ZoneInfo) -> bool:
    if c.sources and ev.source_key not in c.sources:
        return False
    title = (ev.title or "").casefold()
    if c.title_any and not any(w.casefold() in title for w in c.title_any):
        return False
    if c.title_none and any(w.casefold() in title for w in c.title_none):
        return False
    if c.all_day is not None and ev.all_day != c.all_day:
        return False
    if c.recurring is not None and ev.is_recurring != c.recurring:
        return False
    if c.free is not None and (not ev.busy) != c.free:
        return False

    if ev.all_day:
        if c.start_after or c.end_before:
            return False  # an all-day event has no time of day
        start_day = date.fromisoformat(ev.start_date) if ev.start_date else ev.start.date()
        if c.weekdays and start_day.weekday() not in c.weekdays:
            return False
        days = 1
        if ev.start_date and ev.end_date:
            days = max(1, (date.fromisoformat(ev.end_date) - date.fromisoformat(ev.start_date)).days)
        length = days * 1440
    else:
        start = ev.start.replace(tzinfo=timezone.utc).astimezone(tz)
        end = ev.end.replace(tzinfo=timezone.utc).astimezone(tz)
        if c.weekdays and start.weekday() not in c.weekdays:
            return False
        if c.start_after and start.hour * 60 + start.minute < _minutes(c.start_after):
            return False
        if c.end_before:
            if end.date() == start.date():
                end_min = end.hour * 60 + end.minute
            elif (end.date() - start.date()).days == 1 and end.hour == 0 and end.minute == 0:
                end_min = 1440  # ends at midnight
            else:
                return False  # ends on a later day
            if end_min > _minutes(c.end_before):
                return False
        length = int((ev.end - ev.start).total_seconds() // 60)

    if c.min_minutes is not None and length < c.min_minutes:
        return False
    if c.max_minutes is not None and length > c.max_minutes:
        return False
    return True


def _routed_sources(session: Session) -> set[str]:
    return set(session.exec(select(Route.source_key).where(Route.enabled == True)).all())  # noqa: E712


def _candidates(session: Session, keys: list[str] | None = None):
    """NEW, undecided, future, routed events without an earlier rule hit."""
    now = utcnow()
    routed = _routed_sources(session)
    hit_keys = set(session.exec(select(RuleHit.event_key)).all())
    q = (select(Event, Decision).join(Decision, Decision.event_key == Event.key)
         .where(Decision.state == State.NEW, col(Decision.decided_by).is_(None),
                col(Event.removed_at).is_(None), Event.end > now)
         .order_by(col(Event.start)))
    if keys is not None:
        q = q.where(col(Event.key).in_(keys))
    for ev, d in session.exec(q).all():
        if ev.source_key in routed and ev.key not in hit_keys:
            yield ev, d


def ordered_rules(session: Session) -> list[Rule]:
    return list(session.exec(select(Rule).order_by(col(Rule.position), col(Rule.id))).all())


@dataclass
class ApplyReport:
    shared: int = 0
    skipped: int = 0
    asked: int = 0


def apply_rules(session: Session, settings: Settings, cfg: CalendarConfig,
                keys: list[str] | None = None, only_rule: int | None = None) -> ApplyReport:
    rep = ApplyReport()
    rules = [(r, conditions_of(r)) for r in ordered_rules(session) if r.enabled]
    if not rules:
        return rep
    for ev, _ in list(_candidates(session, keys)):
        for rule, cond in rules:
            if not matches(cond, ev, settings.tz):
                continue
            if only_rule is not None and rule.id != only_rule:
                break  # an earlier rule decides this event; leave it for that rule
            by = f"rule:{rule.id}"
            if rule.action == "share":
                decisions.share(session, settings, cfg, ev.key, by=by, privacy=rule.privacy,
                                buffer_before=rule.buffer_before, buffer_after=rule.buffer_after)
                rep.shared += 1
            elif rule.action == "skip":
                decisions.skip(session, settings, cfg, ev.key, by=by)
                rep.skipped += 1
            else:
                rep.asked += 1
            session.add(RuleHit(rule_id=rule.id, rule_name=rule.name, event_key=ev.key,
                                event_title=ev.title, action=rule.action))
            break
    session.flush()
    if rep.shared or rep.skipped or rep.asked:
        log.info("rules: shared=%d skipped=%d asked=%d", rep.shared, rep.skipped, rep.asked)
    return rep


def preview(session: Session, cond: Conditions, tz: ZoneInfo, limit: int = 200) -> list[tuple[Event, Decision | None, bool]]:
    """Future events this condition matches. The flag says whether a rule
    would decide it now (new and undecided, no earlier hit)."""
    now = utcnow()
    routed = _routed_sources(session)
    open_keys = {ev.key for ev, _ in _candidates(session)}
    q = (select(Event, Decision).join(Decision, Decision.event_key == Event.key, isouter=True)
         .where(col(Event.removed_at).is_(None), Event.end > now).order_by(col(Event.start)))
    out = []
    for ev, d in session.exec(q).all():
        if ev.source_key in routed and matches(cond, ev, tz):
            out.append((ev, d, ev.key in open_keys))
            if len(out) >= limit:
                break
    return out


class UndoError(ValueError):
    pass


def undo(session: Session, settings: Settings, cfg: CalendarConfig, hit_id: int) -> RuleHit:
    hit = session.get(RuleHit, hit_id)
    if hit is None:
        raise UndoError("unknown log entry")
    if hit.undone_at is not None:
        raise UndoError("already undone")
    d = session.get(Decision, hit.event_key)
    # Undo only if the decision is still the rule's own.
    if d is not None and d.decided_by == f"rule:{hit.rule_id}":
        decisions.reset(session, settings, cfg, hit.event_key, by="undo")
    hit.undone_at = utcnow()
    session.add(hit)
    return hit


def save_rule(session: Session, data: RuleIn, cfg: CalendarConfig, rule: Rule | None = None) -> Rule:
    known = {s.key for s in cfg.sources}
    unknown = [s for s in data.conditions.sources if s not in known]
    if unknown:
        raise ValueError(f"unknown calendar: {', '.join(unknown)}")
    if rule is None:
        last = session.exec(select(Rule).order_by(col(Rule.position).desc())).first()
        rule = Rule(name=data.name, position=(last.position + 1) if last else 1)
    rule.name, rule.enabled, rule.action = data.name, data.enabled, data.action
    rule.conditions = data.conditions.model_dump_json()
    share = data.action == "share"
    rule.privacy = data.privacy if share else None
    rule.buffer_before = data.buffer_before if share else None
    rule.buffer_after = data.buffer_after if share else None
    rule.updated_at = utcnow()
    session.add(rule)
    session.flush()
    return rule


def move_rule(session: Session, rule_id: int, direction: Literal["up", "down"]) -> None:
    rules = ordered_rules(session)
    idx = next((i for i, r in enumerate(rules) if r.id == rule_id), None)
    if idx is None:
        raise KeyError(rule_id)
    j = idx - 1 if direction == "up" else idx + 1
    if 0 <= j < len(rules):
        rules[idx], rules[j] = rules[j], rules[idx]
    for pos, r in enumerate(rules, start=1):
        if r.position != pos:
            r.position = pos
            session.add(r)


def describe(c: Conditions, source_names: dict[str, str]) -> str:
    """Short text for the rules list, for example 'Family · all-day · title has "vagt"'."""
    parts = []
    if c.sources:
        parts.append(" or ".join(source_names.get(s, s) for s in c.sources))
    if c.title_any:
        parts.append("title has " + " or ".join(f'"{w}"' for w in c.title_any))
    if c.title_none:
        parts.append("title without " + " or ".join(f'"{w}"' for w in c.title_none))
    if c.all_day is not None:
        parts.append("all-day" if c.all_day else "not all-day")
    if c.recurring is not None:
        parts.append("repeats" if c.recurring else "single")
    if c.free is not None:
        parts.append("marked free" if c.free else "marked busy")
    if c.weekdays:
        names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        parts.append(", ".join(names[d] for d in c.weekdays))
    if c.start_after:
        parts.append(f"starts {c.start_after} or later")
    if c.end_before:
        parts.append(f"ends {c.end_before} or earlier")
    if c.min_minutes is not None:
        parts.append(f"at least {c.min_minutes} min")
    if c.max_minutes is not None:
        parts.append(f"at most {c.max_minutes} min")
    return " · ".join(parts) or "every new event"
