"""Sources and targets in the database.

The database is the truth. config.yaml only fills it: a source or target
that the database does not have yet is copied from config.yaml, and so is
one that has no options yet (an older version kept them only in
config.yaml). After that you change them in the app (Settings → Calendars).

The running app holds a CalendarConfig built from the database. After a
change, `refresh` builds it again in place, so code that holds it sees the
change at once.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from pydantic import ValidationError
from sqlmodel import Session, select

from . import fields as F
from . import secretbox
from .config import CalendarConfig, Settings, SourceConfig, TargetConfig
from .models import Copy, Decision, Event, PushNotice, Route, RuleHit, Source, SyncRun, Target, User

log = logging.getLogger(__name__)


class StoreError(ValueError):
    pass


def _source_fields(kind: str) -> list[F.FieldSpec]:
    from .sources import source_class
    try:
        return list(source_class(kind).fields)
    except ValueError:
        return []


def _target_fields(kind: str) -> list[F.FieldSpec]:
    from .targets import writer_class
    try:
        return list(writer_class(kind).fields)
    except ValueError:
        return []


def _store_options(row: Source | Target, specs: list[F.FieldSpec], options: dict,
                   settings: Settings | None) -> None:
    plain, secret = F.split(specs, options) if specs else (dict(options), {})
    if secret and settings is None:  # only in tests without settings: keep them as plain JSON
        plain, secret = {**plain, **secret}, {}
    row.settings = json.dumps(plain, sort_keys=True)
    row.secrets = secretbox.seal(settings, secret) if secret else ""


def load_options(row: Source | Target, settings: Settings | None) -> dict:
    plain = json.loads(row.settings or "{}")
    secret: dict = {}
    if row.secrets:
        if settings is None:
            raise secretbox.SecretError("no settings to read secrets")
        secret = secretbox.unseal(settings, row.secrets)
    return {**plain, **secret}


def _has_options(row: Source | Target) -> bool:
    return (row.settings or "{}") != "{}" or bool(row.secrets)


# ---------- seeding from config.yaml ----------

def seed_from_config(session: Session, cfg: CalendarConfig, settings: Settings | None = None) -> None:
    if session.exec(select(User)).first() is None:
        session.add(User(name="owner"))

    for s in cfg.sources:
        row = session.get(Source, s.key)
        if row is not None and _has_options(row):
            continue  # the database wins
        row = row or Source(key=s.key, name=s.name, kind=s.kind, color=s.color)
        row.name, row.kind, row.color, row.enabled, row.protect = s.name, s.kind, s.color, s.enabled, s.protect
        _store_options(row, _source_fields(s.kind), s.options, settings)
        session.add(row)

    for t in cfg.targets:
        row = session.get(Target, t.key)
        if row is not None and _has_options(row):
            continue
        row = row or Target(key=t.key, name=t.name, kind=t.kind)
        row.name, row.kind, row.allow_writes = t.name, t.kind, t.allow_writes
        _store_options(row, _target_fields(t.kind), t.options, settings)
        session.add(row)

    session.flush()
    # Routes in config.yaml are only the starting point too.
    existing = {(r.source_key, r.target_key) for r in session.exec(select(Route)).all()}
    have_s = {k for k in session.exec(select(Source.key)).all()}
    have_t = {k for k in session.exec(select(Target.key)).all()}
    for r in cfg.routes:
        if (r.source, r.target) in existing or r.source not in have_s or r.target not in have_t:
            continue
        session.add(Route(source_key=r.source, target_key=r.target, enabled=r.enabled, mode=r.mode,
                          default_privacy=r.default_privacy, buffer_before=r.buffer_before,
                          buffer_after=r.buffer_after))


# ---------- the running configuration ----------

def _build(model, **data):
    try:
        return model.model_validate(data)
    except ValidationError:
        # Incomplete options (for example a target with no calendar ID yet):
        # keep it, so it shows in the app; using it gives a clear error.
        return model.model_construct(**{k: v for k, v in data.items()})


def config_from_db(session: Session, settings: Settings | None) -> CalendarConfig:
    sources, targets = [], []
    for row in session.exec(select(Source).order_by(Source.key)).all():
        try:
            opts = load_options(row, settings)
        except secretbox.SecretError as exc:
            log.warning("source %s: %s", row.key, exc)
            opts = json.loads(row.settings or "{}")
        sources.append(_build(SourceConfig, key=row.key, name=row.name, kind=row.kind, color=row.color,
                              enabled=row.enabled, protect=row.protect, options=opts))
    for row in session.exec(select(Target).order_by(Target.key)).all():
        try:
            opts = load_options(row, settings)
        except secretbox.SecretError as exc:
            log.warning("target %s: %s", row.key, exc)
            opts = json.loads(row.settings or "{}")
        targets.append(_build(TargetConfig, key=row.key, name=row.name, kind=row.kind,
                              allow_writes=row.allow_writes, options=opts))
    return CalendarConfig.model_construct(sources=sources, targets=targets, routes=[])


def refresh(cfg: CalendarConfig, engine, settings: Settings | None) -> CalendarConfig:
    with Session(engine) as s:
        new = config_from_db(s, settings)
    cfg.sources = new.sources
    cfg.targets = new.targets
    return cfg


# ---------- changes from the app ----------

def _merge_options(specs: list[F.FieldSpec], old: dict, given: dict) -> dict:
    """A secret that the UI sends back as {"set": true} keeps its stored value.
    A field that is left out keeps its stored value too."""
    merged = {}
    for f in specs:
        if f.name not in given:
            if f.name in old:
                merged[f.name] = old[f.name]
            continue
        v = given.get(f.name)
        if f.secret and (v is None or isinstance(v, dict)):
            if f.name in old:
                merged[f.name] = old[f.name]
            continue
        if isinstance(v, dict):
            continue
        merged[f.name] = v
    return F.clean(specs, merged)


def describe_source(row: Source, settings: Settings | None) -> dict:
    specs = _source_fields(row.kind)
    plain = json.loads(row.settings or "{}")
    error = ""
    try:
        secret = secretbox.unseal(settings, row.secrets) if (row.secrets and settings) else {}
    except secretbox.SecretError as exc:
        secret, error = {}, str(exc)
    return {"key": row.key, "name": row.name, "kind": row.kind, "color": row.color, "enabled": row.enabled,
            "protect": row.protect, "options": F.masked(specs, plain, secret), "error": error}


def describe_target(row: Target, settings: Settings | None) -> dict:
    specs = _target_fields(row.kind)
    plain = json.loads(row.settings or "{}")
    error = ""
    try:
        secret = secretbox.unseal(settings, row.secrets) if (row.secrets and settings) else {}
    except secretbox.SecretError as exc:
        secret, error = {}, str(exc)
    return {"key": row.key, "name": row.name, "kind": row.kind, "allow_writes": row.allow_writes,
            "options": F.masked(specs, plain, secret), "error": error}


def _check_key(session: Session, model, key: str) -> None:
    import re
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", key or ""):
        raise StoreError("the key must be 1–40 characters: a–z, 0–9, - or _")
    if session.get(model, key) is not None:
        raise StoreError(f"{key!r} is already used")


def save_source(session: Session, settings: Settings, data: dict[str, Any], key: str | None = None) -> Source:
    from .sources import source_class
    if key is None:
        key = str(data.get("key", "")).strip()
        _check_key(session, Source, key)
        kind = str(data.get("kind", ""))
        row = Source(key=key, name="", kind=kind, color="#5C616A")
    else:
        row = session.get(Source, key)
        if row is None:
            raise StoreError("unknown source")
        kind = str(data.get("kind") or row.kind)
    try:
        specs = list(source_class(kind).fields)
    except ValueError as exc:
        raise StoreError(str(exc)) from None
    name = str(data.get("name", row.name)).strip()
    if not name:
        raise StoreError("a name is required")
    same_kind = kind == row.kind
    old = load_options(row, settings) if same_kind and _has_options(row) else {}
    try:
        options = _merge_options(specs, old, dict(data.get("options") or {}))
    except F.OptionError as exc:
        raise StoreError(str(exc)) from None
    row.kind = kind
    row.name = name[:80]
    row.color = str(data.get("color", row.color))[:20]
    row.enabled = bool(data.get("enabled", row.enabled))
    row.protect = bool(data.get("protect", row.protect))
    _store_options(row, specs, options, settings)
    session.add(row)
    return row


def save_target(session: Session, settings: Settings, data: dict[str, Any], key: str | None = None) -> Target:
    from .targets import writer_class
    if key is None:
        key = str(data.get("key", "")).strip()
        _check_key(session, Target, key)
        kind = str(data.get("kind", ""))
        row = Target(key=key, name="", kind=kind)
    else:
        row = session.get(Target, key)
        if row is None:
            raise StoreError("unknown target")
        kind = str(data.get("kind") or row.kind)
    try:
        specs = list(writer_class(kind).fields)
    except ValueError as exc:
        raise StoreError(str(exc)) from None
    name = str(data.get("name", row.name)).strip()
    if not name:
        raise StoreError("a name is required")
    same_kind = kind == row.kind
    old = load_options(row, settings) if same_kind and _has_options(row) else {}
    try:
        options = _merge_options(specs, old, dict(data.get("options") or {}))
    except F.OptionError as exc:
        raise StoreError(str(exc)) from None
    options = writer_class(kind).prepare_options(options)
    row.kind = kind
    row.name = name[:80]
    row.allow_writes = bool(data.get("allow_writes", row.allow_writes))
    _store_options(row, specs, options, settings)
    session.add(row)
    return row


def remove_source_copies(session: Session, settings: Settings, cfg: CalendarConfig, key: str) -> int:
    """Plan the delete of every copy made from this source. Step 1 of deleting it."""
    from .decisions import _delete_all_copies
    n = 0
    for ev in session.exec(select(Event).where(Event.source_key == key)).all():
        n += _delete_all_copies(session, settings, cfg, ev)
    return n


def drop_source(session: Session, key: str) -> None:
    """Step 2: remove the source, its events, decisions and routes."""
    keys = list(session.exec(select(Event.key).where(Event.source_key == key)).all())
    for model, col_ in ((Decision, Decision.event_key), (Copy, Copy.event_key),
                        (PushNotice, PushNotice.event_key), (RuleHit, RuleHit.event_key)):
        if keys:
            for row in session.exec(select(model).where(col_.in_(keys))).all():  # type: ignore[attr-defined]
                session.delete(row)
    session.flush()
    for model, where in ((Event, Event.source_key == key), (Route, Route.source_key == key),
                         (SyncRun, SyncRun.source_key == key)):
        for row in session.exec(select(model).where(where)).all():
            session.delete(row)
    session.flush()
    row = session.get(Source, key)
    if row:
        session.delete(row)


def remove_target_copies(session: Session, settings: Settings, cfg: CalendarConfig, key: str) -> int:
    """Plan the delete of every copy in this target. Step 1 of deleting it."""
    from .targets import plan_delete
    try:
        target = cfg.target(key)
    except KeyError:
        return 0
    n = 0
    for c in session.exec(select(Copy).where(Copy.target_key == key)).all():
        plan_delete(session, settings, target, event_key=c.event_key, copy_uid=c.copy_uid,
                    summary="delete copy (target removed)")
        session.delete(c)
        n += 1
    return n


def drop_target(session: Session, key: str) -> None:
    for row in session.exec(select(Copy).where(Copy.target_key == key)).all():
        session.delete(row)
    for row in session.exec(select(Route).where(Route.target_key == key)).all():
        session.delete(row)
    session.flush()
    row = session.get(Target, key)
    if row:
        session.delete(row)
