"""SameSystem shifts: work shifts read by the scraper container.

The scraper runs a browser, so it is its own container (Docker Compose
profile "samesystem"). Its SameSystem login stays in .env. This module
gives the "SameSystem" source kind, the scraper status, and "Scrape now".
"""

from __future__ import annotations

from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, HTTPException

from ..expand import Occurrence
from ..fields import FieldSpec
from ..problems import Problem
from ..sources import register as register_source
from ..sources.ics import IcsSource
from . import Module, register

DEFAULT_URL = "http://calmanage-scraper:8080"


@register_source("samesystem")
class SameSystemSource(IcsSource):
    label = "SameSystem shifts"
    description = "Your work shifts from the SameSystem scraper container."
    module = "samesystem"
    fields = [
        FieldSpec("scraper_url", "Scraper address", "url", default=DEFAULT_URL, placeholder=DEFAULT_URL,
                  help="The scraper container, as the app sees it."),
        FieldSpec("token", "Scraper token", "secret", required=True, default="$env:SCRAPER_TOKEN",
                  help="The same value as SCRAPER_TOKEN in .env. Default: $env:SCRAPER_TOKEN."),
    ]

    def base(self) -> str:
        return str(self.config.opt("scraper_url") or DEFAULT_URL).rstrip("/")

    def fetch(self, client: httpx.Client, *, window_start: datetime, window_end: datetime,
              tz: ZoneInfo) -> list[Occurrence]:
        url = f"{self.base()}/work.ics?token={quote(self.config.opt('token', required=True), safe='')}"
        self.config = self.config.model_copy(update={"options": {**self.config.options, "url": url}})
        return super().fetch(client, window_start=window_start, window_end=window_end, tz=tz)

    def secrets(self) -> list[str]:
        try:
            return [self.config.opt("token") or ""]
        except LookupError:
            return []


def _call(p: SameSystemSource, method: str, path: str, timeout: float = 10) -> dict:
    """Talk to the scraper's own API (status, run). Not a calendar."""
    try:
        token = p.config.opt("token", required=True)
        with httpx.Client(timeout=timeout) as c:
            resp = c.request(method, f"{p.base()}{path}", headers={"Authorization": f"Bearer {token}"})
    except (httpx.HTTPError, LookupError) as exc:
        return {"source": p.key, "name": p.config.name, "ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
    if resp.status_code >= 400:
        return {"source": p.key, "name": p.config.name, "ok": False, "error": f"HTTP {resp.status_code}"}
    try:
        return {"source": p.key, "name": p.config.name, "ok": True, **resp.json()}
    except ValueError:
        return {"source": p.key, "name": p.config.name, "ok": True}


@register
class SameSystemModule(Module):
    key = "samesystem"
    name = "SameSystem shifts"
    description = ("Reads your work shifts from SameSystem with the scraper container. Adds the "
                   "\"SameSystem shifts\" source type, the scraper status and a \"Scrape now\" button.")
    fields = [FieldSpec("warn_after_hours", "Warn when the shifts are older than (hours)", "number", default=12,
                        help="You get a push when the scraper has had no good result for this long.")]

    def _sources(self, ctx) -> list[SameSystemSource]:
        from ..sources import plugin_for
        return [plugin_for(c, ctx.settings) for c in ctx.cfg.sources if c.kind == "samesystem" and c.enabled]

    def problems(self, ctx, session, now):
        from datetime import datetime, timezone
        from . import get_settings
        limit = float(get_settings(session, self.key).get("warn_after_hours") or 12)
        out = []
        for p in self._sources(ctx):
            st = _call(p, "GET", "/status", timeout=5)
            if not st.get("ok"):
                continue  # the sync fails too; that is its own problem
            last = st.get("last_success")
            age = (now - datetime.fromisoformat(last).astimezone(timezone.utc)).total_seconds() / 3600 if last else None
            if age is None or age > limit:
                text = f"no good scrape for {age:.0f} h" if age is not None else "no good scrape yet"
                out.append(Problem(f"samesystem-old|{p.key}|{last or 0}", "samesystem", f"{p.config.name}: {text}",
                                   st.get("last_error") or "", "/settings/modules"))
        return out

    def router(self, ctx):
        r = APIRouter(prefix="/api/m/samesystem", dependencies=[*ctx.protected, ctx.module_required(self.key)])

        def plugins():
            return self._sources(ctx)

        call = _call

        @r.get("/status")
        def status():
            return [call(p, "GET", "/status") for p in plugins()]

        @r.post("/run")
        def run():
            got = [call(p, "POST", "/run") for p in plugins()]
            if not got:
                raise HTTPException(status_code=400, detail="no SameSystem source yet")
            return got

        return r
