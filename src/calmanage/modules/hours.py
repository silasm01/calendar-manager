"""Work hours & pay (filled in later in this change)."""

from __future__ import annotations

from . import Module, register


@register
class HoursModule(Module):
    key = "hours"
    name = "Work hours & pay"
    description = "Hours and pay per pay period from your work shifts."
    nav = [{"path": "/hours", "label": "Hours", "icon": "clock"}]
