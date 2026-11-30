"""Settings fields for plugins (sources, targets, modules).

A plugin lists its settings as FieldSpec objects. The web UI makes a form
from them, and the database stores the values: plain fields as JSON, and
secret fields encrypted (see calmanage.secretbox).

Any text value can also be "$env:NAME". Then the value is read from the
environment variable NAME each time it is used. That keeps old setups
(.env files) working, and a secret never has to leave .env.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

ENV_PREFIX = "$env:"

FieldKind = Literal["text", "url", "secret", "select", "bool", "number", "time", "color"]


@dataclass(frozen=True)
class FieldSpec:
    name: str
    label: str
    kind: FieldKind = "text"
    required: bool = False
    help: str = ""
    default: Any = None
    options: tuple[tuple[str, str], ...] = ()      # select: (value, label)
    placeholder: str = ""

    @property
    def secret(self) -> bool:
        return self.kind == "secret"

    def describe(self) -> dict:
        d = asdict(self)
        d["options"] = [{"value": v, "label": lab} for v, lab in self.options]
        d["secret"] = self.secret
        return d


@dataclass
class PluginInfo:
    """What the UI needs to know about a plugin kind."""

    kind: str
    label: str
    description: str = ""
    fields: list[FieldSpec] = field(default_factory=list)
    module: str | None = None   # None: part of the core

    def describe(self) -> dict:
        return {"kind": self.kind, "label": self.label, "description": self.description,
                "module": self.module, "fields": [f.describe() for f in self.fields]}


class OptionError(ValueError):
    pass


def is_env_ref(value: Any) -> bool:
    return isinstance(value, str) and value.startswith(ENV_PREFIX)


def resolve(value: Any, *, name: str = "", owner: str = "") -> Any:
    """Return the real value. "$env:NAME" reads the environment."""
    if is_env_ref(value):
        var = value[len(ENV_PREFIX):].strip()
        got = os.environ.get(var, "").strip()
        if not got:
            where = f" ({owner}.{name})" if owner else ""
            raise LookupError(f"environment variable {var} is empty{where}")
        return got
    return value


def clean(fields: list[FieldSpec], values: dict[str, Any], *, partial_secrets: bool = False) -> dict[str, Any]:
    """Check values against the fields and convert types.

    Unknown names are dropped. With partial_secrets, a missing secret is
    allowed (the stored one is kept).
    """
    out: dict[str, Any] = {}
    for f in fields:
        v = values.get(f.name)
        if isinstance(v, str):
            v = v.strip()
        if v in (None, ""):
            if f.required and not (f.secret and partial_secrets):
                raise OptionError(f"{f.label} is required")
            continue
        if is_env_ref(v):
            out[f.name] = v
            continue
        if f.kind == "bool":
            v = bool(v)
        elif f.kind == "number":
            try:
                v = float(v)
                v = int(v) if v.is_integer() else v
            except (TypeError, ValueError):
                raise OptionError(f"{f.label} must be a number") from None
        elif f.kind == "select" and f.options and v not in {o[0] for o in f.options}:
            raise OptionError(f"{f.label}: unknown choice {v!r}")
        elif f.kind == "url" and not str(v).startswith(("http://", "https://")):
            raise OptionError(f"{f.label} must start with http:// or https://")
        elif f.kind in ("text", "secret", "url", "time", "color"):
            v = str(v)
        out[f.name] = v
    return out


def split(fields: list[FieldSpec], values: dict[str, Any]) -> tuple[dict, dict]:
    """(plain, secret). An $env: reference is not secret: it holds no secret."""
    secret_names = {f.name for f in fields if f.secret}
    plain, secret = {}, {}
    for k, v in values.items():
        (secret if k in secret_names and not is_env_ref(v) else plain)[k] = v
    return plain, secret


def masked(fields: list[FieldSpec], plain: dict, secret: dict) -> dict:
    """Values for the UI. A stored secret shows only that it is set."""
    out = {}
    for f in fields:
        if f.name in plain:
            out[f.name] = plain[f.name]
        elif f.name in secret:
            out[f.name] = {"set": True}
    return out
