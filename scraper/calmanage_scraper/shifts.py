"""Turn raw SameSystem cells into shifts, and shifts into an iCalendar file.

These functions have no browser code, so they are easy to test.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

# A time range: "16:00 - 20:00", "16.00-20.00", "16:00 – 20:00", or two times
# with only a space or a line break between them ("09:45 16:00", the new page).
_TIME = re.compile(r"(?<![\d:.])(\d{1,2})[:.](\d{2})\s*(?:[-–—]|til)?\s*(\d{1,2})[:.](\d{2})(?![\d:])")
_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})\s*$")


@dataclass(frozen=True)
class RawCell:
    """One day cell of your row, as the browser sees it."""

    element_id: str      # ends with the date, for example "cell;2026-12-04"
    text: str            # for example "16:00 - 20:00\nKasse" or "Fridag"
    style: str = ""      # inline style of the cell (has the colour)


@dataclass(frozen=True)
class Shift:
    start: datetime      # aware, UTC
    end: datetime        # aware, UTC
    note: str = ""


class ParseError(ValueError):
    pass


DEFAULT_SKIP_WORDS = ["Fridag", "Ferie", "Syg", "Sygdom", "Afspadsering", "Fravær", "Fri"]


def _date_of(cell: RawCell) -> date:
    m = _DATE.search(cell.element_id.split(";")[-1])
    if not m:
        raise ParseError(f"no date in id {cell.element_id!r}")
    return date.fromisoformat(m.group(1))


def _skipped(text: str, skip_words: list[str]) -> bool:
    words = set(re.findall(r"[\wæøåÆØÅ]+", text.casefold()))
    return any(w.casefold() in words for w in skip_words)


def parse_cell(cell: RawCell, tz: ZoneInfo) -> list[Shift]:
    """All time ranges in one day cell (a day can have two shifts)."""
    day = _date_of(cell)
    ranges = list(_TIME.finditer(cell.text))
    if not ranges:
        raise ParseError(f"no time in cell text {cell.text!r}")
    out = []
    for m in ranges:
        h1, m1, h2, m2 = (int(x) for x in m.groups())
        if not (h1 < 24 and h2 <= 24 and m1 < 60 and m2 < 60):
            raise ParseError(f"bad time in {cell.text!r}")
        start = datetime.combine(day, time(h1, m1), tzinfo=tz)
        end_day = day
        if h2 == 24:
            h2, end_day = 0, day + timedelta(days=1)
        end = datetime.combine(end_day, time(h2, m2), tzinfo=tz)
        if end <= start:
            end += timedelta(days=1)  # night shift: ends the next day
        rest = _TIME.sub("", cell.text)
        lines = [ln.strip() for ln in rest.splitlines() if ln.strip()]
        out.append(Shift(start.astimezone(timezone.utc), end.astimezone(timezone.utc), " · ".join(lines)[:200]))
    return out


def _has_colour(cell: RawCell, colours: list[str]) -> bool:
    style = cell.style.lower().replace(" ", "")
    return any(c.lower().replace(" ", "") in style for c in colours)


def parse_cells(cells: list[RawCell], tz: ZoneInfo, *, colours: list[str] | None = None,
                skip_words: list[str] | None = None) -> list[Shift]:
    """Every shift, sorted, without duplicates.

    A cell is a shift when it has a time range ("16:00 - 20:00") and none of
    the skip words ("Fridag", "Ferie", ...). With colours set, only cells
    with one of those colours count, and a coloured cell without a time is
    an error. One bad cell fails all: a half-read schedule would make the
    app think shifts were deleted.
    """
    skip = DEFAULT_SKIP_WORDS if skip_words is None else skip_words
    shifts: set[Shift] = set()
    timed = 0
    unknown: list[str] = []
    for c in cells:
        if not c.text.strip():
            continue
        has_time = bool(_TIME.search(c.text))
        timed += has_time
        if _skipped(c.text, skip):
            continue
        if colours and not _has_colour(c, colours):
            unknown.append(c.text.splitlines()[0][:30])
            continue
        if colours:
            shifts.update(parse_cell(c, tz))
        elif has_time:
            shifts.update(parse_cell(c, tz))
        else:
            unknown.append(c.text.splitlines()[0][:30])
    if colours and timed and not shifts:
        raise ParseError(
            f"{timed} cells have times, but none has the colours {colours}. "
            "SameSystem changed its colours: remove SAMESYSTEM_SHIFT_COLOURS from .env"
        )
    if not shifts and unknown:
        # Maybe SameSystem changed the time format or the colours. Do not
        # report "no shifts": the app would delete all your shifts.
        raise ParseError(f"no shifts found, and {len(unknown)} cells have text that is not a shift or a "
                         f"skip word, for example {unknown[0]!r}. Run: python -m calmanage_scraper.once --cells")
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
