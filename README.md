# calmanage

calmanage shares "busy" time between calendars. You decide for each event
if it is shared, and how much the other calendar shows.

This is a rewrite of [calendar-manager](https://github.com/silasm01/calendar-manager).

## Status: phase 1 (sync core)

Phase 1 reads your calendars and keeps a correct list of events and
decision states. **It does not write to any calendar.**

| Works now | Comes later |
| --- | --- |
| ICS sources (for example Google Calendar secret addresses) | Inbox UI and decisions (phase 2) |
| Recurring events, moved and deleted occurrences, all-day events | Real writes to CalDAV/Radicale (phase 2) |
| Background sync every 10 minutes | Rules (phase 3) |
| States: new, shared, skipped, changed, removed | PWA and Web Push (phase 4) |
| Read-only import from the old app | Work-shift scraper plugin (phase 5) |
| API and command line | Login (phase 2); use the optional API token now |

## Write safety

calmanage cannot change a calendar by accident:

1. All reads use an HTTP client that refuses `PUT`, `POST`, `DELETE` and
   every other method that can change data.
2. Writes go through a write guard. A real write needs **both**
   `CALMANAGE_WRITE_MODE=live` **and** `allow_writes: true` on the target.
   Otherwise the app only stores a "planned write" in its database.
3. Phase 1 has no live writer. If you open both locks, the app stops with
   an error and writes nothing.

The legacy import reads the old blocked calendars with `GET` only, and
opens the old SQLite file read-only.

## Set up

```sh
cp .env.example .env              # fill in the feed URLs
cp config.example.yaml config.yaml
pip install -e ".[dev]"
calmanage check                   # checks config and environment
calmanage sync                    # one sync now
calmanage events --state new      # list events that need a decision
calmanage serve                   # API on http://127.0.0.1:8000 + background sync
```

With Docker:

```sh
docker compose up -d --build
curl http://127.0.0.1:8000/health
```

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
| `CALMANAGE_API_TOKEN` | empty | If set, the API needs `Authorization: Bearer <token>` |

## API (phase 1)

| Method | Path | Result |
| --- | --- | --- |
| GET | `/health` | Version and write mode |
| GET | `/api/sources` | Sources with their last sync result |
| GET | `/api/events` | Events; filter with `state`, `source`, `start`, `end` |
| GET | `/api/inbox` | Events that need a decision |
| POST | `/api/sync` | Sync now (optional `?source=`) |
| GET | `/api/sync-runs` | Last sync runs, with errors |
| GET | `/api/planned-writes` | Writes the dry-run mode did not send |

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

## Tests

```sh
pytest -q
```

## Licence

MIT
