"""ICS feed source (for example a Google Calendar secret iCal address)."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from ..expand import Occurrence, expand_calendar
from ..fields import FieldSpec
from . import SourcePlugin, register


class FeedError(RuntimeError):
    pass


@register("ics")
class IcsSource(SourcePlugin):
    label = "iCal address"
    description = ("Any calendar with an iCal (.ics) address, for example the secret address "
                   "of a Google calendar, an iCloud or an Outlook calendar.")
    fields = [
        FieldSpec("url", "iCal address", "secret", required=True,
                  placeholder="https://calendar.google.com/calendar/ical/.../basic.ics",
                  help="Stored encrypted. Or $env:NAME to read it from .env."),
    ]
    def fetch(self, client: httpx.Client, *, window_start: datetime, window_end: datetime,
              tz: ZoneInfo) -> list[Occurrence]:
        url = self.config.resolved_url()
        resp = client.get(url)
        if resp.status_code != 200:
            # Never put the URL in the message: feed URLs are secret.
            reason = ""
            ctype = resp.headers.get("content-type", "")
            if ctype.startswith("text/plain") and len(resp.content) <= 600:
                reason = ": " + resp.text.strip().splitlines()[0][:300] if resp.text.strip() else ""
            raise FeedError(f"source {self.key}: HTTP {resp.status_code}{reason}")
        body = resp.content
        if b"BEGIN:VCALENDAR" not in body[:2048]:
            raise FeedError(f"source {self.key}: response is not an iCalendar file")
        return expand_calendar(body, source_key=self.key, window_start=window_start,
                               window_end=window_end, tz=tz)
