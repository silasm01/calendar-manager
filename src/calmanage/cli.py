"""Command line: calmanage <command>."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import timezone
from pathlib import Path

from sqlmodel import col, select

from .config import CalendarConfig, get_settings, load_calendar_config


def _setup(args):
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx logs full URLs, and feed URLs are secret (they hold the access key).
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    settings = get_settings()
    path = Path(args.config) if args.config else settings.config
    # config.yaml is optional: it only fills an empty database.
    cfg = load_calendar_config(path) if path.is_file() else CalendarConfig()
    return settings, cfg


def _engine(settings, cfg):
    """Open the database, fill it from config.yaml, and return (engine, runtime config).

    The runtime config comes from the database (Settings → Calendars in the app)."""
    from sqlmodel import Session

    from .db import init_db, make_engine, seed_from_config, session_scope
    from .store import config_from_db
    engine = make_engine(settings.database_url)
    init_db(engine)
    with session_scope(engine) as s:
        seed_from_config(s, cfg, settings)
    with Session(engine) as s:
        runtime = config_from_db(s, settings)
    return engine, runtime


def _ctx(engine, settings, cfg):
    from .context import Ctx
    from .db import session_scope
    from .targets import execute_pending

    def execute():
        with session_scope(engine) as s:
            execute_pending(s, settings, cfg)
    return Ctx(engine=engine, settings=settings, cfg=cfg, run_sync=lambda only=None: None, execute=execute)


def cmd_check(args) -> int:
    from sqlmodel import Session

    from . import modules
    from .sources import source_class
    settings, cfg = _setup(args)
    engine, cfg = _engine(settings, cfg)
    print(f"database: {len(cfg.sources)} sources, {len(cfg.targets)} targets")
    print(f"write mode: {settings.write_mode.value}")
    ok = True
    for s in cfg.sources:
        try:
            cls = source_class(s.kind)
        except ValueError as exc:
            ok = False
            print(f"  source {s.key}: {exc}")
            continue
        with Session(engine) as sess:
            if not modules.kind_enabled(sess, cls.module):
                print(f"  source {s.key} ({s.kind}): paused (module {cls.module} is off)")
                continue
        missing = []
        for f in cls.fields:
            try:
                s.opt(f.name, required=f.required)
            except LookupError as exc:
                missing.append(str(exc))
        if missing:
            ok = False
            print(f"  source {s.key} ({s.kind}): " + "; ".join(missing))
        else:
            print(f"  source {s.key} ({s.kind}): settings ok{'' if s.enabled else ' (off)'}")
    from .targets import check_target
    for t in cfg.targets:
        lock = "writes allowed" if t.allow_writes else "writes locked"
        try:
            result = check_target(t, settings)  # read-only: no event is written
        except Exception as exc:  # noqa: BLE001
            ok = False
            result = f"{type(exc).__name__}: {exc}"
        print(f"  target {t.key} ({t.kind}): {lock}; {result}")
    return 0 if ok else 1


def cmd_sync(args) -> int:
    from .sync import sync_all
    from . import modules
    settings, cfg = _setup(args)
    engine, cfg = _engine(settings, cfg)
    ctx = _ctx(engine, settings, cfg)
    runs = sync_all(engine, settings, cfg, only=args.source, after_hooks=lambda: modules.run_after_sync(ctx))
    if runs is None:
        print("another sync is running")
        return 1
    failed = 0
    for r in runs:
        if r.ok:
            print(f"{r.source_key}: ok  seen={r.seen} new={r.new} changed={r.changed} removed={r.removed}")
        else:
            failed += 1
            print(f"{r.source_key}: FAILED  {r.error}")
    return 1 if failed else 0


def cmd_events(args) -> int:
    from sqlmodel import Session

    from .models import Decision, Event, State
    settings, cfg = _setup(args)
    engine, cfg = _engine(settings, cfg)
    tz = settings.tz
    with Session(engine) as s:
        q = (select(Event, Decision).join(Decision, Decision.event_key == Event.key, isouter=True)
             .where(col(Event.removed_at).is_(None)).order_by(col(Event.start)))
        if args.state:
            q = q.where(Decision.state == State(args.state))
        if args.source:
            q = q.where(Event.source_key == args.source)
        rows = s.exec(q.limit(args.limit)).all()
    for ev, d in rows:
        if ev.all_day:
            when = f"{ev.start_date} (all day)"
        else:
            st = ev.start.replace(tzinfo=timezone.utc).astimezone(tz)
            en = ev.end.replace(tzinfo=timezone.utc).astimezone(tz)
            when = f"{st:%a %d %b %H:%M}-{en:%H:%M}"
        rep = " (repeats)" if ev.is_recurring else ""
        state = d.state.value if d else "new"
        print(f"{state:8} {ev.source_key:10} {when:28} {ev.title}{rep}")
    print(f"{len(rows)} events")
    return 0


def cmd_set_password(args) -> int:
    import getpass

    from .auth import set_password
    from .db import session_scope
    settings, cfg = _setup(args)
    engine, cfg = _engine(settings, cfg)
    if args.stdin:
        pw = sys.stdin.readline().rstrip("\n")
    else:
        pw = getpass.getpass("New password: ")
        if pw != getpass.getpass("Again: "):
            print("the passwords are not the same")
            return 1
    try:
        with session_scope(engine) as s:
            set_password(s, pw)
    except ValueError as exc:
        print(exc)
        return 1
    print("password set")
    return 0


def cmd_planned(args) -> int:
    from sqlmodel import Session

    from .models import PlannedWrite
    settings, cfg = _setup(args)
    engine, cfg = _engine(settings, cfg)
    with Session(engine) as s:
        q = select(PlannedWrite).order_by(col(PlannedWrite.id).desc()).limit(args.limit)
        if not args.all:
            q = q.where(PlannedWrite.status != "superseded")
        rows = s.exec(q).all()
    for w in reversed(rows):
        print(f"#{w.id:<5} {w.created_at:%Y-%m-%d %H:%M} {w.mode:7} {w.status:10} {w.op:6} "
              f"{w.target_key:16} {w.summary}")
        if args.payload and w.payload:
            print("      " + w.payload.replace("\r\n", "\n      ").rstrip())
    print(f"{len(rows)} planned writes (write mode: {settings.write_mode.value})")
    return 0


def cmd_replan(args) -> int:
    from .db import session_scope
    from .decisions import replan_all
    settings, cfg = _setup(args)
    engine, cfg = _engine(settings, cfg)
    with session_scope(engine) as s:
        n = replan_all(s, settings, cfg)
    print(f"planned {n} writes (write mode: {settings.write_mode.value})")
    return 0


def cmd_backup(args) -> int:
    from . import backup
    settings, cfg = _setup(args)
    _engine(settings, cfg)
    try:
        if args.list:
            for b in backup.list_backups(settings):
                print(f"{b.name}  {b.size / 1024:.0f} KB")
            return 0
        b = backup.make_backup(settings)
    except backup.BackupError as exc:
        print(exc)
        return 1
    print(f"backup made: {backup.backup_dir(settings) / b.name} ({b.size / 1024:.0f} KB)")
    print("The secret key is not in the backup. Keep secret.key or CALMANAGE_SECRET_KEY safe.")
    return 0


def cmd_serve(args) -> int:
    import uvicorn

    from .app import create_app
    settings, cfg = _setup(args)
    app = create_app(settings, cfg)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="calmanage")
    p.add_argument("--config", help="path to config.yaml (default: $CALMANAGE_CONFIG)")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check", help="check config and environment").set_defaults(fn=cmd_check)

    sp = sub.add_parser("sync", help="sync sources now")
    sp.add_argument("--source")
    sp.set_defaults(fn=cmd_sync)

    sp = sub.add_parser("events", help="list stored events")
    sp.add_argument("--state", choices=["new", "shared", "skipped", "changed", "removed"])
    sp.add_argument("--source")
    sp.add_argument("--limit", type=int, default=200)
    sp.set_defaults(fn=cmd_events)

    sp = sub.add_parser("set-password", help="set the login password")
    sp.add_argument("--stdin", action="store_true", help="read the password from stdin")
    sp.set_defaults(fn=cmd_set_password)

    sp = sub.add_parser("planned", help="show planned writes (what dry-run did not send)")
    sp.add_argument("--limit", type=int, default=50)
    sp.add_argument("--all", action="store_true", help="also show superseded writes")
    sp.add_argument("--payload", action="store_true", help="show the iCalendar text")
    sp.set_defaults(fn=cmd_planned)

    sub.add_parser("replan", help="plan a PUT for every shared event (after going live)").set_defaults(fn=cmd_replan)

    sp = sub.add_parser("backup", help="make a database backup now (or --list them)")
    sp.add_argument("--list", action="store_true")
    sp.set_defaults(fn=cmd_backup)

    sp = sub.add_parser("serve", help="run the API and the background sync")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=8000)
    sp.set_defaults(fn=cmd_serve)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
