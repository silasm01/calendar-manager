"""FastAPI app: API, login, background sync, and the built web UI."""

import logging
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal, Optional

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlmodel import Session, col, select

from . import __version__, auth, decisions, modules, push, rules, store
from .config import CalendarConfig, Settings, get_settings, load_calendar_config
from .context import Ctx
from .db import init_db, make_engine, seed_from_config, session_scope
from .models import (Copy, Decision, Event, PlannedWrite, PushSubscription, Route, Rule, RuleHit, Source,
                     State, SyncRun)
from .sync import ClientFactory, sync_all
from .targets import is_live

log = logging.getLogger(__name__)

PACKAGE_STATIC = Path(__file__).parent / "static"


class LoginBody(BaseModel):
    password: str = Field(min_length=1, max_length=512)


class ShareBody(BaseModel):
    privacy: Optional[Literal["busy", "title", "full"]] = None
    buffer_before: Optional[int] = Field(default=None, ge=0, le=720)
    buffer_after: Optional[int] = Field(default=None, ge=0, le=720)
    series: bool = False


class SkipBody(BaseModel):
    series: bool = False


class RuleBody(rules.RuleIn):
    apply_now: bool = False   # also decide events already in the inbox


class MoveBody(BaseModel):
    direction: Literal["up", "down"]


class PreviewBody(BaseModel):
    conditions: rules.Conditions


class SubKeys(BaseModel):
    p256dh: str = Field(min_length=10, max_length=200)
    auth: str = Field(min_length=10, max_length=100)


class SubscribeBody(BaseModel):
    endpoint: str = Field(pattern=r"^https://", max_length=1000)
    keys: SubKeys
    label: str = Field(default="", max_length=100)


class UnsubscribeBody(BaseModel):
    endpoint: str = Field(max_length=1000)


class RouteBody(BaseModel):
    source: str
    target: str
    enabled: bool = True
    mode: Literal["ask", "always"] = "ask"
    default_privacy: Literal["busy", "title", "full"] = "busy"
    buffer_before: int = Field(default=0, ge=0, le=720)
    buffer_after: int = Field(default=0, ge=0, le=720)


class PushActionBody(BaseModel):
    token: str = Field(max_length=2000)
    action: Literal["share", "skip", "later"]


class SnoozeBody(BaseModel):
    until: str = Field(max_length=40, description='"3h", "tomorrow", "next-week", or an ISO time')
    series: bool = False


