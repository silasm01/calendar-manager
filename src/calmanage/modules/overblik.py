"""Overblik: CalManage in the hub app.

Overblik shows a card (events waiting for a decision, the next events, problems), gives Claude
tools (read the inbox and the coming events; with write: share, skip, sync), and gives Home
Assistant the same sensors as the Home Assistant module.

With Central (CENTRAL_URL and CENTRAL_TOKEN in .env), Central calls CalManage with that one token.
Without it, Overblik uses its own token, made here (Settings → Modules → Overblik); only hashes are
kept, in this module's settings. The contract code is overblik-kit, installed from its public repo.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from .. import __version__, decisions, problems
from ..models import Decision, Event, Route, Source, State
from overblik_kit import CentralLink, OverblikApp, ScopedTokens, ToolError, ToolRegistry, build_router
from overblik_kit.contract import Badge, HassEntity, Headline, Row, Rows
from . import Module, get_settings, register, save

KEY = "overblik"
LINK = CentralLink.from_env()


class ModuleTokenStore:
    """The token hashes, in the module's own settings (key "tokens")."""

    def __init__(self, ctx):
        self.ctx = ctx

    def load(self) -> dict:
        with self.ctx.session() as s:
            return dict(get_settings(s, KEY).get("tokens") or {})

    def save(self, data: dict) -> None:
        from ..db import session_scope
        with session_scope(self.ctx.engine) as s:
            st = get_settings(s, KEY)
            st["tokens"] = data
            save(s, KEY, settings=st, raw=True)


def _when(ev: Event, tz) -> str:
    if ev.all_day:
        return "Hele dag"
    return ev.start.replace(tzinfo=timezone.utc).astimezone(tz).strftime("%H:%M")


def _day(ev: Event, tz, today) -> str:
    d = (datetime.fromisoformat(ev.start_date).date() if ev.all_day and ev.start_date
         else ev.start.replace(tzinfo=timezone.utc).astimezone(tz).date())
    if d == today:
        return "I dag"
    if d == today + timedelta(days=1):
        return "I morgen"
    return d.strftime("%d/%m")


def _event(ev: Event, d: Decision | None, names: dict, tz) -> dict:
    st = ev.start.replace(tzinfo=timezone.utc).astimezone(tz)
    en = ev.end.replace(tzinfo=timezone.utc).astimezone(tz)
    return {"key": ev.key, "title": ev.title, "source": names.get(ev.source_key, ev.source_key),
            "start": ev.start_date if ev.all_day else st.isoformat(timespec="minutes"),
            "end": ev.end_date if ev.all_day else en.isoformat(timespec="minutes"),
            "all_day": ev.all_day, "location": ev.location or None, "recurring": ev.is_recurring,
            "state": d.state.value if d else State.NEW.value, "conflict": d.conflict if d else None}


def waiting(s: Session, now: datetime) -> list[tuple[Event, Decision]]:
    """The inbox: new or changed events on "ask" routes, not snoozed, not ended (as /api/inbox)."""
    now_n = now.astimezone(timezone.utc).replace(tzinfo=None)
    routed = select(Route.source_key).where(Route.enabled == True, Route.mode == "ask")  # noqa: E712
    rows = s.exec(select(Event, Decision).join(Decision, Decision.event_key == Event.key)
                  .where(col(Decision.state).in_([State.NEW, State.CHANGED]), col(Event.removed_at).is_(None),
                         Event.end > now_n, col(Event.source_key).in_(routed))
                  .order_by(col(Event.start))).all()
    return [(ev, d) for ev, d in rows if not (d.snoozed_until and d.snoozed_until > now_n)
            and (d.state == State.NEW or d.conflict)]


def coming(s: Session, now: datetime, days: int, include_skipped: bool = False) -> list[tuple[Event, Decision | None]]:
    now_n = now.astimezone(timezone.utc).replace(tzinfo=None)
    q = (select(Event, Decision).join(Decision, Decision.event_key == Event.key, isouter=True)
         .where(col(Event.removed_at).is_(None), Event.end > now_n, Event.start < now_n + timedelta(days=days))
         .order_by(col(Event.start)))
    return [(ev, d) for ev, d in s.exec(q).all() if include_skipped or not (d and d.state == State.SKIPPED)]


class UpcomingArg(BaseModel):
    days: int = Field(default=7, ge=1, le=60)
    include_skipped: bool = False


class KeyArg(BaseModel):
    key: str = Field(description="The event key, from calmanage__waiting or calmanage__upcoming")
    series: bool = Field(default=False, description="All occurrences of a repeating event")


