"""Settings → Calendars and Modules: add, change, test and delete sources and targets."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import col, select

from .. import modules, store
from ..config import SourceConfig, TargetConfig
from ..context import Ctx
from ..db import session_scope
from ..models import Source, SyncRun, Target


class SourceBody(BaseModel):
    key: Optional[str] = Field(default=None, max_length=40)
    name: str = Field(max_length=80)
    kind: Optional[str] = Field(default=None, max_length=40)
    color: str = Field(default="#5C616A", max_length=20)
    enabled: bool = True
    protect: bool = False
    options: dict[str, Any] = {}


class TargetBody(BaseModel):
    key: Optional[str] = Field(default=None, max_length=40)
    name: str = Field(max_length=80)
    kind: Optional[str] = Field(default=None, max_length=40)
    allow_writes: bool = False
    options: dict[str, Any] = {}


class ModuleBody(BaseModel):
    enabled: Optional[bool] = None
    settings: Optional[dict[str, Any]] = None


def router(ctx: Ctx) -> APIRouter:
    r = APIRouter(dependencies=ctx.protected)
    settings = ctx.settings

    def kinds_on(infos, session) -> list[dict]:
        return [i.describe() for i in infos if modules.kind_enabled(session, i.module)]

    @r.get("/api/catalog")
    def catalog():
        from ..sources import catalog as source_catalog
        from ..targets import catalog as target_catalog
        email = None
        if settings.google_credentials:
            try:
                from ..targets.google import load_credentials
                email = load_credentials(settings.google_credentials).get("client_email")
            except Exception:  # noqa: BLE001
                email = None
        with ctx.session() as s:
            return {"sources": kinds_on(source_catalog(), s), "targets": kinds_on(target_catalog(), s),
                    "service_account": email}

    # ---------- sources ----------

    def source_rows(s) -> list[dict]:
        out = []
        for row in s.exec(select(Source).order_by(Source.name)).all():
            last = s.exec(select(SyncRun).where(SyncRun.source_key == row.key)
                          .order_by(col(SyncRun.id).desc())).first()
            out.append({**store.describe_source(row, settings),
                        "last_sync": last.model_dump(mode="json") if last else None})
        return out

    @r.get("/api/config/sources")
    def list_sources():
        with ctx.session() as s:
            return source_rows(s)

    def _save_source(body: SourceBody, key: str | None):
        with session_scope(ctx.engine) as s:
            try:
                store.save_source(s, settings, body.model_dump(), key)
            except store.StoreError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None
        ctx.refresh()
        return key or body.key

    @r.post("/api/config/sources")
    def add_source(body: SourceBody):
        key = _save_source(body, None)
        ctx.run_sync(only=key)
        with ctx.session() as s:
            return next(x for x in source_rows(s) if x["key"] == key)

    @r.put("/api/config/sources/{key}")
    def change_source(key: str, body: SourceBody):
        _save_source(body, key)
        with ctx.session() as s:
            return next(x for x in source_rows(s) if x["key"] == key)

    @r.delete("/api/config/sources/{key}")
    def delete_source(key: str):
        with session_scope(ctx.engine) as s:
            if s.get(Source, key) is None:
                raise HTTPException(status_code=404, detail="unknown source")
            n = store.remove_source_copies(s, settings, ctx.cfg, key)
        ctx.execute()
        with session_scope(ctx.engine) as s:
            store.drop_source(s, key)
        ctx.refresh()
        return {"ok": True, "copies_removed": n}

    @r.post("/api/config/sources/test")
    def test_source(body: SourceBody):
        """Fetch once with the given settings, without saving them. Only reads."""
        from ..http import read_only_client
        from ..sources import plugin_for
        with ctx.session() as s:
            try:
                data = body.model_dump()
                existing = bool(body.key) and s.get(Source, body.key) is not None
                if not existing:
                    data["key"] = "preview"
                row = store.save_source(s, settings, data, body.key if existing else None)
                opts = store.load_options(row, settings)
                conf = SourceConfig.model_construct(key=row.key or "test", name=row.name, kind=row.kind,
                                                    color=row.color, enabled=True, protect=False, options=opts)
            except store.StoreError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None
            finally:
                s.rollback()  # a test never saves
        plugin = plugin_for(conf, settings)
        now = datetime.now(timezone.utc)
        factory = ctx.client_factory or (lambda: read_only_client(settings.http_timeout_seconds))
        try:
            with factory() as client:
                occ = plugin.fetch(client, window_start=now, window_end=now + timedelta(days=settings.sync_window_days),
                                   tz=settings.tz)
        except Exception as exc:  # noqa: BLE001
            text = f"{type(exc).__name__}: {exc}"
            for secret in plugin.secrets():
                text = text.replace(secret, "<secret>")
            return {"ok": False, "error": text[:400]}
        occ.sort(key=lambda o: o.start)
        return {"ok": True, "count": len(occ), "days": settings.sync_window_days,
                "first": [{"title": o.title, "start": o.start.isoformat(), "all_day": o.all_day} for o in occ[:5]]}

    # ---------- targets ----------

    def target_rows(s) -> list[dict]:
        from ..targets import is_live
        out = []
        for row in s.exec(select(Target).order_by(Target.name)).all():
            try:
                live = is_live(ctx.cfg.target(row.key), settings)
            except KeyError:
                live = False
            out.append({**store.describe_target(row, settings), "live": live})
        return out

    @r.get("/api/config/targets")
    def list_targets():
        with ctx.session() as s:
            return target_rows(s)

    def _save_target(body: TargetBody, key: str | None):
        with session_scope(ctx.engine) as s:
            try:
                store.save_target(s, settings, body.model_dump(), key)
            except store.StoreError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None
        ctx.refresh()
        k = key or body.key
        with ctx.session() as s:
            return next(x for x in target_rows(s) if x["key"] == k)

    @r.post("/api/config/targets")
    def add_target(body: TargetBody):
        return _save_target(body, None)

    @r.put("/api/config/targets/{key}")
    def change_target(key: str, body: TargetBody):
        out = _save_target(body, key)
        ctx.execute()   # writes may wait for "Allow writes"
        return out

    @r.delete("/api/config/targets/{key}")
    def delete_target(key: str):
        with session_scope(ctx.engine) as s:
            if s.get(Target, key) is None:
                raise HTTPException(status_code=404, detail="unknown target")
            n = store.remove_target_copies(s, settings, ctx.cfg, key)
        ctx.execute()
        with session_scope(ctx.engine) as s:
            store.drop_target(s, key)
        ctx.refresh()
        return {"ok": True, "copies_removed": n}

    @r.post("/api/config/targets/test")
    def test_target(body: TargetBody):
        """A read-only check with the given settings, without saving them."""
        from ..targets import check_target
        with ctx.session() as s:
            try:
                data = body.model_dump()
                existing = bool(body.key) and s.get(Target, body.key) is not None
                if not existing:
                    data["key"] = "preview"
                row = store.save_target(s, settings, data, body.key if existing else None)
                opts = store.load_options(row, settings)
                conf = TargetConfig.model_construct(key=row.key or "test", name=row.name, kind=row.kind,
                                                    allow_writes=False, options=opts)
            except store.StoreError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None
            finally:
                s.rollback()  # a test never saves
        try:
            text = check_target(conf, settings, ctx.write_client_factory)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "result": f"{type(exc).__name__}: {exc}"[:400]}
        return {"ok": text.startswith("OK") or "HTTP 2" in text, "result": text}

    # ---------- modules ----------

    @r.get("/api/modules")
    def list_modules():
        with ctx.session() as s:
            return [m.describe(s) for m in modules.all_modules()]

    @r.put("/api/modules/{key}")
    def change_module(key: str, body: ModuleBody):
        try:
            mod = modules.get(key)
        except KeyError:
            raise HTTPException(status_code=404, detail="unknown module") from None
        with session_scope(ctx.engine) as s:
            try:
                modules.save(s, key, enabled=body.enabled, settings=body.settings)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None
        with ctx.session() as s:
            return mod.describe(s)

    return r