def create_app(settings: Optional[Settings] = None, cfg: Optional[CalendarConfig] = None, *,
               client_factory: Optional[ClientFactory] = None, write_client_factory=None,
               push_sender=None, start_scheduler: bool = True) -> FastAPI:
    settings = settings or get_settings()
    if cfg is None:  # config.yaml is optional: it only fills an empty database
        cfg = load_calendar_config(settings.config) if settings.config.is_file() else CalendarConfig()
    engine = make_engine(settings.database_url)
    init_db(engine)
    with session_scope(engine) as s:
        seed_from_config(s, cfg, settings)
    # From here on, the database is the truth (Settings → Calendars).
    with Session(engine) as s:
        cfg = store.config_from_db(s, settings)
    throttle = auth.LoginThrottle()

    def run_sync(only: str | None = None):
        return sync_all(engine, settings, cfg, client_factory=client_factory, only=only,
                        write_client_factory=write_client_factory, push_sender=push_sender,
                        after_hooks=lambda: modules.run_after_sync(ctx))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        scheduler = None
        if start_scheduler:
            scheduler = BackgroundScheduler(timezone="UTC")
            scheduler.add_job(run_sync, "interval", minutes=settings.sync_interval_minutes,
                              id="sync", max_instances=1, coalesce=True,
                              next_run_time=datetime.now(timezone.utc) + timedelta(seconds=5))
            for job in core_jobs() + [j for m in modules.all_modules() for j in m.jobs(ctx)]:
                scheduler.add_job(job.func, job.trigger, id=job.id, max_instances=1, coalesce=True,
                                  **job.args)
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

    SessionDep = Annotated[Session, Depends(get_session)]

    def require_auth(request: Request, session: SessionDep,
                     authorization: Annotated[Optional[str], Header()] = None,
                     x_calmanage: Annotated[Optional[str], Header()] = None):
        if settings.auth == "disabled":
            return
        if settings.api_token and authorization and secrets.compare_digest(
                authorization, f"Bearer {settings.api_token}"):
            return
        user_id = auth.read_token(session, request.cookies.get(auth.COOKIE))
        if user_id is None:
            raise HTTPException(status_code=401, detail="log in first")
        # Cookie requests that change data must carry a custom header.
        # A form on another site cannot send it (CSRF protection).
        if request.method not in ("GET", "HEAD") and x_calmanage != "1":
            raise HTTPException(status_code=403, detail="missing X-CalManage header")

    protected = [Depends(require_auth)]

    def _execute():
        from .targets import execute_pending
        with session_scope(engine) as s:
            execute_pending(s, settings, cfg, client_factory=write_client_factory)

    ctx = Ctx(engine=engine, settings=settings, cfg=cfg, run_sync=run_sync, execute=_execute,
              protected=protected, client_factory=client_factory,
              write_client_factory=write_client_factory, push_sender=push_sender)

    def core_jobs() -> list:
        from . import backup
        from .modules import Job
        def daily():
            with session_scope(engine) as s:
                push.daily_summary(s, settings, sender=push_sender)
        jobs = [Job("daily-summary", daily, "interval", {"minutes": 5})]
        try:
            backup.db_path(settings)
        except backup.BackupError:
            return jobs
        return jobs + [Job("backup", lambda: backup.run_nightly(engine, settings), "cron",
                           {"hour": 3, "minute": 30, "timezone": settings.timezone})]

    def cookie_secure(request: Request) -> bool:
        if settings.cookie_secure == "always":
            return True
        if settings.cookie_secure == "never":
            return False
        proto = request.headers.get("x-forwarded-proto", request.url.scheme)
        return proto == "https"

    # ---------- helpers ----------

    def event_out(ev: Event, d: Decision | None) -> dict:
        return {
            "key": ev.key, "source": ev.source_key, "uid": ev.uid,
            "recurrence_id": ev.recurrence_id, "is_recurring": ev.is_recurring,
            "start": ev.start.replace(tzinfo=timezone.utc).isoformat(),
            "end": ev.end.replace(tzinfo=timezone.utc).isoformat(),
            "all_day": ev.all_day, "start_date": ev.start_date, "end_date": ev.end_date,
            "title": ev.title, "description": ev.description, "location": ev.location,
            "busy": ev.busy, "removed": ev.removed_at is not None,
            "first_seen": ev.first_seen.replace(tzinfo=timezone.utc).isoformat(),
            "state": (d.state.value if d else State.NEW.value),
            "privacy": d.privacy if d else None,
            "buffer_before": d.buffer_before if d else None,
            "buffer_after": d.buffer_after if d else None,
            "decided_by": d.decided_by if d else None,
            "conflict": d.conflict if d else None,
            "snoozed_until": (d.snoozed_until.replace(tzinfo=timezone.utc).isoformat()
                              if d and d.snoozed_until else None),
        }

    # ---------- public ----------

    @app.get("/health")
    def health(strict: bool = False):
        """For monitors. ?strict=1 answers 503 while there are problems (no details: no login here)."""
        from . import problems
        with Session(engine) as s:
            n = len(problems.find(s, ctx=ctx))
        body = {"ok": n == 0 or not strict, "version": __version__, "write_mode": settings.write_mode.value,
                "problems": n}
        return JSONResponse(body, status_code=503 if (strict and n) else 200)

    @app.get("/api/me")
    def me(request: Request, session: SessionDep):
        user = auth.owner(session)
        logged_in = settings.auth == "disabled" or auth.read_token(
            session, request.cookies.get(auth.COOKIE)) is not None
        out = {"logged_in": logged_in, "password_set": bool(user and user.password_hash),
               "auth": settings.auth, "write_mode": settings.write_mode.value,
               "timezone": settings.timezone, "version": __version__}
        if logged_in:
            out["modules"] = [{"key": m.key, "name": m.name, "nav": m.nav}
                              for m in modules.all_modules() if modules.is_enabled(session, m.key)]
        return out

    @app.post("/api/login")
    def login(body: LoginBody, request: Request, response: Response, session: SessionDep):
        if throttle.blocked():
            raise HTTPException(status_code=429, detail="too many attempts; wait 5 minutes")
        user = auth.owner(session)
        if not user or not user.password_hash:
            raise HTTPException(status_code=409, detail="no password set; run 'calmanage set-password'")
        if not auth.verify_password(body.password, user.password_hash):
            throttle.fail()
            raise HTTPException(status_code=401, detail="wrong password")
        throttle.reset()
        token = auth.make_token(session, user.id, settings.session_days)
        response.set_cookie(auth.COOKIE, token, max_age=settings.session_days * 86400, httponly=True,
                            samesite="lax", secure=cookie_secure(request), path="/")
        return {"ok": True}

    @app.post("/api/logout")
    def logout(response: Response):
        response.delete_cookie(auth.COOKIE, path="/")
        return {"ok": True}

    # ---------- read ----------

    @app.get("/api/sources", dependencies=protected)
    def sources(session: SessionDep):
        out = []
        for src in session.exec(select(Source)).all():
            last = session.exec(select(SyncRun).where(SyncRun.source_key == src.key)
                                .order_by(col(SyncRun.id).desc())).first()
            out.append({"key": src.key, "name": src.name, "kind": src.kind, "color": src.color,
                        "enabled": src.enabled, "protect": src.protect,
                        "last_sync": last.model_dump(mode="json") if last else None})
        return out

    def routes_state(session: Session) -> dict:
        return {
            "sources": [{"key": s.key, "name": s.name, "color": s.color} for s in cfg.sources if s.enabled],
            "targets": [{"key": t.key, "name": t.name, "kind": t.kind, "live": is_live(t, settings)}
                        for t in cfg.targets],
            "routes": [r.model_dump() for r in session.exec(select(Route)).all()],
        }

    @app.get("/api/routes", dependencies=protected)
    def routes(session: SessionDep):
        """Every source and target, and the routes between them."""
        return routes_state(session)

    @app.put("/api/routes", dependencies=protected)
    def set_route(body: RouteBody):
        """Turn a route on or off, or change its mode, privacy or buffers.
        The copies of that source's future events follow at once (planned writes)."""
        if body.source not in {s.key for s in cfg.sources}:
            raise HTTPException(status_code=400, detail="unknown source")
        if body.target not in {t.key for t in cfg.targets}:
            raise HTTPException(status_code=400, detail="unknown target")
        with session_scope(engine) as s:
            row = s.exec(select(Route).where(Route.source_key == body.source,
                                             Route.target_key == body.target)).first()
            row = row or Route(source_key=body.source, target_key=body.target)
            row.enabled, row.mode, row.default_privacy = body.enabled, body.mode, body.default_privacy
            row.buffer_before, row.buffer_after = body.buffer_before, body.buffer_after
            s.add(row)
            s.flush()
            planned = decisions.resync(s, settings, cfg, {body.source})
            state = routes_state(s)
        _execute()
        return {**state, "planned": planned, "write_mode": settings.write_mode.value}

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
    def inbox(session: SessionDep, include_snoozed: bool = False):
        """Events that need a decision: new ones, and changed ones that could not auto-update.
        Events you put off ("decide later") are left out until their time, unless include_snoozed."""
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        routed = select(Route.source_key).where(Route.enabled == True, Route.mode == "ask")  # noqa: E712
        q = (select(Event, Decision).join(Decision, Decision.event_key == Event.key)
             .where(col(Decision.state).in_([State.NEW, State.CHANGED]))
             .where(col(Event.removed_at).is_(None), Event.end > now)
             .where(col(Event.source_key).in_(routed))  # only "ask" routes need a decision
             .order_by(col(Event.start)))
        if not include_snoozed:
            q = q.where(or_(col(Decision.snoozed_until).is_(None), Decision.snoozed_until <= now))
        return [event_out(ev, d) for ev, d in session.exec(q).all()]

    @app.get("/api/events/{key:path}", dependencies=protected)
    def event_detail(key: str, session: SessionDep):
        ev = session.get(Event, key)
        if ev is None:
            raise HTTPException(status_code=404, detail="unknown event")
        d = session.get(Decision, key) or Decision(event_key=key)
        targets = []
        for r in decisions.routes_for(session, ev.source_key):
            eff = decisions.effective(d, r)
            copy = session.get(Copy, (key, r.target_key))
            try:
                tname = cfg.target(r.target_key).name
                live = is_live(cfg.target(r.target_key), settings)
            except KeyError:
                tname, live = r.target_key, False
            targets.append({
                "target": r.target_key, "name": tname, "live": live, "mode": r.mode,
                "privacy": eff.privacy, "buffer_before": eff.buffer_before, "buffer_after": eff.buffer_after,
                "has_copy": copy is not None,
                "overlaps": [o.describe(settings.tz) for o in decisions.overlaps(session, ev, eff)],
            })
        series = decisions.series_keys(session, ev)
        return {**event_out(ev, d), "targets": targets, "series_count": len(series)}

    @app.get("/api/sync-runs", dependencies=protected)
    def sync_runs(session: SessionDep, limit: int = Query(20, ge=1, le=500)):
        q = select(SyncRun).order_by(col(SyncRun.id).desc()).limit(limit)
        return [r.model_dump(mode="json") for r in session.exec(q).all()]

    @app.get("/api/planned-writes", dependencies=protected)
    def planned_writes(session: SessionDep, limit: int = Query(100, ge=1, le=1000),
                       include_payload: bool = False):
        q = select(PlannedWrite).order_by(col(PlannedWrite.id).desc()).limit(limit)
        out = []
        for w in session.exec(q).all():
            row = w.model_dump(mode="json")
            if not include_payload:
                row.pop("payload", None)
            out.append(row)
        return out

    # ---------- change ----------

    @app.post("/api/sync", dependencies=protected)
    def sync_now(source: Optional[str] = None):
        if source and source not in {s.key for s in cfg.sources}:
            raise HTTPException(status_code=404, detail="unknown source")
        runs = run_sync(only=source)
        if runs is None:
            raise HTTPException(status_code=409, detail="a sync is already running")
        return [r.model_dump(mode="json") for r in runs]

    @app.post("/api/events/{key:path}/share", dependencies=protected)
    def share(key: str, body: ShareBody):
        with session_scope(engine) as s:
            try:
                keys = decisions.share(s, settings, cfg, key, by="web", privacy=body.privacy,
                                       buffer_before=body.buffer_before, buffer_after=body.buffer_after,
                                       series=body.series)
            except decisions.DecisionError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None
        _execute()
        return {"ok": True, "keys": keys, "write_mode": settings.write_mode.value}

    @app.post("/api/events/{key:path}/skip", dependencies=protected)
    def skip(key: str, body: SkipBody):
        with session_scope(engine) as s:
            try:
                keys = decisions.skip(s, settings, cfg, key, by="web", series=body.series)
            except decisions.DecisionError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None
        _execute()
        return {"ok": True, "keys": keys, "write_mode": settings.write_mode.value}

    def _snooze_until(value: str) -> datetime:
        tz = settings.tz
        now_l = datetime.now(tz)
        with Session(engine) as s:
            prefs = push.get_prefs(s)
        morning = prefs.daily_at or prefs.quiet_end or "08:00"
        h, m = map(int, morning.split(":"))
        if value.endswith("h") and value[:-1].isdigit() and 1 <= int(value[:-1]) <= 168:
            return datetime.now(timezone.utc) + timedelta(hours=int(value[:-1]))
        if value == "tomorrow":
            return (now_l + timedelta(days=1)).replace(hour=h, minute=m, second=0, microsecond=0)
        if value == "next-week":
            days = 7 - now_l.weekday()   # next Monday
            return (now_l + timedelta(days=days)).replace(hour=h, minute=m, second=0, microsecond=0)
        try:
            t = datetime.fromisoformat(value)
        except ValueError:
            raise HTTPException(status_code=400, detail="unknown time") from None
        return t if t.tzinfo else t.replace(tzinfo=tz)

    @app.post("/api/events/{key:path}/snooze", dependencies=protected)
    def snooze(key: str, body: SnoozeBody):
        until = _snooze_until(body.until)
        if until <= datetime.now(timezone.utc):
            raise HTTPException(status_code=400, detail="the time is in the past")
        with session_scope(engine) as s:
            try:
                keys = decisions.snooze(s, key, until, series=body.series)
            except decisions.DecisionError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"ok": True, "keys": keys, "until": until.astimezone(timezone.utc).isoformat()}

    @app.delete("/api/events/{key:path}/snooze", dependencies=protected)
    def unsnooze(key: str):
        """Bring an event you put off back into the inbox now."""
        with session_scope(engine) as s:
            d = s.get(Decision, key)
            if d is None:
                raise HTTPException(status_code=404, detail="unknown event")
            d.snoozed_until = None
            s.add(d)
        return {"ok": True}

    # ---------- rules ----------

    def rule_out(r: Rule, hits: dict[int, int]) -> dict:
        cond = rules.conditions_of(r)
        names = {s.key: s.name for s in cfg.sources}
        return {"id": r.id, "name": r.name, "enabled": r.enabled, "position": r.position,
                "conditions": cond.model_dump(), "action": r.action, "privacy": r.privacy,
                "buffer_before": r.buffer_before, "buffer_after": r.buffer_after,
                "summary": rules.describe(cond, names), "hits": hits.get(r.id, 0)}

    def hit_counts(session: Session) -> dict[int, int]:
        out: dict[int, int] = {}
        for h in session.exec(select(RuleHit).where(col(RuleHit.undone_at).is_(None))).all():
            if h.rule_id is not None:
                out[h.rule_id] = out.get(h.rule_id, 0) + 1
        return out

    @app.get("/api/rules", dependencies=protected)
    def list_rules(session: SessionDep):
        counts = hit_counts(session)
        return [rule_out(r, counts) for r in rules.ordered_rules(session)]

    def _save(body: RuleBody, rule_id: Optional[int]):
        with session_scope(engine) as s:
            rule = None
            if rule_id is not None:
                rule = s.get(Rule, rule_id)
                if rule is None:
                    raise HTTPException(status_code=404, detail="unknown rule")
            try:
                rule = rules.save_rule(s, body, cfg, rule)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None
            applied = None
            if body.apply_now and rule.enabled:
                applied = rules.apply_rules(s, settings, cfg, only_rule=rule.id).__dict__
            out = rule_out(rule, hit_counts(s))
        _execute()
        return {**out, "applied": applied}

    @app.post("/api/rules", dependencies=protected)
    def create_rule(body: RuleBody):
        return _save(body, None)

    @app.put("/api/rules/{rule_id}", dependencies=protected)
    def update_rule(rule_id: int, body: RuleBody):
        return _save(body, rule_id)

    @app.delete("/api/rules/{rule_id}", dependencies=protected)
    def delete_rule(rule_id: int):
        with session_scope(engine) as s:
            rule = s.get(Rule, rule_id)
            if rule is None:
                raise HTTPException(status_code=404, detail="unknown rule")
            s.delete(rule)  # its log entries stay, with the rule name
        return {"ok": True}

    @app.post("/api/rules/{rule_id}/move", dependencies=protected)
    def move_rule(rule_id: int, body: MoveBody):
        with session_scope(engine) as s:
            try:
                rules.move_rule(s, rule_id, body.direction)
            except KeyError:
                raise HTTPException(status_code=404, detail="unknown rule") from None
        return {"ok": True}

    @app.post("/api/rules/preview", dependencies=protected)
    def preview_rule(body: PreviewBody, session: SessionDep):
        found = rules.preview(session, body.conditions, settings.tz)
        return {"count": len(found), "open": sum(1 for *_, o in found if o),
                "events": [{**event_out(ev, d), "would_decide": o} for ev, d, o in found[:50]]}

    @app.get("/api/rule-log", dependencies=protected)
    def rule_log(session: SessionDep, limit: int = Query(50, ge=1, le=500)):
        q = select(RuleHit).order_by(col(RuleHit.id).desc()).limit(limit)
        out = []
        for h in session.exec(q).all():
            ev = session.get(Event, h.event_key)
            out.append({**h.model_dump(mode="json"),
                        "event": event_out(ev, session.get(Decision, h.event_key)) if ev else None})
        return out

    @app.post("/api/rule-log/{hit_id}/undo", dependencies=protected)
    def undo_hit(hit_id: int):
        with session_scope(engine) as s:
            try:
                rules.undo(s, settings, cfg, hit_id)
            except rules.UndoError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None
        _execute()
        return {"ok": True, "write_mode": settings.write_mode.value}

    # ---------- push ----------

    def push_state(session: Session) -> dict:
        subs = session.exec(select(PushSubscription).order_by(col(PushSubscription.id))).all()
        return {"public_key": push.public_key(session), "prefs": push.get_prefs(session).model_dump(),
                "devices": [{"id": x.id, "label": x.label, "endpoint": x.endpoint,
                             "created_at": x.created_at.isoformat(),
                             "last_ok_at": x.last_ok_at.isoformat() if x.last_ok_at else None,
                             "failures": x.failures} for x in subs]}

    @app.get("/api/push", dependencies=protected)
    def push_info(session: SessionDep):
        return push_state(session)

    @app.post("/api/push/subscribe", dependencies=protected)
    def push_subscribe(body: SubscribeBody):
        with session_scope(engine) as s:
            sub = s.exec(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint)).first()
            sub = sub or PushSubscription(endpoint=body.endpoint, p256dh="", auth="")
            sub.p256dh, sub.auth, sub.label, sub.failures = body.keys.p256dh, body.keys.auth, body.label, 0
            s.add(sub)
        return {"ok": True}

    @app.post("/api/push/unsubscribe", dependencies=protected)
    def push_unsubscribe(body: UnsubscribeBody):
        with session_scope(engine) as s:
            for sub in s.exec(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint)).all():
                s.delete(sub)
        return {"ok": True}

    @app.delete("/api/push/devices/{device_id}", dependencies=protected)
    def push_forget_device(device_id: int):
        with session_scope(engine) as s:
            sub = s.get(PushSubscription, device_id)
            if sub:
                s.delete(sub)
        return {"ok": True}

    @app.put("/api/push/prefs", dependencies=protected)
    def push_prefs(body: push.PushPrefs):
        with session_scope(engine) as s:
            push.save_prefs(s, body)
        return body.model_dump()

    @app.post("/api/push/test", dependencies=protected)
    def push_test():
        with session_scope(engine) as s:
            n = push.send_test(s, settings, sender=push_sender)
        if n == 0:
            raise HTTPException(status_code=400, detail="no device got the test; turn on notifications first")
        return {"sent": n}

    @app.post("/api/push/action")
    def push_action(body: PushActionBody):
        """Button on a notification. The signed token is the permission."""
        with session_scope(engine) as s:
            try:
                keys = push.handle_action(s, settings, cfg, body.token, body.action)
            except push.ActionError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None
        _execute()
        return {"ok": True, "keys": keys, "write_mode": settings.write_mode.value}

    # ---------- calendars, modules ----------

    from .routers import calendars as calendars_router, system as system_router
    app.include_router(calendars_router.router(ctx))
    app.include_router(system_router.router(ctx))
    for mod in modules.all_modules():
        mod_router = mod.router(ctx)
        if mod_router is not None:
            app.include_router(mod_router)

    # ---------- web UI ----------

    static_dir = settings.frontend_dir or PACKAGE_STATIC
    index = static_dir / "index.html"

    @app.get("/{path:path}", include_in_schema=False)
    def ui(path: str):
        if path.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        if not index.exists():
            return JSONResponse({"detail": "web UI not built (cd frontend && npm run build)"}, status_code=404)
        candidate = (static_dir / path).resolve()
        if path and candidate.is_file() and static_dir.resolve() in candidate.parents:
            if "/immutable/" in path:
                headers = {"Cache-Control": "public, max-age=31536000, immutable"}
            elif path in ("service-worker.js", "manifest.webmanifest"):
                headers = {"Cache-Control": "no-cache"}
            else:
                headers = {}
            return FileResponse(candidate, headers=headers)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    app.state.engine = engine
    app.state.settings = settings
    app.state.cfg = cfg
    app.state.ctx = ctx
    return app