def make_app(ctx) -> OverblikApp:
    tz = ctx.settings.tz

    def now() -> datetime:
        return datetime.now(timezone.utc)

    def names(s: Session) -> dict:
        return {x.key: x.name for x in s.exec(select(Source)).all()}

    def summary() -> list:
        with ctx.session() as s:
            n = now()
            wait = waiting(s, n)
            probs = problems.find(s, n, ctx=ctx)
            nxt = coming(s, n, 3)[:3]
            today = n.astimezone(tz).date()
            blocks: list = [Headline(text=f"{len(wait)} venter på svar" if wait else "Ingen venter på svar",
                                     sub=(wait[0][0].title[:80] if wait else None))]
            if nxt:
                blocks.append(Rows(rows=[Row(time=_when(ev, tz) if _day(ev, tz, today) == "I dag" else _day(ev, tz, today),
                                             text=ev.title[:60] or "(uden titel)") for ev, _ in nxt]))
            if probs:
                blocks.append(Badge(text=f"{len(probs)} problem{'er' if len(probs) > 1 else ''}", tone="warn"))
            return blocks

    tools = ToolRegistry()

    @tools.tool("waiting", "Events that wait for a decision (share to the target calendars, or skip).")
    def t_waiting() -> dict:
        with ctx.session() as s:
            nm = names(s)
            return {"events": [_event(ev, d, nm, tz) for ev, d in waiting(s, now())]}

    @tools.tool("upcoming", "The coming events from all sources, with their state (new, shared, changed).",
                args=UpcomingArg)
    def t_upcoming(a: UpcomingArg) -> dict:
        with ctx.session() as s:
            nm = names(s)
            return {"events": [_event(ev, d, nm, tz) for ev, d in coming(s, now(), a.days, a.include_skipped)[:200]]}

    @tools.tool("problems", "What needs attention: sources that fail, writes that failed, and similar.")
    def t_problems() -> dict:
        with ctx.session() as s:
            return {"problems": [{"title": p.title, "detail": getattr(p, "detail", "")} for p in problems.find(s, now(), ctx=ctx)]}

    def decide(kind: str, a: KeyArg) -> dict:
        from ..db import session_scope
        with session_scope(ctx.engine) as s:
            if s.get(Event, a.key) is None:
                raise ToolError(f"no event {a.key!r}")
            try:
                fn = decisions.share if kind == "share" else decisions.skip
                keys = fn(s, ctx.settings, ctx.cfg, a.key, by="overblik", series=a.series)
            except decisions.DecisionError as exc:
                raise ToolError(str(exc)) from None
        ctx.execute()
        return {"ok": True, "events": len(keys), "write_mode": ctx.settings.write_mode.value}

    @tools.tool("share", "Share an event to its target calendars (as the route says).", args=KeyArg, write=True)
    def t_share(a: KeyArg) -> dict:
        return decide("share", a)

    @tools.tool("skip", "Skip an event: it is not shared.", args=KeyArg, write=True)
    def t_skip(a: KeyArg) -> dict:
        return decide("skip", a)

    @tools.tool("sync", "Read all sources again now.", write=True)
    def t_sync() -> dict:
        runs = ctx.run_sync()
        if runs is None:
            return {"ok": True, "note": "a sync is already running"}
        return {"ok": all(r.ok for r in runs), "sources": len(runs)}

    def hass() -> list[HassEntity]:
        from .hass import state
        with ctx.session() as s:
            st = state(ctx, s)
            nxt = coming(s, now(), 30)[:1]
        out = [
            HassEntity(key="waiting", name="Kalender: venter på svar", state=st["waiting"], icon="mdi:inbox-arrow-down"),
            HassEntity(key="problems", name="Kalender: problemer", state=st["problems"], icon="mdi:alert-circle-outline",
                       attributes={"titles": st["problem_titles"]}),
            HassEntity(key="next_event", name="Næste begivenhed",
                       state=(nxt[0][0].title[:250] if nxt else "–"), icon="mdi:calendar-clock",
                       attributes=({"start": nxt[0][0].start.replace(tzinfo=timezone.utc).isoformat()} if nxt else {})),
        ]
        if st["next_shift"]:
            out.append(HassEntity(key="next_shift", name="Næste vagt", state=st["next_shift"]["start"],
                                  icon="mdi:briefcase-clock", attributes=st["next_shift"]))
        if st["hours"]:
            out.append(HassEntity(key="pay", name="Løn i perioden", state=st["hours"]["pay"], unit=st["hours"]["currency"],
                                  icon="mdi:cash", attributes=st["hours"]))
        return out

    return OverblikApp(id="calmanage", name="Kalender", icon="calendar", color="blue", url="http://localhost",
                       version=__version__, summary=summary, tools=tools, hass=hass)


class TokenBody(BaseModel):
    write: bool = False
    hass: bool = True


@register
class OverblikModule(Module):
    key = KEY
    name = "Overblik"
    description = ("CalManage in Overblik, the hub app: a card with waiting and coming events, tools for Claude "
                   "(read; with write also share, skip and sync), and Home Assistant sensors.")

    def router(self, ctx):
        tokens = ScopedTokens(ModuleTokenStore(ctx), central=LINK)
        ov = make_app(ctx)

        def address(request: Request) -> None:
            """The manifest's address: the address that Overblik used (via the proxy)."""
            proto = request.headers.get("x-forwarded-proto", request.url.scheme)
            ov.url = f"{proto}://{request.headers.get('host', request.url.netloc)}"

        public = build_router(ov, tokens)
        login = APIRouter(prefix="/api/m/overblik", dependencies=[*ctx.protected, ctx.module_required(self.key)])

        @login.get("/info")
        def info():
            have = tokens.store.load().get("overblik")
            return {"token": have is not None, "scopes": (have or {}).get("scopes", []), "central": LINK.enabled}

        @login.post("/token")
        def new_token(body: TokenBody):
            scopes = ["read"] + (["write"] if body.write else []) + (["hass"] if body.hass else [])
            return {"token": tokens.issue("overblik", scopes), "scopes": scopes}

        @login.delete("/token")
        def remove_token():
            tokens.revoke("overblik")
            return {"ok": True}

        r = APIRouter()
        r.include_router(public, dependencies=[ctx.module_required(self.key), Depends(address)])
        r.include_router(login)
        return r

