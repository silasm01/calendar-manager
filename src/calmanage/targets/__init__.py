"""Target writers, behind a two-lock write guard.

A real write to a target calendar needs BOTH:
  1. CALMANAGE_WRITE_MODE=live
  2. allow_writes: true on that target in config.yaml
Otherwise the writer is a DryRunWriter: it stores a PlannedWrite row and
sends nothing. In phase 1 a live writer does not exist yet, so live mode
stops with an error instead of writing.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod

from sqlmodel import Session

from ..config import Settings, TargetConfig, WriteMode
from ..models import Event, PlannedWrite

log = logging.getLogger(__name__)


class TargetWriter(ABC):
    def __init__(self, target: TargetConfig):
        self.target = target

    @property
    @abstractmethod
    def mode(self) -> str: ...

    @abstractmethod
    def put(self, session: Session, event: Event, *, title: str, description: str,
            buffer_before: int, buffer_after: int) -> PlannedWrite: ...

    @abstractmethod
    def delete(self, session: Session, event: Event) -> PlannedWrite: ...


class DryRunWriter(TargetWriter):
    """Records what would be written. Never opens a connection."""

    mode = "dry-run"

    def put(self, session, event, *, title, description, buffer_before, buffer_after):
        span = (f"{event.start_date}..{event.end_date} (all day)" if event.all_day
                else f"{event.start:%Y-%m-%d %H:%M}Z-{event.end:%H:%M}Z")
        pw = PlannedWrite(target_key=self.target.key, event_key=event.key, op="put",
                          summary=f"{title!r} {span} buffers {buffer_before}/{buffer_after} min",
                          mode=self.mode)
        session.add(pw)
        log.info("[dry-run] PUT %s -> %s: %s", event.key, self.target.key, pw.summary)
        return pw

    def delete(self, session, event):
        pw = PlannedWrite(target_key=self.target.key, event_key=event.key, op="delete",
                          summary=f"delete copy of {event.title!r}", mode=self.mode)
        session.add(pw)
        log.info("[dry-run] DELETE %s -> %s", event.key, self.target.key)
        return pw


class LiveWritesNotAvailable(RuntimeError):
    pass


def writer_for(target: TargetConfig, settings: Settings) -> TargetWriter:
    if settings.write_mode == WriteMode.LIVE and target.allow_writes:
        raise LiveWritesNotAvailable(
            f"target {target.key}: live writes are not part of phase 1. "
            "Set CALMANAGE_WRITE_MODE=dry-run."
        )
    return DryRunWriter(target)
