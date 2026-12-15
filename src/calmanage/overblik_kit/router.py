"""The /overblik/ addresses, ready to mount in a FastAPI app.

    from overblik_kit import OverblikApp, ScopedTokens, FileStore, build_router
    from overblik_kit.contract import Headline, Progress

    tokens = ScopedTokens(FileStore(data_dir / "overblik-tokens.json"))
    ov = OverblikApp(
        id="mad", name="Mad", icon="pot", color="orange",
        url="https://mad.silasm01.com", version=__version__,
        summary=lambda: [Headline(text="Lasagne", sub="Aftensmad · lav i dag"),
                         Progress(value=0.41, text="1 450 / 3 500 kcal")],
        tools=tools,
    )
    app.include_router(build_router(ov, tokens))

The app keeps working without Overblik: these addresses are an extra door.
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Sequence, Union

from fastapi import APIRouter, HTTPException, Request

from .contract import (AppColor, Block, HassEntity, HassState, Manifest, Summary,
                       ToolCall, ToolList, ToolResult)
from .tools import ToolRegistry
from .tokens import ScopedTokens

Maybe = Union[Any, Awaitable[Any]]


async def _value(fn: Callable[[], Maybe]) -> Any:
    out = fn()
    return await out if inspect.isawaitable(out) else out


@dataclass
class OverblikApp:
    id: str
    name: str
    icon: str
    url: str
    color: AppColor = "gray"
    version: str = "0.0.0"
    embed: bool = True
    summary: Callable[[], Maybe] | None = None                 # -> list of blocks
    tools: ToolRegistry | None = None
    hass: Callable[[], Maybe] | None = None                    # -> list of HassEntity
    buttons: dict[str, Callable[[], Maybe]] = field(default_factory=dict)
    push: bool = False

    def manifest(self) -> Manifest:
        provides = []
        if self.summary:
            provides.append("summary")
        if self.tools and len(self.tools):
            provides.append("tools")
        if self.hass or self.buttons:
            provides.append("hass")
        if self.push:
            provides.append("push")
        return Manifest(id=self.id, name=self.name, version=self.version, icon=self.icon,
                        color=self.color, url=self.url, embed=self.embed, provides=provides)


def build_router(ov: OverblikApp, tokens: ScopedTokens, prefix: str = "/overblik") -> APIRouter:
    ov.manifest()   # fail at start-up, not on the first request, if the app info is wrong
    r = APIRouter(prefix=prefix, tags=["overblik"])

    @r.get("/manifest.json", response_model=Manifest)
    def manifest() -> Manifest:
        return ov.manifest()

    if ov.summary:
        @r.get("/summary", response_model=Summary, dependencies=[tokens.require("read")])
        async def summary() -> Summary:
            blocks: Sequence[Block] = await _value(ov.summary)
            return Summary(app=ov.id, blocks=list(blocks))

    if ov.tools is not None:
        @r.get("/tools", response_model=ToolList, dependencies=[tokens.require("read")])
        def tool_list() -> ToolList:
            return ToolList(app=ov.id, tools=ov.tools.specs())

        @r.post("/tools/{name}", response_model=ToolResult, dependencies=[tokens.require("read")])
        async def tool_call(name: str, body: ToolCall, request: Request) -> ToolResult:
            t = ov.tools.get(name)
            if t is None:
                raise HTTPException(status_code=404, detail=f"unknown tool {name!r}")
            if t.spec.write and "write" not in request.state.overblik_scopes:
                raise HTTPException(status_code=403, detail=f"{name} changes data: write is off for {ov.id}")
            return await ov.tools.call(name, body.arguments)

    if ov.hass or ov.buttons:
        @r.get("/hass", response_model=HassState, dependencies=[tokens.require("hass")])
        async def hass() -> HassState:
            ents: list[HassEntity] = list(await _value(ov.hass)) if ov.hass else []
            ents += [HassEntity(key=k, name=k.replace("_", " ").capitalize(), kind="button")
                     for k in ov.buttons if not any(e.key == k for e in ents)]
            return HassState(app=ov.id, entities=ents)

        @r.post("/hass/{key}", dependencies=[tokens.require("hass")])
        async def press(key: str) -> dict:
            fn = ov.buttons.get(key)
            if fn is None:
                raise HTTPException(status_code=404, detail=f"unknown button {key!r}")
            await _value(fn)
            return {"ok": True}

    return r
