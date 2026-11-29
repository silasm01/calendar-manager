"""FastAPI app with the background sync scheduler.

Phase 1 API is read-mostly: health, sources, events, inbox, sync runs,
planned writes, and a "sync now" trigger. Decisions come in phase 2.
"""


import logging
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Annotated, Optional

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from sqlmodel import Session, col, select

from . import __version__
from .config import CalendarConfig, Settings, get_settings, load_calendar_config
from .db import init_db, make_engine, seed_from_config, session_scope
from .models import Decision, Event, PlannedWrite, Source, State, SyncRun
from .sync import ClientFactory, sync_all

log = logging.getLogger(__name__)


def create_app(settings: Optional[Settings] = None, cfg: Optional[CalendarConfig] = None, *,
               client_factory: Optional[ClientFactory] = None, start_scheduler: bool = True) -> FastAPI:
    settings = settings or get_settings()
    cfg = cfg or load_calendar_config(settings.config)
    engine = make_engine(settings.database_url)
    init_db(engine)
    with session_scope(engine) as s:
        seed_from_config(s, cfg)

    def run_sync(only: str | None = None):
        return sync_all(engine, settings, cfg, client_factory=client_factory, only=only)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        scheduler = None
        if start_scheduler:
            scheduler = BackgroundScheduler(timezone="UTC")
            scheduler.add_job(run_sync, "interval", minutes=settings.sync_interval_minutes,
                              id="sync", max_instances=1, coalesce=True,
                              next_run_time=datetime.now(timezone.utc) + timedelta(seconds=5))
            scheduler.start()
            log.info("scheduler started: sync every %d min (write mode: %s)",
                     settings.sync_interval_minutes, settings.write_mode.value)
        yield
        if scheduler:
            scheduler.shutdown(wait=False)

    app = FastAPI(title="calmanage", version=__version__, lifespan=lifespan)

    def get_session():
        with Session(engine) as session:
            yield session

    def auth(authorization: Annotated[Optional[str], Header()] = None):
        if not settings.api_token:
            return
        expected = f"Bearer {settings.api_token}"
        if not authorization or not secrets.compare_digest(authorization, expected):
            raise HTTPException(status_code=401, detail="missing or wrong token")

    SessionDep = Annotated[Session, Depends(get_session)]
    protected = [Depends(auth)]

    def event_out(ev: Event, d: Decision | None) -> dict:
        return {
            "key": ev.key, "source": ev.source_key, "uid": ev.uid,
            "recurrence_id": ev.recurrence_id, "is_recurring": ev.is_recurring,
            "start": ev.start.replace(tzinfo=timezone.utc).isoformat(),
            "end": ev.end.replace(tzinfo=timezone.utc).isoformat(),
            "all_day": ev.all_day, "start_date": ev.start_date, "end_date": ev.end_date,
            "title": ev.title, "description": ev.description, "location": ev.location,
            "busy": ev.busy, "removed": ev.removed_at is not None,
            "state": (d.state.value if d else State.NEW.value),
            "privacy": d.privacy if d else None,
            "buffer_before": d.buffer_before if d else None,
            "buffer_after": d.buffer_after if d else None,
            "decided_by": d.decided_by if d else None,
        }

    @app.get("/health")
    def health():
        return {"ok": True, "version": __version__, "write_mode": settings.write_mode.value}

    @app.get("/api/sources", dependencies=protected)
    def sources(session: SessionDep):
        out = []
        for src in session.exec(select(Source)).all():
            last = session.exec(select(SyncRun).where(SyncRun.source_key == src.key)
                                .order_by(col(SyncRun.id).desc())).first()
            out.append({"key": src.key, "name": src.name, "kind": src.kind, "color": src.color,
                        "enabled": src.enabled,
                        "last_sync": last.model_dump(mode="json") if last else None})
        return out

    @app.get("/api/events", dependencies=protected)
    def events(session: SessionDep,
               state: Optional[State] = None,
               source: Optional[str] = None,
               start: Optional[datetime] = Query(None, description="from (UTC)"),
               end: Optional[datetime] = Query(None, description="to (UTC)"),
               include_removed: bool = False,
               limit: int = Query(500, ge=1, le=5000)):
        q = select(Event, Decision).join(Decision, Decision.event_key == Event.key, isouter=True)
        if source:
            q = q.where(Event.source_key == source)
        if state:
            q = q.where(Decision.state == state)
        if not include_removed and state != State.REMOVED:
            q = q.where(col(Event.removed_at).is_(None))
        if start:
            q = q.where(Event.end > start.astimezone(timezone.utc).replace(tzinfo=None))
        if end:
            q = q.where(Event.start < end.astimezone(timezone.utc).replace(tzinfo=None))
        q = q.order_by(col(Event.start)).limit(limit)
        return [event_out(ev, d) for ev, d in session.exec(q).all()]

    @app.get("/api/inbox", dependencies=protected)
    def inbox(session: SessionDep):
        """Events that need a decision: new, changed, and removed ones that were shared."""
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        q = (select(Event, Decision).join(Decision, Decision.event_key == Event.key)
             .where(col(Decision.state).in_([State.NEW, State.CHANGED, State.REMOVED]))
             .where(Event.end > now)
             .order_by(col(Event.start)))
        out = []
        for ev, d in session.exec(q).all():
            if d.state == State.REMOVED and d.state_before_removal not in (State.SHARED, State.CHANGED):
                continue
            out.append(event_out(ev, d))
        return out

    @app.post("/api/sync", dependencies=protected)
    def sync_now(source: Optional[str] = None):
        if source and source not in {s.key for s in cfg.sources}:
            raise HTTPException(status_code=404, detail="unknown source")
        runs = run_sync(only=source)
        if runs is None:
            raise HTTPException(status_code=409, detail="a sync is already running")
        return [r.model_dump(mode="json") for r in runs]

    @app.get("/api/sync-runs", dependencies=protected)
    def sync_runs(session: SessionDep, limit: int = Query(20, ge=1, le=500)):
        q = select(SyncRun).order_by(col(SyncRun.id).desc()).limit(limit)
        return [r.model_dump(mode="json") for r in session.exec(q).all()]

    @app.get("/api/planned-writes", dependencies=protected)
    def planned_writes(session: SessionDep, limit: int = Query(100, ge=1, le=1000)):
        q = select(PlannedWrite).order_by(col(PlannedWrite.id).desc()).limit(limit)
        return [w.model_dump(mode="json") for w in session.exec(q).all()]

    app.state.engine = engine
    app.state.settings = settings
    app.state.cfg = cfg
    return app
