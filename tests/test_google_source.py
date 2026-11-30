"""Google Calendar as a source (read through the service account)."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
import pytest

from calmanage.config import Settings, SourceConfig
from calmanage.http import WriteRefused, read_only_client
from calmanage.sources import plugin_for
from calmanage.sources.google import GoogleSource, to_occurrence

from .conftest import NOW
from .test_targets import FakeGoogle, key_file  # noqa: F401  (fixture)

TZ = ZoneInfo("Europe/Copenhagen")

ITEMS = [
    {"id": "a1", "iCalUID": "dentist@google.com", "status": "confirmed", "summary": "Dentist",
     "location": "Clinic", "start": {"dateTime": "2026-12-03T09:00:00+01:00"},
     "end": {"dateTime": "2026-12-03T10:00:00+01:00"}},
    {"id": "b1_20261205", "iCalUID": "yoga@google.com", "recurringEventId": "b1", "summary": "Yoga",
     "originalStartTime": {"dateTime": "2026-12-05T18:00:00+01:00"},
     "start": {"dateTime": "2026-12-05T19:00:00+01:00"}, "end": {"dateTime": "2026-12-05T20:00:00+01:00"}},
    {"id": "c1", "iCalUID": "trip@google.com", "summary": "Trip", "transparency": "transparent",
     "start": {"date": "2026-12-06"}, "end": {"date": "2026-12-08"}},
    {"id": "d1", "status": "cancelled"},
    {"id": "e1", "eventType": "workingLocation", "start": {"date": "2026-12-04"}, "end": {"date": "2026-12-05"}},
]


class FakeCal(FakeGoogle):
    def __init__(self, public_key, pages=None):
        super().__init__(public_key)
        self.pages = pages or [ITEMS]
        self.params: list[dict] = []

    def handle(self, req):
        if req.method == "GET" and req.url.path.endswith("/events"):
            self.calls.append((req.method, req.url.path))
            assert req.headers["authorization"] == "Bearer tok"
            if "ronja%40gmail.com" not in str(req.url) and "ronja@gmail.com" not in req.url.path:
                return httpx.Response(404, json={"error": {"message": "Not Found"}})
            self.params.append(dict(req.url.params))
            i = int(req.url.params.get("pageToken") or 0)
            body = {"items": self.pages[i]}
            if i + 1 < len(self.pages):
                body["nextPageToken"] = str(i + 1)
            return httpx.Response(200, json=body)
        return super().handle(req)


def _plugin(key_file, cal="ronja@gmail.com"):
    path, _ = key_file
    settings = Settings(google_credentials=path, timezone="Europe/Copenhagen")
    conf = SourceConfig(key="ronja", name="Ronja", kind="google", options={"calendar_id": cal})
    return plugin_for(conf, settings)


def test_to_occurrence_matches_ical_keys():
    occ = [to_occurrence(i, "ronja", TZ) for i in ITEMS]
    dentist, yoga, trip, cancelled, working = occ
    assert cancelled is None and working is None
    assert dentist.key == "ronja|dentist@google.com|" and dentist.location == "Clinic"
    assert dentist.start == datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc)
    # a moved occurrence keeps its original start as recurrence ID (same as the iCal reader)
    assert yoga.key == "ronja|yoga@google.com|20261205T170000Z" and yoga.is_recurring
    assert trip.all_day and trip.start_date == "2026-12-06" and trip.end_date == "2026-12-08"
    assert trip.busy is False


def test_fetch_reads_all_pages_with_the_read_only_client(key_file, monkeypatch):
    fake = FakeCal(key_file[1], pages=[ITEMS[:2], ITEMS[2:]])
    monkeypatch.setattr(GoogleSource, "token_client_factory",
                        staticmethod(lambda: httpx.Client(transport=httpx.MockTransport(fake.handle))))
    client = read_only_client(transport=httpx.MockTransport(fake.handle))
    got = _plugin(key_file).fetch(client, window_start=NOW, window_end=NOW + timedelta(days=90), tz=TZ)
    assert sorted(o.title for o in got) == ["Dentist", "Trip", "Yoga"]
    assert fake.params[0]["singleEvents"] == "true" and fake.params[0]["timeMin"].startswith("2026-11-29T18:00")
    assert len(fake.params) == 2
    # nothing but GET went to the calendar
    assert {m for m, p in fake.calls if "calendar/v3" in p} == {"GET"}


def test_unshared_calendar_gives_a_clear_error(key_file, monkeypatch):
    fake = FakeCal(key_file[1])
    monkeypatch.setattr(GoogleSource, "token_client_factory",
                        staticmethod(lambda: httpx.Client(transport=httpx.MockTransport(fake.handle))))
    client = read_only_client(transport=httpx.MockTransport(fake.handle))
    with pytest.raises(RuntimeError, match="Share it with bot@proj.iam.gserviceaccount.com"):
        _plugin(key_file, "other@gmail.com").fetch(client, window_start=NOW, window_end=NOW + timedelta(days=9), tz=TZ)


def test_read_client_still_refuses_writes():
    client = read_only_client(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    with pytest.raises(WriteRefused):
        client.post("https://www.googleapis.com/calendar/v3/calendars/x/events")
