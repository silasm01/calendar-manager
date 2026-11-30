"""Engine, sessions, and seeding the database from config.yaml."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import event as sa_event, inspect
from sqlmodel import Session, create_engine, select

from . import models  # noqa: F401  (register tables)
from .config import CalendarConfig
from .models import Route, Source, Target, User


def make_engine(url: str):
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    engine = create_engine(url, connect_args=connect_args)
    if url.startswith("sqlite"):
        @sa_event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn, _):  # pragma: no cover - trivial
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()
    return engine


MIGRATIONS = Path(__file__).parent / "migrations"


def _alembic_config(engine):
    from alembic.config import Config
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    cfg.set_main_option("sqlalchemy.url", engine.url.render_as_string(hide_password=False))
    return cfg


def init_db(engine) -> None:
    """Create or upgrade the database schema with Alembic."""
    from alembic import command
    tables = set(inspect(engine).get_table_names())
    if tables and "alembic_version" not in tables:
        raise RuntimeError(
            "This database was made by a phase 1 build without migrations. "
            "Delete it and run 'calmanage sync' again (no calendar data is lost)."
        )
    cfg = _alembic_config(engine)
    sqlite = engine.url.get_backend_name() == "sqlite"
    with engine.connect() as connection:
        if sqlite:
            # SQLite rebuilds a table to change it. That is not possible while
            # foreign keys are checked, so check them after the migration.
            connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
            connection.commit()
        cfg.attributes["connection"] = connection
        with connection.begin():
            command.upgrade(cfg, "head")
        if sqlite:
            bad = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.commit()
            if bad:
                raise RuntimeError(f"database migration left broken links: {bad[:5]}")


@contextmanager
def session_scope(engine) -> Iterator[Session]:
    with Session(engine) as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


def seed_from_config(session: Session, cfg: CalendarConfig) -> None:
    """Make the source/target/route tables match config.yaml.

    Sources and targets that left the config are disabled, not deleted,
    so their events and decisions stay.
    """
    if session.exec(select(User)).first() is None:
        session.add(User(name="owner"))

    seen_sources = set()
    for s in cfg.sources:
        row = session.get(Source, s.key) or Source(key=s.key, name=s.name, kind=s.kind, color=s.color)
        row.name, row.kind, row.color = s.name, s.kind, s.color
        row.enabled, row.protect = s.enabled, s.protect
        session.add(row)
        seen_sources.add(s.key)
    for row in session.exec(select(Source)).all():
        if row.key not in seen_sources:
            row.enabled = False
            session.add(row)

    for t in cfg.targets:
        row = session.get(Target, t.key) or Target(key=t.key, name=t.name, kind=t.kind)
        row.name, row.kind, row.allow_writes = t.name, t.kind, t.allow_writes
        session.add(row)

    session.flush()
    # Routes in config.yaml are only the starting point. A pair that the
    # database already has keeps its settings: you change routes in the app.
    rows = session.exec(select(Route)).all()
    existing = {(r.source_key, r.target_key) for r in rows}
    known_s, known_t = {s.key for s in cfg.sources}, {t.key for t in cfg.targets}
    for row in rows:  # a source or target that left config.yaml: its routes stop
        if row.enabled and (row.source_key not in known_s or row.target_key not in known_t):
            row.enabled = False
            session.add(row)
    for r in cfg.routes:
        if (r.source, r.target) in existing:
            continue
        session.add(Route(source_key=r.source, target_key=r.target, enabled=r.enabled, mode=r.mode,
                          default_privacy=r.default_privacy, buffer_before=r.buffer_before,
                          buffer_after=r.buffer_after))
