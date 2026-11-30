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

from ..config import SourceConfig
from ..expand import Occurrence

_REGISTRY: dict[str, type["SourcePlugin"]] = {}


def register(kind: str):
    def deco(cls: type["SourcePlugin"]) -> type["SourcePlugin"]:
        _REGISTRY[kind] = cls
        return cls
    return deco


class SourcePlugin(ABC):
    def __init__(self, config: SourceConfig):
        self.config = config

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


def plugin_for(config: SourceConfig) -> SourcePlugin:
    try:
        cls = _REGISTRY[config.kind]
    except KeyError:
        raise ValueError(f"no source plugin for kind {config.kind!r} (source {config.key})") from None
    return cls(config)


def known_kinds() -> list[str]:
    return sorted(_REGISTRY)


from . import ics  # noqa: E402,F401  (register built-in plugins)
