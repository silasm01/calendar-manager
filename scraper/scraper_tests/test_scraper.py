import json
import threading
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from zoneinfo import ZoneInfo

import icalendar
import pytest

from calmanage_scraper.samesystem import first_of_month_after
from calmanage_scraper.server import Runner, Store, make_handler
from calmanage_scraper.shifts import ParseError, RawCell, parse_cell, parse_cells, to_ics

TZ = ZoneInfo("Europe/Copenhagen")
GREEN = "background-color: #91F073; width: 40px"
OTHER = "background-color: #DDDDDD"


def cell(day, text, style=GREEN):
    return RawCell(element_id=f"cell;{day}", text=text, style=style)


def test_parse_normal_shift_in_local_time():
    (s,) = parse_cell(cell("2026-12-04", "16:00 - 21:00\nKasse"), TZ)
    assert s.start == datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)
    assert s.end == datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc)
    assert s.note == "Kasse"


def test_parse_summer_time():
    (s,) = parse_cell(cell("2026-06-04", "08:00-12:30"), TZ)
    assert s.start.hour == 6 and s.end == datetime(2026, 6, 4, 10, 30, tzinfo=timezone.utc)


def test_night_shift_ends_next_day():
    (s,) = parse_cell(cell("2026-12-04", "22:00 - 06:00"), TZ)
    assert s.end - s.start == timedelta(hours=8)
    assert s.end.astimezone(TZ).date() == date(2026, 12, 5)


def test_new_page_cells_shifts_and_days_off():
    cells = [cell("2026-12-04", "16:00 - 21:00\nKasse", ""), cell("2026-12-05", "Fridag", ""),
             cell("2026-12-06", "", ""), cell("2026-12-07", "Ferie", ""),
             cell("2026-12-08", "Afspadsering\n08:00 - 16:00", ""),
             cell("2026-12-09", "07:00 - 11:00\n17:00 - 21:00", ""),       # two shifts on one day
             cell("2026-12-04", "16:00 - 21:00\nKasse", "")]              # duplicate
    shifts = parse_cells(cells, TZ)
    assert [(s.start.astimezone(TZ).strftime("%d %H:%M"), s.end.astimezone(TZ).strftime("%H:%M")) for s in shifts] == [
        ("04 16:00", "21:00"), ("09 07:00", "11:00"), ("09 17:00", "21:00")]


def test_skip_words_can_be_changed():
    shifts = parse_cells([cell("2026-12-08", "Afspadsering 08:00 - 16:00", "")], TZ, skip_words=["Fridag"])
    assert len(shifts) == 1


def test_old_colour_filter_still_works_and_warns_when_colours_changed():
    cells = [cell("2026-12-04", "16:00 - 21:00"), cell("2026-12-05", "Fri", OTHER), cell("2026-12-06", "")]
    assert len(parse_cells(cells, TZ, colours=["#91f073", "#55AB43"])) == 1
    # Colours that no cell has: never "0 shifts", always an error.
    with pytest.raises(ParseError, match="no shifts found"):
        parse_cells([cell("2026-12-04", "Arbejde 16-20", "--bgcolor: red")], TZ, colours=["#91F073"])
    with pytest.raises(ParseError, match="remove SAMESYSTEM_SHIFT_COLOURS"):
        parse_cells([cell("2026-12-04", "16:00 - 21:00", "--bgcolor: rgba(80, 90, 204, 0.3)")], TZ,
                    colours=["#91F073"])
    # A coloured cell without a time is an error (skip words are skipped first).
    with pytest.raises(ParseError):
        parse_cells([cell("2026-12-07", "Kursus")], TZ, colours=["#91F073"])
    assert parse_cells([cell("2026-12-08", "Afspadsering")], TZ, colours=["#91F073"]) == []
    with pytest.raises(ParseError):
        parse_cell(RawCell("no-date", "10:00-11:00", GREEN), TZ)


