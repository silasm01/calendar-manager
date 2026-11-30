"""Google Calendar source: read a calendar that is shared with the service account.

Share the calendar with the service account email ("See all event details").
No secret address is needed, and changes come through faster than with the
iCal feed. This only reads: GET requests through the read-only client. The
login to Google (a POST to the token address) uses its own small client.
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime, timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx

from ..expand import Occurrence, content_hash
from ..fields import FieldSpec
from ..targets.google import API, CREDENTIALS_FIELD, access_token, credentials_for
from . import SourcePlugin, register


class GoogleSourceError(RuntimeError):
    pass


def _parse(value: dict, tz: ZoneInfo) -> tuple[datetime, str | None]:
    """(UTC time, ISO date for all-day or None)."""
    if "dateTime" in value:
        dt = datetime.fromisoformat(value["dateTime"].replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo(value.get("timeZone") or str(tz)))
        return dt.astimezone(timezone.utc), None
    d = date.fromisoformat(value["date"])
    return datetime(d.year, d.month, d.day, tzinfo=tz).astimezone(timezone.utc), d.isoformat()


def _rid(original: dict | None, tz: ZoneInfo) -> str:
    """The same recurrence ID format as the iCal reader, so keys stay the same."""
    if not original:
        return ""
    if "dateTime" in original:
        return _parse(original, tz)[0].strftime("%Y%m%dT%H%M%SZ")
    return original["date"].replace("-", "")


def to_occurrence(item: dict, source_key: str, tz: ZoneInfo) -> Occurrence | None:
    if item.get("status") == "cancelled" or item.get("eventType") == "workingLocation":
        return None
    if "start" not in item or "end" not in item:
        return None
    start, start_date = _parse(item["start"], tz)
    end, end_date = _parse(item["end"], tz)
    all_day = start_date is not None
    title = (item.get("summary") or "").strip()
    description = (item.get("description") or "").strip()
    location = (item.get("location") or "").strip()
    busy = item.get("transparency") != "transparent"
    uid = item.get("iCalUID") or item.get("id") or hashlib.sha1(str(item).encode()).hexdigest()
    recurring = bool(item.get("recurringEventId"))
    return Occurrence(
        source_key=source_key, uid=uid, recurrence_id=_rid(item.get("originalStartTime"), tz) if recurring else "",
        is_recurring=recurring, start=start, end=end, all_day=all_day, start_date=start_date, end_date=end_date,
        title=title, description=description, location=location, busy=busy,
        content_hash=content_hash(start=start, end=end, all_day=all_day, title=title, description=description,
                                  location=location, busy=busy))


@register("google")
class GoogleSource(SourcePlugin):
    label = "Google calendar (shared with the app)"
    description = ("A Google calendar that is shared with the service account email, with "
                   "\"See all event details\". No secret address is needed.")
    fields = [FieldSpec("calendar_id", "Calendar ID", required=True,
                        placeholder="name@gmail.com or ...@group.calendar.google.com",
                        help="For a person's main calendar, this is their Gmail address."),
              CREDENTIALS_FIELD]

    # The login (POST) cannot go through the read-only client. Tests replace this.
    token_client_factory = staticmethod(lambda: httpx.Client(timeout=20))

    def fetch(self, client: httpx.Client, *, window_start: datetime, window_end: datetime,
              tz: ZoneInfo) -> list[Occurrence]:
        assert self.settings is not None
        info = credentials_for(self.config, self.settings)
        with self.token_client_factory() as tc:
            token = access_token(info, tc)
        cal = self.config.opt("calendar_id", required=True)
        url = f"{API}/calendars/{quote(cal, safe='')}/events"
        params = {"singleEvents": "true", "showDeleted": "false", "maxResults": "2500",
                  "timeMin": window_start.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                  "timeMax": window_end.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")}
        out: list[Occurrence] = []
        page = None
        for _ in range(20):  # 20 pages of 2500 events is far more than any window
            if page:
                params["pageToken"] = page
            r = client.get(url, params=params, headers={"Authorization": f"Bearer {token}"})
            if r.status_code == 404:
                raise GoogleSourceError(
                    f"calendar not found. Share it with {info['client_email']} (\"See all event details\")")
            if r.status_code != 200:
                try:
                    reason = r.json()["error"]["message"]
                except Exception:  # noqa: BLE001
                    reason = r.text[:200]
                raise GoogleSourceError(f"Google HTTP {r.status_code}: {reason}")
            data = r.json()
            for item in data.get("items", []):
                occ = to_occurrence(item, self.key, tz)
                if occ is not None:
                    out.append(occ)
            page = data.get("nextPageToken")
            if not page:
                return out
        raise GoogleSourceError("too many pages from Google")
