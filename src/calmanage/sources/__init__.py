"""Source plugins.

A source plugin turns one configured source into occurrences. To add a new
kind (CalDAV, a scraper), subclass SourcePlugin and register it with
@register("kind").
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from ..config import Settings, SourceConfig
from ..expand import Occurrence
from ..fields import FieldSpec, PluginInfo

_REGISTRY: dict[str, type["SourcePlugin"]] = {}


def register(kind: str):
    def deco(cls: type["SourcePlugin"]) -> type["SourcePlugin"]:
        _REGISTRY[kind] = cls
        cls.kind = kind
        return cls
    return deco


class SourcePlugin(ABC):
    """One kind of source. The class attributes describe it for the UI."""

    kind: str = ""
    label: str = ""
    description: str = ""
    fields: list[FieldSpec] = []
    module: str | None = None        # the module that gives this kind; None: core

    def __init__(self, config: SourceConfig, settings: Settings | None = None):
        self.config = config
        self.settings = settings

    @classmethod
    def info(cls) -> PluginInfo:
        return PluginInfo(kind=cls.kind, label=cls.label or cls.kind, description=cls.description,
                          fields=list(cls.fields), module=cls.module)

    def secrets(self) -> list[str]:
        """Values that must never show in an error text."""
        out = []
        for f in self.fields:
            if f.secret:
                try:
                    out.append(str(self.config.opt(f.name) or ""))
                except LookupError:
                    pass
        return [x for x in out if x]

    @property
    def key(self) -> str:
        return self.config.key

    @abstractmethod
    def fetch(self, client: httpx.Client, *, window_start: datetime, window_end: datetime,
              tz: ZoneInfo) -> list[Occurrence]:
        """Return all occurrences in the window. Raise on any failure.

        Raising is important: the sync engine marks events as removed only
        after a fetch that succeeded.
        """


def source_class(kind: str) -> type[SourcePlugin]:
    try:
        return _REGISTRY[kind]
    except KeyError:
        raise ValueError(f"no source plugin for kind {kind!r}") from None


def plugin_for(config: SourceConfig, settings: Settings | None = None) -> SourcePlugin:
    try:
        cls = _REGISTRY[config.kind]
    except KeyError:
        raise ValueError(f"no source plugin for kind {config.kind!r} (source {config.key})") from None
    return cls(config, settings)


def catalog() -> list[PluginInfo]:
    return [cls.info() for _, cls in sorted(_REGISTRY.items())]


def known_kinds() -> list[str]:
    return sorted(_REGISTRY)


from . import google, ics  # noqa: E402,F401  (register built-in plugins)
from .. import modules as _modules  # noqa: E402,F401  (modules can give more source kinds)
