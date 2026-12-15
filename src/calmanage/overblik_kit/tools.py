"""Tools that an app offers to Claude through the Overblik MCP gateway.

    tools = ToolRegistry()

    class WeekArgs(BaseModel):
        week: str | None = None

    @tools.tool("week_plan", "The meal plan for a week (A-D).", args=WeekArgs)
    def week_plan(args: WeekArgs) -> dict:
        ...

    @tools.tool("add_recipe", "Add a recipe.", args=RecipeArgs, write=True)
    async def add_recipe(args: RecipeArgs) -> dict:
        ...

A tool marked write=True can only be called with a token that has the
write scope. The gateway adds the app's id in front of the name (mad.week_plan).
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Any, Callable

from pydantic import BaseModel, ValidationError

from .contract import ToolResult, ToolSpec


@dataclass
class _Tool:
    spec: ToolSpec
    func: Callable[..., Any]
    args: type[BaseModel] | None


class ToolError(Exception):
    """Raise in a tool to send a clear error back to Claude."""


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, _Tool] = {}

    def tool(self, name: str, description: str, *, args: type[BaseModel] | None = None,
             write: bool = False):
        def deco(func: Callable[..., Any]) -> Callable[..., Any]:
            if name in self._tools:
                raise ValueError(f"tool {name!r} is already registered")
            schema = args.model_json_schema() if args else {"type": "object", "properties": {}}
            spec = ToolSpec(name=name, description=description, write=write, input_schema=schema)
            self._tools[name] = _Tool(spec, func, args)
            return func
        return deco

    def specs(self) -> list[ToolSpec]:
        return [t.spec for t in self._tools.values()]

    def get(self, name: str) -> _Tool | None:
        return self._tools.get(name)

    def __len__(self) -> int:
        return len(self._tools)

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        t = self._tools.get(name)
        if t is None:
            return ToolResult(ok=False, error=f"unknown tool {name!r}")
        try:
            parsed = t.args.model_validate(arguments) if t.args else None
        except ValidationError as exc:
            return ToolResult(ok=False, error=f"bad arguments: {exc.errors(include_url=False)}")
        try:
            out = t.func(parsed) if t.args else t.func()
            if inspect.isawaitable(out):
                out = await out
        except ToolError as exc:
            return ToolResult(ok=False, error=str(exc))
        if isinstance(out, BaseModel):
            out = out.model_dump(mode="json")
        return ToolResult(ok=True, result=out)
