"""Things that are wrong and need you: failing syncs, failed writes, backups.

The app shows them at the top of the inbox, sends a push for each new one,
and /health lists them (with ?strict=1 it answers 503 while there are any,
for a monitor such as Uptime Kuma). Modules can add their own (for example
old SameSystem data).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone

from sqlmodel import Session, col, select

from .models import PlannedWrite, Source, SyncRun, Target

FAIL_LIMIT = 3            # failed syncs in a row before it is a problem
WRITE_WINDOW = timedelta(hours=24)


@dataclass
class Problem:
    key: str              # stable while it is the same problem (push dedupe)
    kind: str             # sync-failed | write-failed | backup-failed | <module>
    title: str
    detail: str = ""
    link: str = "/settings"

    def as_dict(self) -> dict:
        return asdict(self)


def find(session: Session, now: datetime | None = None, ctx=None) -> list[Problem]:
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    now_n = now.replace(tzinfo=None)
    out: list[Problem] = []

    from . import modules
    from .sources import source_class
    for src in session.exec(select(Source).where(Source.enabled == True)).all():  # noqa: E712
        try:
            if not modules.kind_enabled(session, source_class(src.kind).module):
                continue
        except ValueError:
            pass
        last = session.exec(select(SyncRun).where(SyncRun.source_key == src.key)
                            .order_by(col(SyncRun.id).desc()).limit(FAIL_LIMIT)).all()
        if len(last) == FAIL_LIMIT and not any(r.ok for r in last):
            ok_before = session.exec(select(SyncRun).where(SyncRun.source_key == src.key, SyncRun.ok == True)  # noqa: E712
                                     .order_by(col(SyncRun.id).desc())).first()
            out.append(Problem(f"sync-failed|{src.key}|{ok_before.id if ok_before else 0}", "sync-failed",
                               f"Sync failed: {src.name}",
                               f"{FAIL_LIMIT} failed syncs in a row. {last[0].error[:160]}", "/settings/calendars"))

    names = {t.key: t.name for t in session.exec(select(Target)).all()}
    failed = session.exec(select(PlannedWrite).where(PlannedWrite.status == "failed",
                                                     col(PlannedWrite.created_at) > now_n - WRITE_WINDOW)
                          .order_by(col(PlannedWrite.id).desc())).all()
    by_target: dict[str, list[PlannedWrite]] = {}
    for pw in failed:
        by_target.setdefault(pw.target_key, []).append(pw)
    for tkey, writes in by_target.items():
        day = writes[0].created_at.strftime("%Y%m%d")
        n = len(writes)
        out.append(Problem(f"write-failed|{tkey}|{day}", "write-failed",
                           f"{n} {'write' if n == 1 else 'writes'} to {names.get(tkey, tkey)} failed",
                           writes[0].error[:200], "/settings/writes"))

    from .backup import last_error
    err = last_error(session)
    if err:
        out.append(Problem(f"backup-failed|{now:%Y%m%d}", "backup-failed", "The nightly backup failed", err, "/settings/backups"))

    if ctx is None:
        from .context import current
        ctx = current()
    if ctx is not None:
        for mod in modules.all_modules():
            if modules.is_enabled(session, mod.key):
                try:
                    out.extend(mod.problems(ctx, session, now))
                except Exception as exc:  # noqa: BLE001
                    out.append(Problem(f"module|{mod.key}", mod.key, f"{mod.name}: check failed", str(exc)[:200],
                                       "/settings/modules"))
    return out
