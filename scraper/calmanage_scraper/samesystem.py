"""Read the work schedule from SameSystem with a headless browser.

This only reads. It logs in, opens "Vagtplan → Hele perioden", reads the
current period and the next ones, and returns the raw cells. It never
writes to any calendar.

It uses the new schedule page (2026, /schedule/v2/...): each day of your
row is a div with data-user-id and data-date, and the "next" button opens
the next period. Shifts are cells with a time range ("16:00 - 20:00");
cells such as "Fridag" are skipped.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from .shifts import DEFAULT_SKIP_WORDS, RawCell

log = logging.getLogger(__name__)


@dataclass
class SameSystemConfig:
    email: str
    password: str
    employee_id: str
    login_url: str = "https://in.samesystem.com/login"
    periods: int = 2                       # current period + next ones
    colours: list[str] = field(default_factory=list)          # empty: do not filter by colour
    skip_words: list[str] = field(default_factory=lambda: list(DEFAULT_SKIP_WORDS))
    headless: bool = True
    timeout_ms: int = 30_000
    debug_dir: Path | None = None          # screenshot on failure

    @classmethod
    def from_env(cls) -> "SameSystemConfig":
        missing = [k for k in ("SAMESYSTEM_EMAIL", "SAMESYSTEM_PASSWORD", "SAMESYSTEM_EMPLOYEE_ID")
                   if not os.environ.get(k)]
        if missing:
            raise RuntimeError(f"missing settings: {', '.join(missing)}")
        colours = [c.strip().strip("'\"") for c in os.environ.get("SAMESYSTEM_SHIFT_COLOURS", "").strip("'\"").split(",")
                   if c.strip().strip("'\"")]
        debug = os.environ.get("SCRAPER_DEBUG_DIR", "/data")
        return cls(
            email=os.environ["SAMESYSTEM_EMAIL"],
            password=os.environ["SAMESYSTEM_PASSWORD"],
            # Docker keeps quotes in env_file values; remove them.
            employee_id=os.environ["SAMESYSTEM_EMPLOYEE_ID"].strip().strip("'\"").strip(),
            login_url=os.environ.get("SAMESYSTEM_LOGIN_URL", "https://in.samesystem.com/login"),
            periods=max(1, min(6, int(os.environ.get("SAMESYSTEM_PERIODS", "2")))),
            colours=colours,
            skip_words=[w.strip() for w in os.environ["SAMESYSTEM_SKIP_WORDS"].split(",") if w.strip()]
            if os.environ.get("SAMESYSTEM_SKIP_WORDS") else list(DEFAULT_SKIP_WORDS),
            headless=os.environ.get("SCRAPER_HEADLESS", "true").lower() not in ("0", "false", "no"),
            debug_dir=Path(debug) if debug else None,
        )


def first_of_month_after(today: date, months: int) -> date:
    y, m = divmod(today.month - 1 + months, 12)
    return date(today.year + y, m + 1, 1)


class RowNotFound(RuntimeError):
    pass


CELL_JS = """els => els.map(e => ({
  date: e.getAttribute('data-date'),
  text: (e.innerText || '').trim(),
  style: (e.firstElementChild && e.firstElementChild.getAttribute('style')) || e.getAttribute('style') || ''
}))"""


def _cell_selector(employee_id: str, day: str | None = None) -> str:
    sel = f"[data-user-id='{employee_id}'][data-date]"
    return sel.replace("[data-date]", f"[data-date='{day}']") if day else sel


def _read_period(page, employee_id: str, timeout_ms: int = 30_000, first_day: str | None = None) -> list[RawCell]:
    """Read the day cells of your row. With first_day, wait until that day is shown."""
    try:
        page.wait_for_selector(_cell_selector(employee_id, first_day), state="attached", timeout=timeout_ms)
    except Exception as exc:  # noqa: BLE001
        # Say what the page has, so a wrong ID or a changed page is easy to see.
        # Only IDs and counts: no names or shift details.
        try:
            ids = page.eval_on_selector_all("[data-user-id]", "els => els.map(e => e.getAttribute('data-user-id'))")
            days = page.eval_on_selector_all("[data-date]", "els => els.length")
            path = page.evaluate("location.pathname")
        except Exception:  # noqa: BLE001
            ids, days, path = [], "?", "?"
        shown = ", ".join(sorted({str(i) for i in ids if i})[:15]) or "none"
        what = f"day {first_day}" if first_day else "any day"
        raise RowNotFound(
            f"no cell for employee {employee_id!r} ({what}) on {path}: {days} day cells, "
            f"employee IDs on the page: {shown}"
        ) from exc
    page.wait_for_timeout(1500)  # let the rest of the grid draw
    rows = page.eval_on_selector_all(_cell_selector(employee_id), CELL_JS)
    by_date = {}
    for r in rows:
        if r.get("date"):
            by_date[r["date"]] = RawCell(element_id=f"cell;{r['date']}", text=r.get("text") or "",
                                         style=r.get("style") or "")
    return [by_date[d] for d in sorted(by_date)]


_FULL_DATE = re.compile(r"(/calendar/full/)\d{4}-\d{2}-\d{2}(/|$)")


def period_url(url: str, day: str) -> str | None:
    """The schedule address shows the period that contains the date in it."""
    new, n = _FULL_DATE.subn(lambda m: f"{m.group(1)}{day}{m.group(2)}", url, count=1)
    return new if n else None


def _open_period(page, day: str, timeout_ms: int) -> None:
    """Open the period that starts with `day`: by address, else with the button."""
    url = period_url(page.url, day)
    if url:
        page.goto(url)
        page.wait_for_load_state("networkidle")
        return
    # Fallback: the "next" button. Close popups first; then click even if
    # something covers it.
    page.keyboard.press("Escape")
    page.click("[data-test-id='page.calendar.header.navigation.next']", timeout=timeout_ms, force=True)


def scrape(cfg: SameSystemConfig, today: date | None = None) -> list[RawCell]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=cfg.headless, args=["--no-sandbox", "--disable-dev-shm-usage"])
        page = browser.new_page(viewport={"width": 1600, "height": 1000})
        page.set_default_timeout(cfg.timeout_ms)
        try:
            page.goto(cfg.login_url)
            page.fill('input[name="user_session[email]"]', cfg.email)
            page.fill('input[name="user_session[password]"]', cfg.password)
            page.click("button[type=submit]")
            page.wait_for_load_state("networkidle")

            page.hover("text=Vagtplan")
            page.click("text=Hele perioden")
            page.wait_for_load_state("networkidle")

            cells = _read_period(page, cfg.employee_id, cfg.timeout_ms)
            if not cells:
                raise RowNotFound("the schedule has no day cells for this employee")
            log.info("period 1: %d days (%s to %s)", len(cells), cells[0].element_id[5:], cells[-1].element_id[5:])
            seen = {c.element_id for c in cells}
            for k in range(1, cfg.periods):
                last = date.fromisoformat(cells[-1].element_id.split(";")[-1])
                next_day = (last + timedelta(days=1)).isoformat()
                _open_period(page, next_day, cfg.timeout_ms)
                more = _read_period(page, cfg.employee_id, cfg.timeout_ms, first_day=next_day)
                new = [c for c in more if c.element_id not in seen]
                log.info("period %d: %d new days (from %s)", k + 1, len(new), next_day)
                seen.update(c.element_id for c in new)
                cells += new
            return cells
        except Exception:
            if cfg.debug_dir:
                try:
                    cfg.debug_dir.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(cfg.debug_dir / "last-error.png"), full_page=True)
                except Exception:  # noqa: BLE001
                    pass
            raise
        finally:
            browser.close()