def test_ics_is_valid_and_uids_are_stable():
    shifts = parse_cells([cell("2026-12-04", "16:00 - 21:00\nKasse, bag"),
                          cell("2026-11-30", "16:00 - 20:00")], TZ)
    a = to_ics(shifts, scraped_at=datetime(2026, 11, 29, tzinfo=timezone.utc))
    b = to_ics(shifts, scraped_at=datetime(2026, 11, 30, tzinfo=timezone.utc))
    cal = icalendar.Calendar.from_ical(a)
    evs = list(cal.walk("VEVENT"))
    assert [str(e["SUMMARY"]) for e in evs] == ["Arbejde", "Arbejde"]
    assert str(evs[1]["DESCRIPTION"]) == "Kasse, bag"
    uids = lambda data: [str(e["UID"]) for e in icalendar.Calendar.from_ical(data).walk("VEVENT")]  # noqa: E731
    assert uids(a) == uids(b)


def test_first_of_month_after():
    assert first_of_month_after(date(2026, 11, 29), 1) == date(2026, 12, 1)
    assert first_of_month_after(date(2026, 12, 15), 1) == date(2027, 1, 1)
    assert first_of_month_after(date(2026, 12, 15), 2) == date(2027, 2, 1)


# ---------- runner and store ----------

def make(tmp_path, scraper, max_age=24):
    store = Store(tmp_path, max_age)
    return store, Runner(store, scraper, None, TZ, "Arbejde")


def test_failed_scrape_keeps_last_good_file(tmp_path):
    good = [cell("2026-12-04", "16:00 - 21:00")]
    calls = {"n": 0}

    def scraper():
        calls["n"] += 1
        if calls["n"] > 1:
            raise TimeoutError("login page did not load")
        return good

    store, runner = make(tmp_path, scraper)
    now = datetime(2026, 11, 29, 12, tzinfo=timezone.utc)
    assert runner.run_once(now) is True
    first = store.ics_path.read_bytes()
    assert runner.run_once(now + timedelta(hours=1)) is False
    assert store.ics_path.read_bytes() == first
    ics, reason = store.fresh_ics(now + timedelta(hours=2))
    assert ics == first and reason == ""
    assert "TimeoutError" in store.status.last_error


def test_stale_or_missing_file_is_refused(tmp_path):
    store, runner = make(tmp_path, lambda: (_ for _ in ()).throw(RuntimeError("bad password")))
    now = datetime(2026, 11, 29, 12, tzinfo=timezone.utc)
    runner.run_once(now)
    ics, reason = store.fresh_ics(now)
    assert ics is None and "bad password" in reason

    store2, runner2 = make(tmp_path / "b", lambda: [cell("2026-12-04", "16:00 - 21:00")], max_age=24)
    runner2.run_once(now)
    assert store2.fresh_ics(now + timedelta(hours=23))[0] is not None
    ics, reason = store2.fresh_ics(now + timedelta(hours=25))
    assert ics is None and "25 h old" in reason


def test_bad_cell_is_a_failure_not_an_empty_schedule(tmp_path):
    store, runner = make(tmp_path, lambda: [cell("2026-12-04", "???")])
    assert runner.run_once() is False
    assert store.fresh_ics(datetime.now(timezone.utc))[0] is None


def test_status_survives_restart(tmp_path):
    store, runner = make(tmp_path, lambda: [cell("2026-12-04", "16:00 - 21:00")])
    runner.run_once()
    again = Store(tmp_path, 24)
    assert again.status.shifts == 1 and again.status.last_success


# ---------- HTTP ----------

@pytest.fixture
def served(tmp_path):
    store, runner = make(tmp_path, lambda: [cell("2099-12-04", "16:00 - 21:00")])
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(store, runner, token="s3cret"))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", runner
    srv.shutdown()


def get(url, token=None, method="GET"):
    req = urllib.request.Request(url, method=method)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_http_endpoints(served):
    base, runner = served
    assert get(base + "/health") == (200, b"ok")
    assert get(base + "/work.ics")[0] == 401
    code, body = get(base + "/work.ics", "s3cret")
    assert code == 503 and b"no successful scrape yet" in body
    runner.run_once()
    code, body = get(base + "/work.ics?token=s3cret")
    assert code == 200 and b"BEGIN:VCALENDAR" in body
    status = json.loads(get(base + "/status", "s3cret")[1])
    assert status["shifts"] == 1 and status["last_error"] is None
    assert get(base + "/run", "s3cret", method="POST")[0] == 202


