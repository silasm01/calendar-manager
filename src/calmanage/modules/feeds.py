"""Shared feeds: a target that is an iCal address other people subscribe to.

Add a target of type "iCal feed" and give it routes, like a Google calendar
(Ask me / Always, privacy, buffers). Its copies are kept in the database,
and anyone with its secret address can subscribe to it, for example in the
iPhone or Outlook calendar app. The same two write locks apply: copies come
into the feed only in live mode with "Allow writes" on.

The address must be reachable by the app that subscribes. A phone on
Tailscale can reach it; Google Calendar's "From URL" fetches from Google's
servers, so for Google the /feed/ path must be public.
"""

from __future__ import annotations

import re
import secrets as pysecrets
import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from sqlmodel import Session, col, select

from ..copies import render_copy
from ..fields import FieldSpec
from ..models import FeedItem, utcnow
from ..targets import TargetWriter, register as register_target
from . import Module, is_enabled, register

_VEVENT = re.compile(r"BEGIN:VEVENT\r?\n.*?END:VEVENT\r?\n?", re.S)


def _vevent(payload: str) -> str:
    m = _VEVENT.search(payload)
    if not m:
        raise ValueError("no VEVENT in the copy")
    text = m.group(0).replace("\r\n", "\n").rstrip("\n")
    return text.replace("\n", "\r\n") + "\r\n"


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def build_feed(session: Session, key: str, name: str) -> str:
    items = session.exec(select(FeedItem).where(FeedItem.target_key == key).order_by(col(FeedItem.uid))).all()
    head = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//calmanage//feed//EN\r\nCALSCALE:GREGORIAN\r\n"
            "METHOD:PUBLISH\r\n" f"X-WR-CALNAME:{_esc(name)}\r\n"
            "REFRESH-INTERVAL;VALUE=DURATION:PT15M\r\nX-PUBLISHED-TTL:PT15M\r\n")
    return head + "".join(i.vevent for i in items) + "END:VCALENDAR\r\n"


@register_target("feed")
class FeedWriter(TargetWriter):
    label = "iCal feed (others subscribe)"
    description = ("An iCal address that other people subscribe to (iPhone, Outlook, Google). "
                   "Copies are kept by the app. Get the address in Settings → Modules → Shared feeds.")
    module = "feeds"
    fields = [FieldSpec("token", "Secret part of the address", "secret",
                        help="Made for you. Change it in Settings → Modules → Shared feeds.")]
    render = staticmethod(render_copy)

    @classmethod
    def prepare_options(cls, options: dict) -> dict:
        if not options.get("token"):
            options = {**options, "token": pysecrets.token_urlsafe(24)}
        return options

    @classmethod
    def client_for(cls, target, settings) -> httpx.Client:
        return httpx.Client()   # not used: the feed is in the database

    def _session(self) -> Session:
        if self.session is None:
            raise RuntimeError("no database session")
        return self.session

    def put(self, copy_uid: str, payload: str) -> None:
        s = self._session()
        row = s.get(FeedItem, (self.target.key, copy_uid)) or FeedItem(target_key=self.target.key, uid=copy_uid,
                                                                        vevent="")
        row.vevent, row.updated_at = _vevent(payload), utcnow()
        s.add(row)

    def delete(self, copy_uid: str) -> None:
        s = self._session()
        row = s.get(FeedItem, (self.target.key, copy_uid))
        if row is not None:
            s.delete(row)

    def check(self) -> str:
        from ..context import current
        ctx = current()
        n = 0
        if ctx is not None:
            with Session(ctx.engine) as s:
                n = len(s.exec(select(FeedItem.uid).where(FeedItem.target_key == self.target.key)).all())
        return f"OK: the feed has {n} events"


def _find(ctx, token: str):
    for t in ctx.cfg.targets:
        if t.kind != "feed":
            continue
        try:
            mine = t.opt("token") or ""
        except LookupError:
            continue
        if mine and pysecrets.compare_digest(mine, token):
            return t
    return None


@register
class FeedsModule(Module):
    key = "feeds"
    name = "Shared feeds"
    description = ("Adds the target type \"iCal feed\": a secret address that other people subscribe to in "
                   "their own calendar app, as an alternative to a Google calendar.")

    def router(self, ctx):
        r = APIRouter()
        login = APIRouter(prefix="/api/m/feeds", dependencies=[*ctx.protected, ctx.module_required(self.key)])

        def base(request: Request) -> str:
            proto = request.headers.get("x-forwarded-proto", request.url.scheme)
            return f"{proto}://{request.headers.get('host', request.url.netloc)}"

        @login.get("")
        def list_feeds(request: Request):
            out = []
            with ctx.session() as s:
                for t in ctx.cfg.targets:
                    if t.kind != "feed":
                        continue
                    n = len(s.exec(select(FeedItem.uid).where(FeedItem.target_key == t.key)).all())
                    try:
                        tok = t.opt("token")
                    except LookupError:
                        tok = None
                    out.append({"key": t.key, "name": t.name, "events": n, "allow_writes": t.allow_writes,
                                "url": f"{base(request)}/feed/{tok}.ics" if tok else None})
            return out

        @login.post("/{key}/new-address")
        def new_address(key: str):
            from .. import store
            from ..db import session_scope
            with session_scope(ctx.engine) as s:
                try:
                    store.save_target(s, ctx.settings, {"options": {"token": pysecrets.token_urlsafe(24)}}, key)
                except store.StoreError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from None
            ctx.refresh()
            return {"ok": True}

        @r.get("/feed/{token}.ics", include_in_schema=False)
        def feed(token: str):
            with ctx.session() as s:
                if not is_enabled(s, self.key):
                    raise HTTPException(status_code=404)
                t = _find(ctx, token)
                if t is None:
                    raise HTTPException(status_code=404)
                body = build_feed(s, t.key, t.name)
            return Response(body, media_type="text/calendar; charset=utf-8",
                            headers={"Cache-Control": "no-cache", "X-Robots-Tag": "noindex"})

        r.include_router(login)
        return r

