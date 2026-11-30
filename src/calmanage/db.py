"""Engine, sessions and migrations."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import event as sa_event, inspect
from sqlmodel import Session, create_engine

from . import models  # noqa: F401  (register tables)
from .config import CalendarConfig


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


def seed_from_config(session: Session, cfg: CalendarConfig, settings=None) -> None:
    """Fill the database from config.yaml (see calmanage.store)."""
    from .store import seed_from_config as _seed
    _seed(session, cfg, settings)