def test_config_strips_quotes(monkeypatch):
    from calmanage_scraper.samesystem import SameSystemConfig
    monkeypatch.setenv("SAMESYSTEM_EMAIL", "a@b.c")
    monkeypatch.setenv("SAMESYSTEM_PASSWORD", "x")
    monkeypatch.setenv("SAMESYSTEM_EMPLOYEE_ID", ' "755438" ')
    monkeypatch.setenv("SAMESYSTEM_SHIFT_COLOURS", '"#91F073,#55AB43"')
    cfg = SameSystemConfig.from_env()
    assert cfg.employee_id == "755438" and cfg.colours == ["#91F073", "#55AB43"]
    monkeypatch.delenv("SAMESYSTEM_SHIFT_COLOURS")
    cfg = SameSystemConfig.from_env()
    assert cfg.colours == [] and "Fridag" in cfg.skip_words


def test_row_not_found_lists_ids_on_the_page():
    from calmanage_scraper.samesystem import RowNotFound, _read_period

    class Page:
        def wait_for_selector(self, *a, **k):
            raise TimeoutError("Timeout 30000ms exceeded")

        def eval_on_selector_all(self, sel, js):
            return ["111", "222"] if "data-user-id" in sel else 56

        def evaluate(self, js):
            return "/schedule/v2"

    with pytest.raises(RowNotFound, match=r"no cell for employee '755438' \(any day\) on /schedule/v2: 56 day cells, "
                                          r"employee IDs on the page: 111, 222"):
        _read_period(Page(), "755438", 10)


def test_read_period_on_new_page_structure():
    from calmanage_scraper.samesystem import _read_period

    class Page:
        waited = []

        def wait_for_selector(self, sel, **k):
            self.waited.append(sel)

        def wait_for_timeout(self, ms):
            pass

        def eval_on_selector_all(self, sel, js):
            assert sel == "[data-user-id='755438'][data-date]"
            return [{"date": "2026-11-10", "text": "Fridag", "style": "--bgcolor: rgba(80, 90, 204, 0.3)"},
                    {"date": "2026-11-09", "text": "16:00 - 20:00", "style": ""},
                    {"date": "2026-11-09", "text": "16:00 - 20:00", "style": ""}]

    page = Page()
    cells = _read_period(page, "755438", 10, first_day="2026-12-07")
    assert page.waited == ["[data-user-id='755438'][data-date='2026-12-07']"]
    assert [c.element_id for c in cells] == ["cell;2026-11-09", "cell;2026-11-10"]
    assert len(parse_cells(cells, TZ)) == 1


def test_period_url():
    from calmanage_scraper.samesystem import period_url
    base = "https://in.samesystem.com/c338d32839/schedule/v2/calendar/full/2026-11-29/employees"
    assert period_url(base, "2026-12-07") == base.replace("2026-11-29", "2026-12-07")
    assert period_url(base + "?x=1", "2026-12-07").endswith("/full/2026-12-07/employees?x=1")
    assert period_url("https://in.samesystem.com/other/page", "2026-12-07") is None


@pytest.mark.parametrize("text, expect", [
    ("09:45 16:00", ("09:45", "16:00")),          # the new SameSystem page
    ("09:45\n16:00", ("09:45", "16:00")),
    ("09:45\t16:00\nKasse", ("09:45", "16:00")),
    ("16:00 - 20:00", ("16:00", "20:00")),
    ("16.00–20.00", ("16:00", "20:00")),
    ("8:00 til 12:00", ("08:00", "12:00")),
])
def test_time_formats(text, expect):
    (s,) = parse_cell(cell("2026-12-04", text, ""), TZ)
    assert (s.start.astimezone(TZ).strftime("%H:%M"), s.end.astimezone(TZ).strftime("%H:%M")) == expect


def test_space_format_two_shifts_and_lone_time_is_ignored():
    shifts = parse_cells([cell("2026-12-04", "07:00 11:00\n17:00 21:00", ""),
                          cell("2026-12-05", "09:45 16:00\n06:15", "")], TZ)
    assert len(shifts) == 3
    assert parse_cells([cell("2026-12-06", "Fridag 07:24", "")], TZ) == []
