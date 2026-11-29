"""Turn raw SameSystem cells into shifts, and shifts into an iCalendar file.

These functions have no browser code, so they are easy to test.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

_TIME = re.compile(r"(\d{1,2})[:.](\d{2})\s*[-–]\s*(\d{1,2})[:.](\d{2})")
_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})\s*$")


@dataclass(frozen=True)
class RawCell:
    """One calendar cell as the browser sees it."""

    element_id: str      # for example "shift;12345;2026-12-04"
    text: str            # for example "16:00 - 20:00\nKasse"
    style: str           # inline style, has the cell colour


@dataclass(frozen=True)
class Shift:
    start: datetime      # aware, UTC
    end: datetime        # aware, UTC
    note: str = ""


class ParseError(ValueError):
    pass


def is_real_shift(cell: RawCell, colours: list[str]) -> bool:
    if not cell.text.strip():
        return False
    style = cell.style.lower().replace(" ", "")
    return any(c.lower() in style for c in colours)


def parse_cell(cell: RawCell, tz: ZoneInfo) -> Shift:
    m_date = _DATE.search(cell.element_id.split(";")[-1])
    if not m_date:
        raise ParseError(f"no date in id {cell.element_id!r}")
    m_time = _TIME.search(cell.text)
    if not m_time:
        raise ParseError(f"no time in cell text {cell.text!r}")
    day = date.fromisoformat(m_date.group(1))
    h1, m1, h2, m2 = (int(x) for x in m_time.groups())
    if not (h1 < 24 and h2 <= 24 and m1 < 60 and m2 < 60):
        raise ParseError(f"bad time in {cell.text!r}")
    start = datetime.combine(day, time(h1, m1), tzinfo=tz)
    end_day = day
    if h2 == 24:
        h2, end_day = 0, day + timedelta(days=1)
    end = datetime.combine(end_day, time(h2, m2), tzinfo=tz)
    if end <= start:
        end += timedelta(days=1)  # night shift: ends the next day
    lines = [ln.strip() for ln in cell.text.splitlines()[1:] if ln.strip()]
    return Shift(start.astimezone(timezone.utc), end.astimezone(timezone.utc), " · ".join(lines)[:200])


def parse_cells(cells: list[RawCell], colours: list[str], tz: ZoneInfo) -> list[Shift]:
    """Every real shift, sorted, without duplicates. One bad cell fails all:
    a half-read schedule would make the app think shifts were deleted."""
    shifts = {parse_cell(c, tz) for c in cells if is_real_shift(c, colours)}
    return sorted(shifts, key=lambda s: (s.start, s.end))


def _ics_text(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", r"\;").replace(",", r"\,").replace("\n", r"\n")


def _fold(line: str) -> str:
    """Fold long lines at 75 octets (RFC 5545)."""
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    out, cur = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(cur) + len(b) > (75 if not out else 74):
            out.append(cur.decode("utf-8"))
            cur = b""
        cur += b
    out.append(cur.decode("utf-8"))
    return "\r\n ".join(out)


def to_ics(shifts: list[Shift], *, title: str = "Arbejde", scraped_at: datetime | None = None) -> bytes:
    stamp = (scraped_at or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//calmanage//samesystem-scraper//EN",
             "CALSCALE:GREGORIAN", f"X-WR-CALNAME:{_ics_text(title)}"]
    for s in shifts:
        st, en = s.start.strftime("%Y%m%dT%H%M%SZ"), s.end.strftime("%Y%m%dT%H%M%SZ")
        uid = "shift-" + hashlib.sha256(f"{st}|{en}".encode()).hexdigest()[:20] + "@calmanage"
        lines += ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{stamp}", f"DTSTART:{st}", f"DTEND:{en}",
                  f"SUMMARY:{_ics_text(title)}"]
        if s.note:
            lines.append(f"DESCRIPTION:{_ics_text(s.note)}")
        lines += ["TRANSP:OPAQUE", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return ("\r\n".join(_fold(ln) for ln in lines) + "\r\n").encode("utf-8")
