"""Backups, problems and retried writes."""

import gzip
import sqlite3
from datetime import datetime, timedelta, timezone

import httpx
from sqlmodel import Session, select

from calmanage import backup, problems
from calmanage.config import WriteMode
from calmanage.db import session_scope
from calmanage.models import PlannedWrite, SyncRun
from calmanage.targets import execute_pending

from .conftest import FAMILY_URL
from .test_api import H, client_for


def test_backup_is_a_valid_database_and_old_ones_go(settings, engine, tmp_path):
    with session_scope(engine) as s:
        s.add(SyncRun(source_key="family", ok=True))
    b = backup.make_backup(settings)
    raw = tmp_path / "restored.db"
    raw.write_bytes(gzip.open(backup.backup_dir(settings) / b.name).read())
    con = sqlite3.connect(raw)
    assert con.execute("select count(*) from syncrun").fetchone()[0] == 1
    con.close()
    # five old backups: the newest 3 always stay, older than keep_days go
    for i in range(5):
        old = backup.make_backup(settings, now=datetime(2026, 1, 1 + i, tzinfo=timezone.utc))
        p = backup.backup_dir(settings) / old.name
        ts = datetime(2026, 1, 1 + i, tzinfo=timezone.utc).timestamp()
        import os
        os.utime(p, (ts, ts))
    backup.prune(settings)
    assert len(backup.list_backups(settings)) == 3
    try:
        backup.path_of(settings, "../calmanage.db")
        raise AssertionError("must refuse")
    except backup.BackupError:
        pass


def test_problems_for_failing_sync_and_failed_writes(engine):
    with session_scope(engine) as s:
        for _ in range(3):
            s.add(SyncRun(source_key="family", ok=False, error="HTTP 500"))
        s.add(PlannedWrite(target_key="ronja-blocked", event_key="e", copy_uid="c1", op="put",
                           mode="live", status="failed", error="Google HTTP 403: no access"))
    with Session(engine) as s:
        found = {p.kind: p for p in problems.find(s)}
    assert found["sync-failed"].title == "Sync failed: Family"
    assert "no access" in found["write-failed"].detail


def test_failed_live_writes_are_tried_again(settings, cfg, engine):
    live = settings.model_copy(update={"write_mode": WriteMode.LIVE})
    cfg.targets[0].allow_writes = True
    calls = []

    def handler(req):
        calls.append(req.method)
        return httpx.Response(500 if len(calls) == 1 else 201)
    with session_scope(engine) as s:
        s.add(PlannedWrite(target_key="ronja-blocked", event_key="e", copy_uid="c1", op="put",
                           payload="X", mode="live"))
    for _ in range(2):
        with session_scope(engine) as s:
            execute_pending(s, live, cfg, client_factory=lambda t: httpx.Client(transport=httpx.MockTransport(handler)))
    with Session(engine) as s:
        assert s.exec(select(PlannedWrite)).one().status == "sent"
    assert calls == ["PUT", "PUT"]


def test_health_strict_and_backup_api(settings, cfg, server):
    server.status[FAMILY_URL] = 500
    c, app = client_for(settings, cfg, server)
    with c:
        assert c.get("/health").json()["problems"] == 0
        for _ in range(3):
            c.post("/api/sync")
        assert c.get("/health").status_code == 200
        r = c.get("/health", params={"strict": 1})
        assert r.status_code == 503 and r.json()["problems"] == 1
        assert c.get("/api/problems").json()[0]["kind"] == "sync-failed"
        made = c.post("/api/backups", headers=H).json()
        assert made["available"] and len(made["files"]) == 1
        name = made["files"][0]["name"]
        assert c.get(f"/api/backups/{name}").status_code == 200
        assert c.get("/api/backups/nope.db.gz").status_code == 404
