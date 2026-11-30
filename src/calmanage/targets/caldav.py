"""CalDAV target (for example Radicale): one .ics resource per copy."""

from __future__ import annotations

import os
from urllib.parse import quote

import httpx

from ..copies import render_copy
from . import TargetWriter, register


@register("caldav")
class CalDAVWriter(TargetWriter):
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
        if target.username_env and target.password_env:
            auth = httpx.BasicAuth(os.environ.get(target.username_env, ""), os.environ.get(target.password_env, ""))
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
