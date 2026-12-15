"""Modules: optional features that you turn on or off (Settings → Modules).

The core is sources, targets, routes, the inbox, rules and push. Everything
else is a module. A module that is off has no menu item, its API answers
404, its jobs do nothing, and the source kinds it gives are not synced.

To add a module: subclass Module in a new file in this package, decorate it
with @register, and import the file at the end of this file. A module can
give:
  - nav:      menu items for the web UI (the page itself is in the frontend)
  - fields:   simple settings, shown as a form in Settings → Modules
  - router(): API endpoints under /api/m/<key>/...
  - jobs():   background jobs
  - after_sync(): a hook that runs after each sync
  - source kinds: a SourcePlugin with module = "<key>"
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

from sqlmodel import Session

from ..fields import FieldSpec, OptionError, clean
from ..models import Module as ModuleRow, utcnow

if TYPE_CHECKING:
    from fastapi import APIRouter
    from ..context import Ctx

log = logging.getLogger(__name__)


@dataclass
class Job:
    id: str
    func: Callable[[], Any]
    trigger: str = "interval"          # APScheduler trigger
    args: dict = field(default_factory=dict)   # for example {"minutes": 10} or {"hour": 3}


class Module:
    key: str = ""
    name: str = ""
    description: str = ""
    nav: list[dict] = []
    fields: list[FieldSpec] = []
    default_enabled: bool = False
    trial: bool = False                # shown as "trial" in the app

    def router(self, ctx: "Ctx") -> "APIRouter | None":
        return None

    def jobs(self, ctx: "Ctx") -> list[Job]:
        return []

    def after_sync(self, ctx: "Ctx", session: Session) -> None:
        pass

    def problems(self, ctx: "Ctx", session: Session, now) -> list:
        """Problems to show and push (calmanage.problems.Problem)."""
        return []

    def describe(self, session: Session) -> dict:
        return {"key": self.key, "name": self.name, "description": self.description,
                "enabled": is_enabled(session, self.key), "nav": self.nav, "trial": self.trial,
                "fields": [f.describe() for f in self.fields], "settings": get_settings(session, self.key)}


_MODULES: dict[str, Module] = {}


def register(cls: type[Module]) -> type[Module]:
    _MODULES[cls.key] = cls()
    return cls


def all_modules() -> list[Module]:
    return list(_MODULES.values())


def get(key: str) -> Module:
    try:
        return _MODULES[key]
    except KeyError:
        raise KeyError(f"unknown module {key!r}") from None


def _row(session: Session, key: str) -> ModuleRow | None:
    return session.get(ModuleRow, key)


def is_enabled(session: Session, key: str) -> bool:
    row = _row(session, key)
    if row is None:
        mod = _MODULES.get(key)
        return bool(mod and mod.default_enabled)
    return row.enabled


def get_settings(session: Session, key: str) -> dict:
    mod = _MODULES.get(key)
    defaults = {f.name: f.default for f in (mod.fields if mod else []) if f.default is not None}
    row = _row(session, key)
    stored = json.loads(row.settings) if row else {}
    return {**defaults, **stored}


def save(session: Session, key: str, *, enabled: bool | None = None, settings: dict | None = None,
         raw: bool = False) -> None:
    """Turn a module on/off and store its settings. raw=True stores settings as given
    (for modules that check their own settings)."""
    mod = get(key)
    row = _row(session, key) or ModuleRow(key=key, enabled=mod.default_enabled)
    if enabled is not None:
        row.enabled = enabled
    if settings is not None:
        if not raw:
            try:
                cleaned = clean(mod.fields, settings)
            except OptionError as exc:
                raise ValueError(str(exc)) from None
            # keep what the module stores itself (keys that are not fields)
            settings = {**json.loads(row.settings or "{}"), **cleaned}
        row.settings = json.dumps(settings, sort_keys=True)
    row.updated_at = utcnow()
    session.add(row)


def kind_enabled(session: Session, module_key: str | None) -> bool:
    """A source or target kind from a module works only while the module is on."""
    return module_key is None or is_enabled(session, module_key)


def run_after_sync(ctx: "Ctx") -> None:
    from ..db import session_scope
    for mod in all_modules():
        try:
            with session_scope(ctx.engine) as s:
                if is_enabled(s, mod.key):
                    mod.after_sync(ctx, s)
        except Exception:  # noqa: BLE001 - a module never stops the sync
            log.exception("module %s: after_sync failed", mod.key)


# built-in modules
from . import samesystem, hours, suggestions, busy, holidays, hass, feeds, stats, overblik  # noqa: E402,F401
