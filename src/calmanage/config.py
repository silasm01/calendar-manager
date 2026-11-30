"""Settings (environment) and calendar configuration (YAML).

Personal values live in config.yaml and the environment, never in code.
"""

from __future__ import annotations

import os
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class WriteMode(str, Enum):
    DRY_RUN = "dry-run"
    LIVE = "live"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CALMANAGE_", env_file=".env", extra="ignore")

    config: Path = Path("config.yaml")
    database_url: str = "sqlite:///calmanage.db"
    timezone: str = "Europe/Copenhagen"
    sync_interval_minutes: int = Field(default=10, ge=1)
    sync_window_days: int = Field(default=90, ge=1, le=730)
    write_mode: WriteMode = WriteMode.DRY_RUN
    api_token: str = ""
    auth: Literal["required", "disabled"] = "required"   # "disabled" only for local development
    cookie_secure: Literal["auto", "always", "never"] = "auto"
    session_days: int = Field(default=30, ge=1, le=365)
    frontend_dir: Path | None = None   # built UI; default: the package's static folder
    vapid_subject: str = "mailto:calmanage@localhost"
    google_credentials: Path | None = None   # service account key file for "google" targets   # contact for push services: mailto: or https:
    http_timeout_seconds: float = 20.0

    @field_validator("timezone")
    @classmethod
    def _valid_tz(cls, v: str) -> str:
        ZoneInfo(v)  # raises if unknown
        return v

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


Privacy = Literal["busy", "title", "full"]


class SourceConfig(BaseModel):
    key: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")
    name: str
    kind: str = "ics"
    url: str | None = None          # allowed for public feeds; prefer url_env
    url_env: str | None = None
    color: str = "#5C616A"
    enabled: bool = True
    protect: bool = False           # its events block auto-updates (for example work shifts)

    @model_validator(mode="after")
    def _has_url(self) -> "SourceConfig":
        if self.kind == "ics" and not (self.url or self.url_env):
            raise ValueError(f"source {self.key}: set url or url_env")
        return self

    def resolved_url(self) -> str:
        if self.url_env:
            value = os.environ.get(self.url_env, "").strip()
            if not value:
                raise LookupError(f"environment variable {self.url_env} is empty (source {self.key})")
            return value
        assert self.url
        return self.url


class TargetConfig(BaseModel):
    key: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")
    name: str
    kind: Literal["caldav", "google"] = "caldav"
    # caldav
    url: str | None = None
    url_env: str | None = None
    username_env: str | None = None
    password_env: str | None = None
    # google: the calendar ID ("...@group.calendar.google.com"), and the
    # service account key file (default: CALMANAGE_GOOGLE_CREDENTIALS)
    calendar_id: str | None = None
    calendar_id_env: str | None = None
    credentials_file: str | None = None
    allow_writes: bool = False

    @model_validator(mode="after")
    def _has_place(self) -> "TargetConfig":
        if self.kind == "google" and not (self.calendar_id or self.calendar_id_env):
            raise ValueError(f"target {self.key}: set calendar_id or calendar_id_env")
        return self

    def resolved_calendar_id(self) -> str | None:
        if self.calendar_id_env:
            return os.environ.get(self.calendar_id_env, "").strip() or None
        return self.calendar_id

    def resolved_url(self) -> str | None:
        if self.url_env:
            return os.environ.get(self.url_env, "").strip() or None
        return self.url


RouteMode = Literal["ask", "always"]


class RouteConfig(BaseModel):
    """A route sends copies of a source's events to a target.

    mode "ask": you decide per event (inbox, push, rules).
    mode "always": every event is copied, with no decision (for example work shifts).
    Routes here are only the starting point: after the first start you
    change them in the app (Settings → Routes), and the app keeps that.
    """

    source: str
    target: str
    enabled: bool = True
    mode: RouteMode = "ask"
    default_privacy: Privacy = "busy"
    buffer_before: int = Field(default=0, ge=0, le=720)
    buffer_after: int = Field(default=0, ge=0, le=720)


class CalendarConfig(BaseModel):
    sources: list[SourceConfig] = []
    targets: list[TargetConfig] = []
    routes: list[RouteConfig] = []

    @model_validator(mode="after")
    def _check_refs(self) -> "CalendarConfig":
        skeys = [s.key for s in self.sources]
        tkeys = [t.key for t in self.targets]
        for name, keys in (("source", skeys), ("target", tkeys)):
            dupes = {k for k in keys if keys.count(k) > 1}
            if dupes:
                raise ValueError(f"duplicate {name} keys: {sorted(dupes)}")
        for r in self.routes:
            if r.source not in skeys:
                raise ValueError(f"route uses unknown source {r.source!r}")
            if r.target not in tkeys:
                raise ValueError(f"route uses unknown target {r.target!r}")
        return self

    def source(self, key: str) -> SourceConfig:
        for s in self.sources:
            if s.key == key:
                return s
        raise KeyError(key)

    def target(self, key: str) -> TargetConfig:
        for t in self.targets:
            if t.key == key:
                return t
        raise KeyError(key)


def load_calendar_config(path: Path) -> CalendarConfig:
    if not path.exists():
        raise FileNotFoundError(f"config file not found: {path} (copy config.example.yaml)")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return CalendarConfig.model_validate(data)


@lru_cache
def get_settings() -> Settings:
    return Settings()
