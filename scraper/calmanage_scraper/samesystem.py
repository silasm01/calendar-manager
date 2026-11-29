"""Read the work schedule from SameSystem with a headless browser.

This only reads. It logs in, opens "Vagtplan → Hele perioden", reads the
current period and the next ones, and returns the raw cells. It never
writes to any calendar.

The selectors come from the old workscrape.py. Fixes:
- no fixed date: the next period is the first day of each next month,
- the employee ID and the shift colours are settings,
- the browser waits for each page before it reads.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .shifts import RawCell

log = logging.getLogger(__name__)


@dataclass
class SameSystemConfig:
    email: str
    password: str
    employee_id: str
    login_url: str = "https://in.samesystem.com/login"
    periods: int = 2                       # current period + next ones
    colours: list[str] = field(default_factory=lambda: ["#91F073", "#55AB43"])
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
            colours=colours or ["#91F073", "#55AB43"],
            headless=os.environ.get("SCRAPER_HEADLESS", "true").lower() not in ("0", "false", "no"),
            debug_dir=Path(debug) if debug else None,
        )


def first_of_month_after(today: date, months: int) -> date:
    y, m = divmod(today.month - 1 + months, 12)
    return date(today.year + y, m + 1, 1)


class RowNotFound(RuntimeError):
    pass


def _read_period(page, employee_id: str, timeout_ms: int = 30_000) -> list[RawCell]:
    selector = f"tr[data-user='{employee_id}'].cal-row"
    try:
        row = page.wait_for_selector(selector, state="attached", timeout=timeout_ms)
    except Exception as exc:  # noqa: BLE001
        # Say what the page has, so a wrong ID or a changed page is easy to see.
        # Only IDs and counts: no names or shift details.
        try:
            ids = page.eval_on_selector_all("tr[data-user]", "els => els.map(e => e.getAttribute('data-user'))")
            cal_rows = page.eval_on_selector_all("tr.cal-row", "els => els.length")
            path = page.evaluate("location.pathname")
        except Exception:  # noqa: BLE001
            ids, cal_rows, path = [], "?", "?"
        shown = ", ".join(sorted({str(i) for i in ids if i})[:15]) or "none"
        raise RowNotFound(
            f"no row for employee {employee_id!r} on {path}: {cal_rows} schedule rows, "
            f"employee IDs on the page: {shown}"
        ) from exc
    cells = []
    for div in row.query_selector_all("div"):
        cells.append(RawCell(element_id=div.get_attribute("id") or "",
                             text=div.inner_text() or "",
                             style=div.get_attribute("style") or ""))
    return cells


def scrape(cfg: SameSystemConfig, today: date | None = None) -> list[RawCell]:
    from playwright.sync_api import sync_playwright

    today = today or date.today()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=cfg.headless, args=["--no-sandbox", "--disable-dev-shm-usage"])
        page = browser.new_page()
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
            log.info("period 1: %d cells", len(cells))
            for k in range(1, cfg.periods):
                target = first_of_month_after(today, k)
                page.click("id=page.calendar.header.navigation")
                page.click("data-test-id=component.calendar.nextMonth")
                page.click(f"data-test-id=component.calendar.day-{target.isoformat()}")
                page.wait_for_load_state("networkidle")
                more = _read_period(page, cfg.employee_id, cfg.timeout_ms)
                log.info("period %d (from %s): %d cells", k + 1, target, len(more))
                cells += more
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
