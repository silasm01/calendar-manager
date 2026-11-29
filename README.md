# calmanage

calmanage shares "busy" time between calendars. You decide for each event
if it is shared, and how much the other calendar shows.

This is a rewrite of [calendar-manager](https://github.com/silasm01/calendar-manager).

## Status: all five phases done

| Works now | Comes later |
| --- | --- |
| ICS sources (for example Google Calendar secret addresses) | |
| Recurring events, moved and deleted occurrences, all-day events | |
| Background sync every 10 minutes | |
| Work shifts from SameSystem (scraper container) | |
| Web UI: inbox, event details, week view, settings | |
| Share or skip one event or a whole series; privacy level; buffers | |
| Changed events update their copy automatically, unless the new time overlaps a shared event or a protected source (work) | |
| Deleted events get their copy deleted | |
| Login (one user), API token, read-only import from the old app | |
| Installable app (PWA) with offline start; Web Push with Share/Skip buttons, summaries and quiet hours | |
| Rules: share, skip or "ask me" by calendar, title words, all-day, repeats, free/busy, weekday, time of day and length; first match wins; preview, log and undo | |

## Write safety

calmanage cannot change a calendar by accident:

1. All reads use an HTTP client that refuses `PUT`, `POST`, `DELETE` and
   every other method that can change data.
2. Every change to a target is first a **planned write** in the database,
   with the exact iCalendar text. You can see them on the Settings page or
   with `calmanage planned --payload`.
3. A planned write is sent only when **both** locks are open:
   `CALMANAGE_WRITE_MODE=live` **and** `allow_writes: true` on the target.
   The default is `dry-run` and `allow_writes: false`.
4. A write planned in dry-run mode is never sent later, also not after you
   switch to live mode. To go live, open both locks and run
   `calmanage replan`: this plans a new write for every shared event.

The legacy import reads the old blocked calendars with `GET` only, and
opens the old SQLite file read-only.

## Set up

```sh
cp .env.example .env              # fill in the feed URLs
cp config.example.yaml config.yaml
pip install -e ".[dev]"
(cd frontend && npm ci && npm run build)   # builds the web UI into the package
calmanage set-password            # the login password
calmanage check                   # checks config and environment
calmanage sync                    # one sync now
calmanage events --state new      # list events that need a decision
calmanage serve                   # web UI and API on http://127.0.0.1:8000 + background sync
calmanage planned                 # what dry-run mode did not send
```

For UI work, run `calmanage serve` and `cd frontend && npm run dev`. Vite
sends `/api` calls to port 8000.

With Docker:

```sh
docker compose up -d --build
docker compose exec calmanage calmanage set-password
curl http://127.0.0.1:8000/health
```

Put it behind your reverse proxy with HTTPS. The session cookie is marked
`Secure` when the proxy sends `X-Forwarded-Proto: https`.

### Import decisions from the old app (read-only)

Set `LEGACY_FAMILY_BLOCKED_URL` and `LEGACY_RONJA_BLOCKED_URL` in `.env`,
copy the old `calmanage.db` next to the project, then:

```sh
calmanage sync
calmanage import-legacy --old-db old-calmanage.db
```

The import marks events as shared, changed or skipped, and copies the
old buffers and privacy flags. It does not overwrite decisions you made in
the new app.

## Configuration

`config.yaml` holds sources, targets and routes. Secrets are never in this
file: `url_env` names the environment variable with the URL.

A **route** says which source sends copies to which target. You can add
more sources and routes at any time; nothing is fixed to two calendars.

| Variable | Default | Meaning |
| --- | --- | --- |
| `CALMANAGE_CONFIG` | `config.yaml` | Path to the config file |
| `CALMANAGE_DATABASE_URL` | `sqlite:///calmanage.db` | Database |
| `CALMANAGE_TIMEZONE` | `Europe/Copenhagen` | Zone for all-day events and floating times |
| `CALMANAGE_SYNC_INTERVAL_MINUTES` | `10` | Time between syncs |
| `CALMANAGE_SYNC_WINDOW_DAYS` | `90` | How far ahead to sync |
| `CALMANAGE_WRITE_MODE` | `dry-run` | `dry-run` or `live` (see Write safety) |
| `CALMANAGE_API_TOKEN` | empty | Optional token for scripts: `Authorization: Bearer <token>` |
| `CALMANAGE_AUTH` | `required` | `disabled` only for local development |
| `CALMANAGE_COOKIE_SECURE` | `auto` | `auto`, `always` or `never` |

A source with `protect: true` (for example work shifts) needs no decision.
Its events stop automatic updates of other events that move onto them.

## API

| Method | Path | Result |
| --- | --- | --- |
| GET | `/health` | Version and write mode |
| GET | `/api/sources` | Sources with their last sync result |
| GET | `/api/events` | Events; filter with `state`, `source`, `start`, `end` |
| GET | `/api/inbox` | New events, and changed events that could not update |
| GET | `/api/events/{key}` | One event with its targets and overlaps |
| POST | `/api/events/{key}/share` | Share; body: `privacy`, `buffer_before`, `buffer_after`, `series` |
| POST | `/api/events/{key}/skip` | Skip; body: `series` |
| POST | `/api/login`, `/api/logout` | Session cookie |
| GET | `/api/me` | Login state, write mode, time zone |
| POST | `/api/sync` | Sync now (optional `?source=`) |
| GET, POST | `/api/rules` | List or create rules (`apply_now` decides the current inbox too) |
| PUT, DELETE | `/api/rules/{id}` | Change or delete a rule |
| POST | `/api/rules/{id}/move` | `{"direction": "up"}` or `"down"` |
| POST | `/api/rules/preview` | Events that conditions match now |
| GET | `/api/rule-log` | Rule decisions |
| POST | `/api/rule-log/{id}/undo` | Undo a rule decision |
| GET | `/api/push` | VAPID public key, push settings, devices |
| POST | `/api/push/subscribe`, `/api/push/unsubscribe` | Add or remove this device |
| PUT | `/api/push/prefs` | `enabled`, `quiet_start`, `quiet_end`, `summary_over` |
| POST | `/api/push/test` | Send a test push |
| POST | `/api/push/action` | Notification button (signed token, no session) |
| GET | `/api/sync-runs` | Last sync runs, with errors |
| GET | `/api/planned-writes` | Writes the dry-run mode did not send |

## Rules

Rules decide new events. The app tests them from top to bottom, and the
first rule that matches decides (share, skip, or "ask me", which keeps the
event in the inbox). Rules never change an event you decided yourself, and
an event is tested only once. Each rule decision is in the log on the Rules
page, with Undo. Rules are stored in the database and edited in the app.

## Push notifications

Open **Settings → Notifications** on your phone and press "Turn on for
this device". Push needs HTTPS (or `localhost`), so use the address of
your reverse proxy. On Android you can install the app from the browser
menu ("Add to Home screen"); on iPhone you must install it first.

After each sync you get:

- one push per new event (or series) that no rule decided, with
  **Share** and **Skip** buttons,
- one push when a changed event could not update because of an overlap,
- one push when a calendar fails to sync 3 times in a row.

If more than 3 items (you can change this) arrive at once, you get one
summary. During quiet hours (default 22:00–07:00) items wait, and you get
one summary when quiet hours end. Each item is told only once, and turning
push on does not send old events.

A button press makes the same decision as the inbox, so dry-run mode
still applies. The buttons use a signed token that allows only Share or
Skip for that one event, for 14 days; they work without a session.

Set `CALMANAGE_VAPID_SUBJECT` to a contact for the push services, for
example `mailto:you@example.com`. The VAPID keys are made on first use and
kept in the database.

## Work shifts (SameSystem scraper)

SameSystem has no calendar export, so a separate container
(`scraper/`, service `calmanage-scraper`) logs in with a headless browser,
reads "Vagtplan → Hele perioden" for the current and the next period, and
serves the shifts at `/work.ics`. The app reads that file as the source
`work` (`protect: true`). The scraper only reads; it never writes to a
calendar.

Settings (in `.env`): `SAMESYSTEM_EMAIL`, `SAMESYSTEM_PASSWORD`,
`SAMESYSTEM_EMPLOYEE_ID` (your number in `data-user-id="..."` on the
schedule page), `SAMESYSTEM_PERIODS`, `SAMESYSTEM_SKIP_WORDS`,
`SCRAPER_INTERVAL_MINUTES` and `SCRAPER_TOKEN`.

The scraper uses the new SameSystem schedule page (`/schedule/v2/...`).
A day cell is a shift when it has a time range such as `16:00 - 20:00` and
none of the skip words (`Fridag`, `Ferie`, ...). If no shift is found but
some cells have text that the scraper does not know, the scrape fails, so
a changed page never empties your work calendar.

To test by hand: `docker compose exec scraper python -m calmanage_scraper.once`
prints the shifts it found. `python -m calmanage_scraper.inspect_page`
prints how the page marks your row, if the page changes again.

Safety:

- A failed or partly read scrape never replaces the last good file, so
  the app never thinks shifts were deleted.
- If the last good scrape is older than `SCRAPER_MAX_AGE_HOURS` (24), the
  scraper answers 503 with the reason. The app shows a sync error, and you
  get a push after 3 failed syncs.
- Night shifts (for example 22:00–06:00) end on the next day.
- On a failure the scraper saves `last-error.png` in its data volume.

`GET /status` on the scraper shows the last try, the last success and the
last error. `POST /run` starts a scrape now.

## Moving from the old app

1. Run the new app next to the old one, in dry-run mode (the default).
2. `calmanage sync`, then `calmanage import-legacy --old-db old.db` to copy
   your old decisions.
3. Check the inbox, the rules and `calmanage planned --payload`.
4. The old app wrote copies with the event UID as the file name; the new
   app uses its own UIDs. Before you go live, remove the old copies from
   the blocked calendars (and the old "Arbejde" events, if you route work
   shifts there), or you get each event twice.
5. Stop the old app, open both write locks, and run `calmanage replan`.

## How events are stored

Each **occurrence** is one row. The key is `source|uid|recurrence-id`.
For a recurring event the recurrence ID is the original start, so an
occurrence that moves keeps its key and its decision.

| State | Meaning |
| --- | --- |
| new | Seen, no decision yet |
| shared | A copy exists in the targets |
| skipped | You said no |
| changed | Shared, but the event changed after that |
| removed | Deleted at the source. A failed fetch never removes events. |

POST requests with the session cookie must send the header
`X-CalManage: 1`.

## Tests

```sh
pytest -q
(cd frontend && npm run check)
```

## Licence

MIT
