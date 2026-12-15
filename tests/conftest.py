from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
import time_machine

from calmanage.config import CalendarConfig, Settings
from calmanage.db import init_db, make_engine, seed_from_config, session_scope
from calmanage.http import read_only_client

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 11, 29, 18, 0, tzinfo=timezone.utc)  # 19:00 in Copenhagen

FAMILY_URL = "https://feeds.test/family-secret-123.ics"
RONJA_URL = "https://feeds.test/ronja-secret-456.ics"
RONJA_BLOCKED_URL = "https://radicale.test/u/ronja-blocked/"
FAMILY_BLOCKED_URL = "https://radicale.test/u/family-blocked/"

EMPTY_CAL = b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//t//EN\r\nEND:VCALENDAR\r\n"


class FakeServer:
    """In-memory HTTP server. Records every request, answers from `files`."""

    def __init__(self):
        self.files: dict[str, bytes] = {
            FAMILY_URL: (FIXTURES / "family.ics").read_bytes(),
            RONJA_URL: EMPTY_CAL,
        }
        self.status: dict[str, int] = {}
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if url in self.status:
            return httpx.Response(self.status[url], content=b"error")
        if url in self.files:
            return httpx.Response(200, content=self.files[url], headers={"content-type": "text/calendar"})
        return httpx.Response(404, content=b"not found")

    def client(self) -> httpx.Client:
        return read_only_client(transport=httpx.MockTransport(self.handler))


@pytest.fixture(autouse=True)
def _clock():
    """The tests' calendar (fixtures/family.ics) is around NOW. The app reads the real clock in places
    (the inbox, push, rules), so every test runs as if it were NOW (the clock still moves)."""
    with time_machine.travel(NOW, tick=True):
        yield


@pytest.fixture
def server() -> FakeServer:
    return FakeServer()


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(database_url=f"sqlite:///{tmp_path / 'test.db'}", config=tmp_path / "none.yaml",
                    timezone="Europe/Copenhagen", sync_window_days=90, sync_lookback_days=0)


@pytest.fixture
def cfg(monkeypatch) -> CalendarConfig:
    monkeypatch.setenv("T_RONJA_BLOCKED", RONJA_BLOCKED_URL)
    monkeypatch.setenv("T_FAMILY_BLOCKED", FAMILY_BLOCKED_URL)
    return CalendarConfig.model_validate({
        "sources": [
            {"key": "family", "name": "Family", "url": FAMILY_URL},
            {"key": "ronja", "name": "Ronja", "url": RONJA_URL},
        ],
        "targets": [
            {"key": "ronja-blocked", "name": "Ronja blocked", "url_env": "T_RONJA_BLOCKED"},
            {"key": "family-blocked", "name": "Family blocked", "url_env": "T_FAMILY_BLOCKED"},
        ],
        "routes": [
            {"source": "family", "target": "ronja-blocked"},
            {"source": "ronja", "target": "family-blocked"},
        ],
    })


@pytest.fixture
def engine(settings, cfg):
    eng = make_engine(settings.database_url)
    init_db(eng)
    with session_scope(eng) as s:
        seed_from_config(s, cfg)
    return eng
