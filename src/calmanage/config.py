"""Settings (environment) and calendar configuration (YAML).

Personal values live in config.yaml and the environment, never in code.
"""

from __future__ import annotations

from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .fields import resolve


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
    # Also read this many days back. Past events are only stored (for example
    # for Work hours & pay); they never get copies, pushes or rules.
    sync_lookback_days: int = Field(default=35, ge=0, le=400)
    write_mode: WriteMode = WriteMode.DRY_RUN
    api_token: str = ""
    auth: Literal["required", "disabled"] = "required"   # "disabled" only for local development
    cookie_secure: Literal["auto", "always", "never"] = "auto"
    session_days: int = Field(default=30, ge=1, le=365)
    frontend_dir: Path | None = None   # built UI; default: the package's static folder
    vapid_subject: str = "mailto:calmanage@localhost"
    google_credentials: Path | None = None   # service account key file for Google sources and targets
    http_timeout_seconds: float = 20.0
    secret_key: str = ""                     # encrypts secrets in the database; default: a key file
    secret_key_file: Path | None = None      # default: secret.key next to the database
    backup_dir: Path | None = None           # default: backups/ next to the database
    backup_keep_days: int = Field(default=14, ge=1, le=365)

    @field_validator("timezone")
    @classmethod
    def _valid_tz(cls, v: str) -> str:
        ZoneInfo(v)  # raises if unknown
        return v

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


Privacy = Literal["busy", "title", "full"]


def _env_ref(name: str | None) -> str | None:
    return f"$env:{name}" if name else None


class _PluginConfig(BaseModel):
    """Common part of a source or target: the plugin kind and its options.

    Option values can be "$env:NAME" (read from the environment when used).
    """

    key: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")
    name: str
    kind: str
    options: dict[str, Any] = {}

    def opt(self, name: str, default: Any = None, *, required: bool = False) -> Any:
        value = self.options.get(name)
        if value in (None, ""):
            if required:
                raise LookupError(f"{self.key}: {name} is not set")
            return default
        return resolve(value, name=name, owner=self.key)


class SourceConfig(_PluginConfig):
    kind: str = "ics"
    color: str = "#5C616A"
    enabled: bool = True
    protect: bool = False           # its events block auto-updates (for example work shifts)

    @model_validator(mode="before")
    @classmethod
    def _legacy(cls, data: Any) -> Any:
        """config.yaml shorthand: url / url_env become options.url."""
        if isinstance(data, dict) and ("url" in data or "url_env" in data):
            data = dict(data)
            opts = dict(data.get("options") or {})
            url, url_env = data.pop("url", None), data.pop("url_env", None)
            opts.setdefault("url", _env_ref(url_env) or url)
            data["options"] = opts
        return data

    @model_validator(mode="after")
    def _has_url(self) -> "SourceConfig":
        if self.kind == "ics" and not self.options.get("url"):
            raise ValueError(f"source {self.key}: set url or url_env")
        return self

    def resolved_url(self) -> str:
        return self.opt("url", required=True)


class TargetConfig(_PluginConfig):
    kind: str = "caldav"
    allow_writes: bool = False

    @model_validator(mode="before")
    @classmethod
    def _legacy(cls, data: Any) -> Any:
        """config.yaml shorthand (url_env, username_env, calendar_id_env, ...) becomes options."""
        if not isinstance(data, dict):
            return data
        data = dict(data)
        opts = dict(data.get("options") or {})
        pairs = {"url": ("url", "url_env"), "username": (None, "username_env"),
                 "password": (None, "password_env"), "calendar_id": ("calendar_id", "calendar_id_env"),
                 "credentials_file": ("credentials_file", None)}
        for opt, (plain, env) in pairs.items():
            value = data.pop(plain, None) if plain else None
            ref = _env_ref(data.pop(env, None)) if env else None
            if ref or value:
                opts.setdefault(opt, ref or value)
        data["options"] = opts
        return data

    @model_validator(mode="after")
    def _has_place(self) -> "TargetConfig":
        if self.kind == "google" and not self.options.get("calendar_id"):
            raise ValueError(f"target {self.key}: set calendar_id or calendar_id_env")
        return self

    def resolved_calendar_id(self) -> str | None:
        try:
            return self.opt("calendar_id")
        except LookupError:
            return None

    def resolved_url(self) -> str | None:
        try:
            return self.opt("url")
        except LookupError:
            return None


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
