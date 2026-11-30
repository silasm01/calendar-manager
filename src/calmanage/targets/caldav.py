"""CalDAV target (for example Radicale): one .ics resource per copy."""

from __future__ import annotations

from urllib.parse import quote

import httpx

from ..copies import render_copy
from ..fields import FieldSpec
from . import TargetWriter, register


@register("caldav")
class CalDAVWriter(TargetWriter):
    label = "CalDAV calendar"
    description = "A calendar on a CalDAV server, for example Radicale or Nextcloud."
    fields = [
        FieldSpec("url", "Calendar address", "url", required=True,
                  placeholder="https://radicale.example.com/user/calendar/",
                  help="The address of the calendar collection. Or $env:NAME."),
        FieldSpec("username", "User name", help="Or $env:NAME."),
        FieldSpec("password", "Password", "secret", help="Stored encrypted. Or $env:NAME."),
    ]
    render = staticmethod(render_copy)

    def __init__(self, target, settings, client):
        super().__init__(target, settings, client)
        url = target.resolved_url()
        if not url:
            raise LookupError(f"target {target.key}: no URL")
        self.base = url if url.endswith("/") else url + "/"

    @classmethod
    def client_for(cls, target, settings) -> httpx.Client:
        auth = None
        user, password = target.opt("username"), target.opt("password")
        if user and password:
            auth = httpx.BasicAuth(user, password)
        return httpx.Client(auth=auth, timeout=settings.http_timeout_seconds)

    def _url(self, copy_uid: str) -> str:
        return self.base + quote(copy_uid, safe="") + ".ics"

    def put(self, copy_uid: str, payload: str) -> None:
        r = self.client.put(self._url(copy_uid), content=payload.encode("utf-8"),
                            headers={"Content-Type": "text/calendar; charset=utf-8"})
        if r.status_code not in (200, 201, 204):
            raise RuntimeError(f"PUT HTTP {r.status_code}")

    def delete(self, copy_uid: str) -> None:
        r = self.client.delete(self._url(copy_uid))
        if r.status_code not in (200, 204, 404, 410):
            raise RuntimeError(f"DELETE HTTP {r.status_code}")

    def check(self) -> str:
        # GET only: no change on the server.
        r = self.client.get(self.base)
        return f"collection answers HTTP {r.status_code}"
