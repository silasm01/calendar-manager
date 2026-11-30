"""Problems and backups."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from .. import backup, problems
from ..context import Ctx


def router(ctx: Ctx) -> APIRouter:
    r = APIRouter(dependencies=ctx.protected)

    @r.get("/api/problems")
    def list_problems():
        with ctx.session() as s:
            return [p.as_dict() for p in problems.find(s, ctx=ctx)]

    def listing() -> dict:
        try:
            files = backup.list_backups(ctx.settings)
            folder = str(backup.backup_dir(ctx.settings))
        except backup.BackupError as exc:
            return {"available": False, "error": str(exc), "files": []}
        with ctx.session() as s:
            err = backup.last_error(s)
        return {"available": True, "folder": folder, "keep_days": ctx.settings.backup_keep_days, "error": err,
                "files": [{"name": b.name, "size": b.size, "created": b.created.isoformat()} for b in files]}

    @r.get("/api/backups")
    def list_backups():
        return listing()

    @r.post("/api/backups")
    def backup_now():
        try:
            backup.make_backup(ctx.settings)
        except backup.BackupError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return listing()

    @r.get("/api/backups/{name}")
    def download(name: str):
        try:
            path = backup.path_of(ctx.settings, name)
        except backup.BackupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        return FileResponse(path, media_type="application/gzip", filename=name)

    return r
