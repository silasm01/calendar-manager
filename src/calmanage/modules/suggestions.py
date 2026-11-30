"""Rule suggestions (trial; filled in later in this change)."""

from __future__ import annotations

from . import Module, register


@register
class SuggestionsModule(Module):
    key = "suggestions"
    name = "Rule suggestions"
    description = "Suggests a rule when you decide the same kind of event in the same way many times."
    trial = True
