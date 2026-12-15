# calmanage

calmanage shares "busy" time between calendars. You decide for each event
if it is shared, and how much the other calendar shows.

This is a rewrite of calendar-manager from scratch. The old version is kept
in the version history: see the tag
[`v1-legacy`](https://github.com/silasm01/calendar-manager/tree/v1-legacy)
and the branch
[`legacy`](https://github.com/silasm01/calendar-manager/tree/legacy).

## What it does

| Core | Modules (turn on in Settings → Modules) |
| --- | --- |
| Sources: iCal addresses, Google calendars shared with the app, SameSystem shifts (module) | **SameSystem shifts**: the scraper container, its status and "Scrape now" |
| Targets: Google calendars (service account), CalDAV (for example Radicale) | **Work hours & pay**: hours and pay per pay period, breaks and bonuses |
| Sources, targets and routes set up in the app; secrets stored encrypted | **Who is busy**: all calendars side by side, and when everyone is free |
| Recurring, moved and deleted occurrences, all-day events | **Rule suggestions** (trial): a rule when you decide the same way many times |
| | **Public holidays**: a marker in the inbox, week and details (never shared) |
| | **Home Assistant**: sensors and buttons through the REST integration |
| | **Shared feeds**: an iCal feed target that others subscribe to |
| | **Statistics**: how you decide, busy hours, when you are busy, work |
| Inbox, event details, week view; share or skip one event or a series | |
| Changed events update their copy, unless the new time overlaps something | |
| Rules with preview, log and undo | |
| Installable app (PWA); Web Push with Share / Skip / Later; quiet hours; daily summary | |
| "Decide later": put an event off for 3 hours, until tomorrow or next week | |
| Problems (failing syncs, failed writes, backups) in the inbox, as a push, and in `/health` | |
| Nightly database backup | |

## Write safety

calmanage cannot change a calendar by accident:

1. All reads use an HTTP client that refuses `PUT`, `POST`, `DELETE` and
   every other method that can change data.
2. Every change to a target is first a **planned write** in the database,
   with the exact iCalendar text. You can see them in Settings → Write safety or
   with `calmanage planned --payload`.
3. A planned write is sent only when **both** locks are open:
   `CALMANAGE_WRITE_MODE=live` **and** "Allow writes" on the target
   (Settings → Calendars, or `allow_writes: true` in `config.yaml`).
   The default is `dry-run` and `allow_writes: false`.
4. A write planned in dry-run mode is never sent later, also not after you
   switch to live mode. To go live, open both locks and run
   `calmanage replan`: this plans a new write for every shared event.

## Set up

```sh
cp .env.example .env              # fill in the settings
cp config.example.yaml config.yaml   # optional: fills an empty database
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

## The menu

- **Phone:** tabs at the bottom, and **More** for all other pages and
  Settings. Choose the tabs in More → Change the menu. There is no limit;
  with more than five tabs the bar scrolls to the side. The choice is kept
  on each device.
- **Computer (900 px and wider):** a side rail with icons. The arrow at the
  bottom shows the names. From 1180 px, the inbox and the week are on one
  page: click an inbox card to see the event in the week.
- **Settings** is a list of parts (Calendars, Notifications, Appearance,
  Modules, Write safety, Backups). On a phone each part is its own page; on a
  computer the part opens beside the list.

## Configuration

Sources, targets and routes live in the database. You set them up in the
app: **Settings → Calendars** (add, change, test, delete; tap a source to
set where it sends copies). `config.yaml` is optional: when the database has no source or
target yet, the app fills it from that file once. After that, changes in
`config.yaml` do nothing; change them in the app.

Secrets that you enter in the app (an iCal address, a password) are stored
encrypted. The key is `secret.key` next to the database, or
`CALMANAGE_SECRET_KEY`. Any value can also be `$env:NAME`: then the app
reads it from that environment variable each time (for example
`$env:FAMILY_ICS_URL` from `.env`).

A **route** says which source sends copies to which target. You can add
more sources and routes at any time; nothing is fixed to two calendars.

| Variable | Default | Meaning |
| --- | --- | --- |
| `CALMANAGE_CONFIG` | `config.yaml` | Optional file that fills an empty database |
| `CALMANAGE_DATABASE_URL` | `sqlite:///calmanage.db` | Database |
| `CALMANAGE_TIMEZONE` | `Europe/Copenhagen` | Zone for all-day events and floating times |
| `CALMANAGE_SYNC_INTERVAL_MINUTES` | `10` | Time between syncs |
| `CALMANAGE_SYNC_WINDOW_DAYS` | `90` | How far ahead to sync |
| `CALMANAGE_SYNC_LOOKBACK_DAYS` | `35` | Also read this far back. Past events are only stored (for Work hours & pay) |
| `CALMANAGE_WRITE_MODE` | `dry-run` | `dry-run` or `live` (see Write safety) |
| `CALMANAGE_SECRET_KEY` | empty | Key for stored secrets (empty: `secret.key` file) |
| `CALMANAGE_BACKUP_DIR` | `backups/` next to the database | Where backups go |
| `CALMANAGE_BACKUP_KEEP_DAYS` | `14` | Days to keep backups (the newest 3 always stay) |
| `CALMANAGE_GOOGLE_CREDENTIALS` | empty | Service account key file for Google sources and targets |
| `CALMANAGE_API_TOKEN` | empty | Optional token for scripts: `Authorization: Bearer <token>` |
| `CALMANAGE_AUTH` | `required` | `disabled` only for local development |
| `CALMANAGE_COOKIE_SECURE` | `auto` | `auto`, `always` or `never` |

A **protected** source (for example work shifts) needs no decision. Its
events stop automatic updates of other events that move onto them.

## Modules

A module is an optional feature. Turn it on or off in **Settings →
Modules**. A module that is off has no menu item, its API answers 404, its
background jobs do nothing, and the source types it gives are not synced.
To add one: a class in `src/calmanage/modules/` that subclasses `Module`,
marked with `@register` (see the docstring in `modules/__init__.py`).

- **SameSystem shifts**: the source type "SameSystem shifts" (reads the
  scraper container), the scraper status, "Scrape now", and a warning when
  the shifts are older than a number of hours.
- **Work hours & pay**: hours and estimated pay per pay period from your
  work calendars. Settings: hourly rate, the first day of a pay period,
  unpaid breaks (for example 30 minutes on shifts of 6 hours or more), and
  bonuses in kr per hour by weekday and time (for example +28.50 kr/h
  Monday–Friday 18:00–24:00; an end before the start goes past midnight).
  Bonuses that overlap are added together. The break is taken from bonus
  time and other time in the same proportion.
- **Who is busy**: a week with one lane per calendar, and the times when
  everyone you choose is free.
- **Rule suggestions** (trial): when you decide the same kind of event the
  same way several times, the Rules page suggests a rule.
- **Public holidays**: Danish public holidays (from the date of Easter) and,
  as an option, Grundlovsdag, Juleaften and Nytårsaften, as a tag in the
  inbox, the week, the event details and Who is busy. Never stored as
  events, so never shared.
- **Home Assistant**: sensors (waiting, problems, next shift, working now,
  paid hours, pay) through Home Assistant's REST integration, and buttons
  (Sync now, Scrape now) through `rest_command`. Home Assistant gets its own
  token, which can only read the summary and press the buttons. Settings →
  Modules shows the YAML to paste.
- **Shared feeds**: the target type "iCal feed". It works with routes like a
  Google calendar; others subscribe to its secret `/feed/<token>.ics`
  address. The subscribing app must reach the server (Google Calendar
  fetches from Google's servers, so for Google the `/feed/` path must be
  public).
- **Statistics**: decisions (by you, by push, by rules), time to decide,
  share rate per calendar, busy hours per week, a weekday × hour heatmap, and
  work hours. Each chart has a "Show numbers" table.
- **Overblik**: CalManage in Overblik, the hub app (contract v1 under
  `/overblik/`): a card with the events that wait for a decision, the next
  events and problems; tools for Claude (`calmanage__waiting`,
  `calmanage__upcoming`, `calmanage__problems`, and with write:
  `calmanage__share`, `calmanage__skip`, `calmanage__sync`); and Home
  Assistant sensors. With Central, put the two lines Overblik shows when you
  add the app (`CENTRAL_URL`, `CENTRAL_TOKEN`) in `.env`: Central then calls
  CalManage with that one token. Without Central, Settings → Modules →
  Overblik makes a token to paste in Overblik. The contract code is
  overblik-kit, installed from its public repo.

## Problems and backups

The app watches for problems: a source that failed 3 syncs in a row, writes
that failed (they are tried again at each sync for 24 hours), a failed
backup, and module checks. Each problem shows at the top of the inbox and
comes as one push. `GET /health?strict=1` answers 503 while there are
problems, for a monitor such as Uptime Kuma.

One backup is made each night at 03:30 (SQLite's online backup, gzip).
Settings → Backups has "Back up now" and downloads; `calmanage backup`
does the same. The secret key is not in a backup. To restore: stop the
app, then `gunzip -c calmanage-<date>.db.gz > /data/calmanage.db`.

## API

| Method | Path | Result |
| --- | --- | --- |
| GET | `/health` | Version, write mode, number of problems (`?strict=1`: 503 while there are problems) |
| GET | `/api/sources` | Sources with their last sync result |
| GET | `/api/events` | Events; filter with `state`, `source`, `start`, `end` |
| GET | `/api/inbox` | New events, and changed events that could not update |
| GET | `/api/events/{key}` | One event with its targets and overlaps |
| POST | `/api/events/{key}/share` | Share; body: `privacy`, `buffer_before`, `buffer_after`, `series` |
| POST | `/api/events/{key}/skip` | Skip; body: `series` |
| POST, DELETE | `/api/events/{key}/snooze` | Decide later (`until`: `3h`, `tomorrow`, `next-week` or a time; `series`), or bring it back now |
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
| PUT | `/api/push/prefs` | `enabled`, `quiet_start`, `quiet_end`, `summary_over`, `daily_at`, `later_hours` |
| POST | `/api/push/test` | Send a test push |
| POST | `/api/push/action` | Notification button (signed token, no session) |
| GET | `/api/sync-runs` | Last sync runs, with errors |
| GET | `/api/planned-writes` | Writes the dry-run mode did not send |
| GET | `/api/catalog` | Source and target types, with their settings fields |
| GET, POST | `/api/config/sources`, `/api/config/targets` | List or add sources and targets |
| PUT, DELETE | `/api/config/sources/{key}`, `/api/config/targets/{key}` | Change, or delete (its copies are removed first) |
| POST | `/api/config/sources/test`, `/api/config/targets/test` | Test settings without saving (only reads) |
| GET, PUT | `/api/modules`, `/api/modules/{key}` | Modules: on/off and settings |
| GET | `/api/problems` | Current problems |
| GET, POST | `/api/backups` | List backups, or make one now; `GET /api/backups/{name}` downloads |
| | `/api/m/<module>/...` | Module endpoints (404 while the module is off) |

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
serves the shifts at `/work.ics`. The app reads that file through the
module **SameSystem shifts** (source type "SameSystem shifts"), or as a
plain iCal address. The scraper only reads; it never writes to a calendar.

The container runs only with the Compose profile `samesystem`: put
`COMPOSE_PROFILES=samesystem` in `.env` (or use `--profile samesystem`).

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

## Routes

A route sends copies of one source's events to one target, in one of two
modes:

- **Ask me**: you decide each event (inbox, push, rules).
- **Always**: every event is copied, with no decision. Use it for work
  shifts.

Set routes in the app: **Settings → Calendars**, then tap the source
("Sends copies to"). The routes in `config.yaml`
are only the starting point for the first start; after that the app keeps
your choices. A change updates the copies of future events at once (as
planned writes in dry-run mode).

## Google Calendar

The app writes straight into Google calendars that you own, with a
service account. No Radicale and no Google Apps Script are needed. It can
also **read** a Google calendar as a source: share that calendar with the
service account email with "See all event details", then add a source of
type "Google calendar (shared with the app)" with its calendar ID (for a
person's main calendar, their Gmail address). No secret address is needed.

1. In [Google Cloud Console](https://console.cloud.google.com/): make a
   project, turn on the **Google Calendar API**, make a **service
   account**, and add a **JSON key** to it. Download the key.
2. Save the key as `secrets/google-service-account.json` next to
   `docker-compose.yml` (the folder is mounted read-only).
3. In Google Calendar, for each target calendar: **Settings and sharing →
   Share with specific people** → add the service account's email
   (`...@...iam.gserviceaccount.com`) with **Make changes to events**.
4. Copy the **Calendar ID** (Settings → the calendar → Integrate calendar).
   Add the target in **Settings → Calendars → Add target** and press
   **Test**, or put it in `.env` (`GOOGLE_FAMILY_CALENDAR_ID`, ...) for
   `config.yaml`.
5. **Test** in the app, or `calmanage check`, must say `OK: can read ...`.
   The check only reads.

The copies have their own stable IDs, so a new write replaces the same
event. They have no reminders, so the people who see the calendar get no
alerts for them.

A new target type (for example Outlook) is a plugin: a class in
`src/calmanage/targets/` with `render`, `put`, `delete` and `check`,
marked with `@register("kind")`.

## Going live

1. Run the app in dry-run mode (the default) and check the inbox, the
   rules and `calmanage planned --payload`.
2. Set up the targets (see "Google Calendar targets") and check that
   `calmanage check` says OK for each one.
3. Empty the target calendars if they hold copies from another tool (for
   example the old Google Apps Script), or turn that tool off first.
4. Open both write locks: `CALMANAGE_WRITE_MODE=live` (restart the app)
   and "Allow writes" on each target (Settings → Calendars).
5. Run `calmanage replan`. It writes a copy of every shared event.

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
