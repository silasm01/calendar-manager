"""The Overblik app contract, version 1.

An app in the Overblik ecosystem offers four addresses under /overblik/:

    GET  /overblik/manifest.json      who the app is (no token needed)
    GET  /overblik/summary            the blocks for the app's card on the home page
    GET  /overblik/tools              the app's MCP tools
    POST /overblik/tools/<name>       call one tool
    GET  /overblik/hass               sensors and buttons for Home Assistant
    POST /overblik/hass/<key>         press one button

These models are the contract. Overblik reads every version it knows and
skips fields it does not know, so an app may add fields without breaking it.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CONTRACT_VERSION = 1

SLUG = r"^[a-z][a-z0-9_-]{0,31}$"
TOOL_NAME = r"^[a-z][a-z0-9_]{0,47}$"

AppColor = Literal["green", "orange", "teal", "purple", "blue", "pink", "gray"]
Provides = Literal["summary", "tools", "hass", "push"]
Tone = Literal["neutral", "ok", "warn"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


# ---------- manifest ----------

class Manifest(_Model):
    overblik: int = CONTRACT_VERSION
    id: str = Field(pattern=SLUG)
    name: str = Field(min_length=1, max_length=40)
    version: str = "0.0.0"
    icon: str = Field(min_length=1, max_length=32)
    color: AppColor = "gray"
    url: str
    embed: bool = True
    provides: list[Provides] = []

    @field_validator("url")
    @classmethod
    def _https(cls, v: str) -> str:
        if not v.startswith(("https://", "http://")):
            raise ValueError("url must start with https:// or http://")
        return v.rstrip("/")


# ---------- summary blocks (the card on the home page) ----------

class Headline(_Model):
    type: Literal["headline"] = "headline"
    text: str = Field(max_length=60)
    sub: str | None = Field(default=None, max_length=80)


class Stat(_Model):
    type: Literal["stat"] = "stat"
    value: str = Field(max_length=16)
    unit: str | None = Field(default=None, max_length=12)
    text: str | None = Field(default=None, max_length=60)


class Progress(_Model):
    type: Literal["progress"] = "progress"
    value: float = Field(ge=0, le=1)
    text: str | None = Field(default=None, max_length=60)


class Ring(_Model):
    type: Literal["ring"] = "ring"
    done: int = Field(ge=0)
    total: int = Field(ge=1)

    @model_validator(mode="after")
    def _not_more_than_total(self) -> "Ring":
        if self.done > self.total:
            raise ValueError("done is more than total")
        return self


class Row(_Model):
    time: str | None = Field(default=None, max_length=8)
    text: str = Field(max_length=60)


class Rows(_Model):
    type: Literal["rows"] = "rows"
    rows: list[Row] = Field(min_length=1, max_length=3)


class Badge(_Model):
    type: Literal["badge"] = "badge"
    text: str = Field(max_length=24)
    tone: Tone = "neutral"


class Link(_Model):
    type: Literal["link"] = "link"
    path: str = "/"

    @field_validator("path")
    @classmethod
    def _relative(cls, v: str) -> str:
        if not v.startswith("/") or v.startswith("//"):
            raise ValueError("path must start with one /")
        return v


Block = Annotated[Union[Headline, Stat, Progress, Ring, Rows, Badge, Link], Field(discriminator="type")]


class Summary(_Model):
    overblik: int = CONTRACT_VERSION
    app: str = Field(pattern=SLUG)
    blocks: list[Block] = Field(max_length=6)
    updated: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ---------- tools (MCP, through the gateway) ----------

class ToolSpec(_Model):
    name: str = Field(pattern=TOOL_NAME)
    description: str = Field(min_length=1, max_length=500)
    write: bool = False
    input_schema: dict[str, Any] = Field(default_factory=lambda: {"type": "object", "properties": {}})


class ToolList(_Model):
    overblik: int = CONTRACT_VERSION
    app: str = Field(pattern=SLUG)
    tools: list[ToolSpec]


class ToolCall(_Model):
    arguments: dict[str, Any] = {}


class ToolResult(_Model):
    ok: bool
    result: Any = None
    error: str | None = None


# ---------- Home Assistant ----------

class HassEntity(_Model):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")
    name: str = Field(max_length=60)
    kind: Literal["sensor", "binary_sensor", "button"] = "sensor"
    state: str | int | float | bool | None = None
    unit: str | None = None
    icon: str | None = None          # an mdi: name, e.g. "mdi:food"
    attributes: dict[str, Any] = {}


class HassState(_Model):
    overblik: int = CONTRACT_VERSION
    app: str = Field(pattern=SLUG)
    entities: list[HassEntity]


# ---------- notifications (app -> Overblik -> Web Push) ----------

class Notification(_Model):
    """Sent by an app to POST <overblik>/api/notify with the app's own notify token."""

    title: str = Field(min_length=1, max_length=80)
    body: str = Field(default="", max_length=240)
    path: str = "/"                                   # where a tap opens the app
    urgency: Literal["low", "normal", "high"] = "normal"   # high is sent during quiet hours too
    tag: str | None = Field(default=None, max_length=64)  # a new one with the same tag replaces the old

    @field_validator("path")
    @classmethod
    def _relative(cls, v: str) -> str:
        if not v.startswith("/") or v.startswith("//"):
            raise ValueError("path must start with one /")
        return v


def json_schema() -> dict[str, Any]:
    """One JSON Schema document for the whole contract (for other languages)."""
    models = {"Manifest": Manifest, "Summary": Summary, "ToolList": ToolList,
              "ToolCall": ToolCall, "ToolResult": ToolResult, "HassState": HassState,
              "Notification": Notification}
    return {"$schema": "https://json-schema.org/draft/2020-12/schema",
            "title": f"Overblik contract v{CONTRACT_VERSION}",
            "$defs": {name: m.model_json_schema() for name, m in models.items()}}
