"""Database tables.

All datetimes are stored as naive UTC (SQLite has no time zones).
All-day events also keep their calendar dates (start_date/end_date, ISO),
so they can be written back as real all-day events later.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from sqlalchemy import DateTime
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def ts(**kw):
    """A naive-UTC datetime column (plain SQL DATETIME)."""
    return Field(sa_type=DateTime, **kw)


class State(str, Enum):
    NEW = "new"            # seen, no decision
    SHARED = "shared"      # copy exists (or is planned) in the targets
    SKIPPED = "skipped"    # you said no
    CHANGED = "changed"    # shared, but the source changed since
    REMOVED = "removed"    # deleted at the source


class User(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    password_hash: Optional[str] = None
    created_at: datetime = ts(default_factory=utcnow)


class AppMeta(SQLModel, table=True):
    """Small key/value store (for example the cookie signing key)."""

    key: str = Field(primary_key=True)
    value: str


class Source(SQLModel, table=True):
    key: str = Field(primary_key=True)
    name: str
    kind: str
    color: str
    enabled: bool = True
    protect: bool = False   # its events block auto-updates (for example work shifts)
    settings: str = "{}"    # JSON: the plugin options that are not secret
    secrets: str = ""       # encrypted JSON: the secret options (see calmanage.secretbox)


class Target(SQLModel, table=True):
    key: str = Field(primary_key=True)
    name: str
    kind: str
    allow_writes: bool = False
    settings: str = "{}"
    secrets: str = ""


class Module(SQLModel, table=True):
    """An optional feature. Off: no menu item, no jobs, its source kinds pause."""

    key: str = Field(primary_key=True)
    enabled: bool = False
    settings: str = "{}"    # JSON, the module's own settings
    updated_at: datetime = ts(default_factory=utcnow)


class Route(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    source_key: str = Field(foreign_key="source.key", index=True)
    target_key: str = Field(foreign_key="target.key", index=True)
    enabled: bool = True
    mode: str = "ask"                    # ask: you decide per event; always: every event, no decision
    default_privacy: str = "busy"
    buffer_before: int = 0
    buffer_after: int = 0


class Event(SQLModel, table=True):
    """One occurrence of a calendar event.

    key = "<source>|<uid>|<recurrence_id>". recurrence_id is empty for
    single events and the original start for occurrences of a series, so a
    moved occurrence keeps its key.
    """

    key: str = Field(primary_key=True)
    source_key: str = Field(foreign_key="source.key", index=True)
    uid: str = Field(index=True)
    recurrence_id: str = ""
    is_recurring: bool = False

    start: datetime = ts(index=True)  # UTC
    end: datetime = ts()                 # UTC
    all_day: bool = False
    start_date: Optional[str] = None     # all-day only, ISO date
    end_date: Optional[str] = None       # all-day only, exclusive

    title: str = ""
    description: str = ""
    location: str = ""
    busy: bool = True                    # TRANSP != TRANSPARENT

    content_hash: str
    first_seen: datetime = ts(default_factory=utcnow)
    last_seen: datetime = ts(default_factory=utcnow)
    removed_at: Optional[datetime] = ts(default=None)


class Decision(SQLModel, table=True):
    event_key: str = Field(primary_key=True, foreign_key="event.key")
    state: State = Field(default=State.NEW, index=True)
    privacy: Optional[str] = None        # None = route default
    buffer_before: Optional[int] = None  # None = route default
    buffer_after: Optional[int] = None
    shared_hash: Optional[str] = None    # content hash of the copy that was shared
    state_before_removal: Optional[State] = None
    decided_at: Optional[datetime] = ts(default=None)
    decided_by: Optional[str] = None     # web | push | rule:<id> | auto-update | undo
    conflict: Optional[str] = None       # why an auto-update did not happen
    snoozed_until: Optional[datetime] = ts(default=None)  # "decide later": hidden until then (UTC)
    note: str = ""
    updated_at: datetime = ts(default_factory=utcnow)


class SyncRun(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    source_key: str = Field(index=True)
    started_at: datetime = ts(default_factory=utcnow)
    finished_at: Optional[datetime] = ts(default=None)
    ok: bool = False
    error: str = ""
    seen: int = 0
    new: int = 0
    changed: int = 0
    removed: int = 0


class Copy(SQLModel, table=True):
    """The copy of one event in one target calendar (planned or sent)."""

    event_key: str = Field(primary_key=True)
    target_key: str = Field(primary_key=True)
    copy_uid: str = Field(index=True)
    render_hash: str                     # hash of the rendered copy
    updated_at: datetime = ts(default_factory=utcnow)


class PlannedWrite(SQLModel, table=True):
    """A write to a target calendar. In dry-run mode this is all that happens."""

    id: Optional[int] = Field(default=None, primary_key=True)
    created_at: datetime = ts(default_factory=utcnow)
    target_key: str = Field(index=True)
    event_key: str = Field(index=True)
    copy_uid: str = ""
    op: str                              # put | delete
    summary: str = ""
    payload: str = ""                    # the iCalendar text a PUT would send
    mode: str = "dry-run"                # dry-run | live
    status: str = Field(default="planned", index=True)  # planned | sent | failed | superseded
    error: str = ""
    sent_at: Optional[datetime] = ts(default=None)


class Rule(SQLModel, table=True):
    """A rule decides new events. Rules are tested by position; the first match wins."""

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    enabled: bool = True
    position: int = Field(default=0, index=True)
    conditions: str = "{}"               # JSON, see calmanage.rules.Conditions
    action: str = "ask"                  # share | skip | ask
    privacy: Optional[str] = None        # share only; None = route default
    buffer_before: Optional[int] = None
    buffer_after: Optional[int] = None
    created_at: datetime = ts(default_factory=utcnow)
    updated_at: datetime = ts(default_factory=utcnow)


class RuleHit(SQLModel, table=True):
    """Log of rule decisions. An event with a hit is not tested again."""

    id: Optional[int] = Field(default=None, primary_key=True)
    rule_id: Optional[int] = Field(default=None, index=True)
    rule_name: str = ""
    event_key: str = Field(index=True)
    event_title: str = ""
    action: str
    created_at: datetime = ts(default_factory=utcnow)
    undone_at: Optional[datetime] = ts(default=None)


class PushSubscription(SQLModel, table=True):
    """One browser or phone that gets push notifications."""

    id: Optional[int] = Field(default=None, primary_key=True)
    endpoint: str = Field(unique=True)
    p256dh: str
    auth: str
    label: str = ""                      # for example "Chrome on Android"
    created_at: datetime = ts(default_factory=utcnow)
    last_ok_at: Optional[datetime] = ts(default=None)
    failures: int = 0


class PushNotice(SQLModel, table=True):
    """Something we told (or will tell) you about. `dedupe` stops repeats."""

    id: Optional[int] = Field(default=None, primary_key=True)
    dedupe: str = Field(unique=True)     # for example "new|<event key>"
    kind: str                            # new | changed | sync-failed | summary | test
    event_key: Optional[str] = Field(default=None, index=True)
    title: str = ""
    body: str = ""
    created_at: datetime = ts(default_factory=utcnow)
    held: bool = False                   # waits for the end of quiet hours
    sent_at: Optional[datetime] = ts(default=None)


class FeedItem(SQLModel, table=True):
    """One event in an iCal feed target (module "feeds")."""

    target_key: str = Field(primary_key=True)
    uid: str = Field(primary_key=True)
    vevent: str                        # the VEVENT block, as rendered for the target
    updated_at: datetime = ts(default_factory=utcnow)
