"""Scrape one time now and print the result.

    docker compose exec scraper python -m calmanage_scraper.once

It saves a good result for the app, the same as the timer does.
"""

import logging
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from .samesystem import SameSystemConfig, scrape
from .server import Runner, Store


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    cfg = SameSystemConfig.from_env()
    tz = ZoneInfo(os.environ.get("CALMANAGE_TIMEZONE", "Europe/Copenhagen"))
    store = Store(Path(os.environ.get("SCRAPER_DATA_DIR", "/data")),
                  float(os.environ.get("SCRAPER_MAX_AGE_HOURS", "24")))
    runner = Runner(store, lambda: scrape(cfg), cfg.colours, tz, os.environ.get("SCRAPER_EVENT_TITLE", "Arbejde"),
                    cfg.skip_words)
    print(f"employee ID: {cfg.employee_id!r}, periods: {cfg.periods}, "
          f"colours: {cfg.colours or 'not used'}, skip words: {cfg.skip_words}")
    ok = runner.run_once()
    if ok:
        print(f"OK: {store.status.shifts} shifts saved")
        from datetime import datetime, timezone
        text = (store.dir / "work.ics").read_text()
        starts = [ln[8:] for ln in text.splitlines() if ln.startswith("DTSTART:")]
        ends = [ln[6:] for ln in text.splitlines() if ln.startswith("DTEND:")]
        for a, b in list(zip(starts, ends))[:60]:
            st = datetime.strptime(a, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).astimezone(tz)
            en = datetime.strptime(b, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).astimezone(tz)
            print(f"  {st:%a %d %b %H:%M}-{en:%H:%M}")
    else:
        print(f"FAILED: {store.status.last_error}")
        if cfg.debug_dir:
            print(f"screenshot: {cfg.debug_dir / 'last-error.png'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
