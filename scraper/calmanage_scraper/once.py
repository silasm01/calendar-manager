"""Scrape one time now and print the result.

    docker compose exec scraper python -m calmanage_scraper.once [--cells]

--cells also prints the text of each of your day cells (your own row only).

It saves a good result for the app, the same as the timer does.
"""

import logging
import os
import sys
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
    seen: list = []

    def scrape_and_keep():
        cells = scrape(cfg)
        seen.extend(cells)
        return cells

    runner = Runner(store, scrape_and_keep, cfg.colours, tz, os.environ.get("SCRAPER_EVENT_TITLE", "Arbejde"),
                    cfg.skip_words)
    print(f"employee ID: {cfg.employee_id!r}, periods: {cfg.periods}, "
          f"colours: {cfg.colours or 'not used'}, skip words: {cfg.skip_words}")
    ok = runner.run_once()
    if "--cells" in sys.argv or not ok:
        print("your day cells (date | colour | text):")
        for c in seen:
            colour = next((part.split(":", 1)[1].strip() for part in c.style.split(";")
                           if part.strip().startswith("--bgcolor")), "")
            print(f"  {c.element_id.split(';')[-1]} | {colour:28} | {c.text!r}")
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
