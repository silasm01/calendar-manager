"""Small HTTP service: scrapes on a timer and serves the shifts as iCalendar.

GET  /work.ics   the shifts from the last good scrape
GET  /status     JSON: last try, last success, last error, shift count
GET  /health     200 when the service runs
POST /run        scrape now (in the background)

Safety rules:
- A failed scrape never replaces the last good file. The app would
  otherwise think that shifts were deleted.
- If the last good scrape is older than SCRAPER_MAX_AGE_HOURS (default 24)
  or there was never one, /work.ics answers 503. The app then reports a
  failed sync (and a push after 3 in a row) instead of old data.
- With SCRAPER_TOKEN set, every request except /health needs
  ?token=<token> or "Authorization: Bearer <token>".
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import random
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

from .shifts import RawCell, parse_cells, to_ics

log = logging.getLogger("calmanage_scraper")


@dataclass
class Status:
    last_try: str | None = None
    last_success: str | None = None
    last_error: str | None = None
    shifts: int = 0
    running: bool = False


class Store:
    """The last good file and the status, on disk so a restart keeps them."""

    def __init__(self, data_dir: Path, max_age_hours: float):
        self.dir = data_dir
        self.dir.mkdir(parents=True, exist_ok=True)
        self.ics_path = self.dir / "work.ics"
        self.status_path = self.dir / "status.json"
        self.max_age = max_age_hours * 3600
        self.lock = threading.Lock()
        self.status = Status(**json.loads(self.status_path.read_text())) if self.status_path.exists() else Status()
        self.status.running = False

    def _save_status(self) -> None:
        tmp = self.status_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self.status)))
        tmp.replace(self.status_path)

    def save_success(self, ics: bytes, count: int, now: datetime) -> None:
        with self.lock:
            tmp = self.ics_path.with_suffix(".tmp")
            tmp.write_bytes(ics)
            tmp.replace(self.ics_path)  # atomic: readers never see half a file
            self.status.last_success = self.status.last_try = now.isoformat()
            self.status.last_error, self.status.shifts = None, count
            self._save_status()

    def save_failure(self, error: str, now: datetime) -> None:
        with self.lock:
            self.status.last_try, self.status.last_error = now.isoformat(), error[:500]
            self._save_status()

    def fresh_ics(self, now: datetime) -> tuple[bytes | None, str]:
        with self.lock:
            if not self.status.last_success or not self.ics_path.exists():
                return None, "no successful scrape yet" + (f": {self.status.last_error}" if self.status.last_error else "")
            age = now.timestamp() - datetime.fromisoformat(self.status.last_success).timestamp()
            if age > self.max_age:
                return None, f"last good scrape is {age / 3600:.0f} h old: {self.status.last_error or 'unknown error'}"
            return self.ics_path.read_bytes(), ""


Scraper = Callable[[], list[RawCell]]


class Runner:
    def __init__(self, store: Store, scraper: Scraper, colours: list[str] | None, tz: ZoneInfo, title: str,
                 skip_words: list[str] | None = None):
        self.store, self.scraper, self.colours, self.tz, self.title = store, scraper, colours, tz, title
        self.skip_words = skip_words
        self._lock = threading.Lock()

    def run_once(self, now: datetime | None = None) -> bool:
        if not self._lock.acquire(blocking=False):
            return False
        self.store.status.running = True
        try:
            cells = self.scraper()
            shifts = parse_cells(cells, self.tz, colours=self.colours, skip_words=self.skip_words)
            if not shifts and not cells:
                raise RuntimeError("the schedule page had no cells for this employee")
            now = now or datetime.now(timezone.utc)
            self.store.save_success(to_ics(shifts, title=self.title, scraped_at=now), len(shifts), now)
            log.info("scrape ok: %d shifts", len(shifts))
            return True
        except Exception as exc:  # noqa: BLE001
            lines = f"{type(exc).__name__}: {exc}".splitlines()
            reasons = [ln.strip(" -") for ln in lines[1:]
                       if any(k in ln for k in ("intercepts", "not visible", "not enabled", "disabled",
                                                "waiting for", "outside of the viewport"))]
            msg = " | ".join([lines[0]] + reasons[-3:])
            self.store.save_failure(msg, now or datetime.now(timezone.utc))
            log.warning("scrape failed: %s", msg)
            return False
        finally:
            self.store.status.running = False
            self._lock.release()

    def loop(self, interval_minutes: float) -> None:
        while True:
            self.run_once()
            # A little random spread, so the site does not see an exact clock.
            time.sleep(interval_minutes * 60 * random.uniform(0.9, 1.1))


def make_handler(store: Store, runner: Runner, token: str):
    class Handler(BaseHTTPRequestHandler):
        server_version = "calmanage-scraper"

        def log_message(self, fmt, *args):  # quieter, and never log query strings (token)
            log.debug("%s %s", self.command, urlparse(self.path).path)

        def _authorized(self) -> bool:
            if not token:
                return True
            q = parse_qs(urlparse(self.path).query).get("token", [""])[0]
            h = self.headers.get("Authorization", "")
            return hmac.compare_digest(q, token) or hmac.compare_digest(h, f"Bearer {token}")

        def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            path = urlparse(self.path).path
            if path == "/health":
                return self._send(200, b"ok", "text/plain")
            if not self._authorized():
                return self._send(401, b"token required", "text/plain")
            if path == "/work.ics":
                ics, reason = store.fresh_ics(datetime.now(timezone.utc))
                if ics is None:
                    return self._send(503, reason.encode(), "text/plain; charset=utf-8")
                return self._send(200, ics, "text/calendar; charset=utf-8",
                                  {"X-Scraped-At": store.status.last_success or ""})
            if path == "/status":
                return self._send(200, json.dumps(asdict(store.status)).encode(), "application/json")
            return self._send(404, b"not found", "text/plain")

        def do_POST(self):  # noqa: N802
            if urlparse(self.path).path != "/run":
                return self._send(404, b"not found", "text/plain")
            if not self._authorized():
                return self._send(401, b"token required", "text/plain")
            threading.Thread(target=runner.run_once, daemon=True).start()
            return self._send(202, b"started", "text/plain")

    return Handler


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    from .samesystem import SameSystemConfig, scrape

    cfg = SameSystemConfig.from_env()
    tz = ZoneInfo(os.environ.get("CALMANAGE_TIMEZONE", "Europe/Copenhagen"))
    store = Store(Path(os.environ.get("SCRAPER_DATA_DIR", "/data")),
                  float(os.environ.get("SCRAPER_MAX_AGE_HOURS", "24")))
    runner = Runner(store, lambda: scrape(cfg), cfg.colours, tz, os.environ.get("SCRAPER_EVENT_TITLE", "Arbejde"),
                    cfg.skip_words)
    interval = float(os.environ.get("SCRAPER_INTERVAL_MINUTES", "60"))
    threading.Thread(target=runner.loop, args=(interval,), daemon=True).start()
    port = int(os.environ.get("SCRAPER_PORT", "8080"))
    log.info("scraper listening on :%d, scrape every %.0f min", port, interval)
    ThreadingHTTPServer(("0.0.0.0", port), make_handler(store, runner, os.environ.get("SCRAPER_TOKEN", ""))).serve_forever()


if __name__ == "__main__":
    main()
