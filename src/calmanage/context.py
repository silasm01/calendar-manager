"""What API routers and modules get from the app."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from fastapi import Depends, HTTPException
from sqlmodel import Session

from .config import CalendarConfig, Settings


@dataclass
class Ctx:
    engine: Any
    settings: Settings
    cfg: CalendarConfig                      # built from the database; refreshed in place
    run_sync: Callable[..., Any]
    execute: Callable[[], Any]               # send planned live writes
    protected: list = field(default_factory=list)   # FastAPI dependencies: login required
    client_factory: Any = None               # read client for sources (tests: fake server)
    write_client_factory: Any = None
    push_sender: Any = None

    def __post_init__(self) -> None:
        global _current
        _current = self

    def session(self) -> Session:
        return Session(self.engine)

    def refresh(self) -> None:
        from .store import refresh
        refresh(self.cfg, self.engine, self.settings)

    def module_required(self, key: str):
        """A FastAPI dependency: 404 while the module is off."""
        from . import modules

        def dep():
            with Session(self.engine) as s:
                if not modules.is_enabled(s, key):
                    raise HTTPException(status_code=404, detail=f"module {key} is off")
        return Depends(dep)


_current: "Ctx | None" = None


def current() -> "Ctx | None":
    """The context of the running app or command (for code that is not given one)."""
    return _current
