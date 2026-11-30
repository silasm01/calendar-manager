"""Who is busy (filled in later in this change)."""

from __future__ import annotations

from . import Module, register


@register
class BusyModule(Module):
    key = "busy"
    name = "Who is busy"
    description = "All calendars side by side, and a finder for times when everyone is free."
    nav = [{"path": "/busy", "label": "Busy", "icon": "people"}]
