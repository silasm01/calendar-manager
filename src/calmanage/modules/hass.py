"""Home Assistant: CalManage data as sensors, and buttons.

Home Assistant reads one JSON address every few minutes with its REST
integration (no MQTT broker needed) and makes sensors from it:
waiting events, problems, the next work shift, and hours and pay this
period. Two buttons call CalManage: "Sync now" and "Scrape now".

Home Assistant uses its own token (made here, in Settings → Modules). That
token can only read this summary and press the two buttons; it cannot
decide events or change settings. The app shows the YAML to paste.
"""

from __future__ import annotations

import secrets as pysecrets
from datetime import datetime, timedelta, timezone
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlmodel import Session, col, select

from .. import __version__, secretbox
from ..models import Event, Source, SyncRun
from . import Module, get_settings, is_enabled, register, save

SCAN_SECONDS = 120


def _token(ctx, session: Session) -> str | None:
    sealed = get_settings(session, "hass").get("token_sealed")
    if not sealed:
        return None
    try:
        return secretbox.unseal(ctx.settings, sealed).get("token")
    except secretbox.SecretError:
        return None


def _new_token(ctx, session: Session) -> str:
    tok = pysecrets.token_urlsafe(32)
    st = get_settings(session, "hass")
    st["token_sealed"] = secretbox.seal(ctx.settings, {"token": tok})
    save(session, "hass", settings=st, raw=True)
    return tok


def _friendly(start: datetime, end: datetime, now: datetime, tz) -> str:
    s, e, n = start.astimezone(tz), end.astimezone(tz), now.astimezone(tz)
    if s.date() == n.date():
        day = "Today"
    elif s.date() == n.date() + timedelta(days=1):
        day = "Tomorrow"
    else:
        day = s.strftime("%a %-d %b")
    return f"{day} {s:%H:%M}–{e:%H:%M}"


def state(ctx, session: Session, now: datetime | None = None) -> dict:
    from .. import problems, push
    from .hours import HoursModule, summary, work_sources
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    tz = ctx.settings.tz
    now_n = now.replace(tzinfo=None)

    probs = problems.find(session, now, ctx=ctx)
    ps = HoursModule.pay_settings(session)
    work = work_sources(session, ps)
    shift = None
    current = None
    if work:
        rows = session.exec(select(Event).where(col(Event.source_key).in_(work), col(Event.removed_at).is_(None),
                                                Event.all_day == False, Event.end > now_n)  # noqa: E712
                            .order_by(col(Event.start)).limit(2)).all()
        for ev in rows:
            st, en = ev.start.replace(tzinfo=timezone.utc), ev.end.replace(tzinfo=timezone.utc)
            item = {"title": ev.title, "start": st.isoformat(), "end": en.isoformat(),
                    "summary": _friendly(st, en, now, tz), "source": ev.source_key}
            if st <= now:
                current = item
            elif shift is None:
                shift = item
    hours = None
    if is_enabled(session, "hours"):
        sm = summary(session, ps, tz, now.astimezone(tz).date(), now)
        hours = {"period_start": sm["period"]["start"], "period_end": sm["period"]["end"],
                 "paid_hours": round(sm["totals"]["paid"] / 60, 2), "done_hours": round(sm["totals"]["done_paid"] / 60, 2),
                 "pay": sm["totals"]["pay"], "done_pay": sm["totals"]["done_pay"], "currency": sm["currency"],
                 "shifts": sm["totals"]["count"]}
    last = session.exec(select(SyncRun).order_by(col(SyncRun.id).desc())).first()
    names = {s.key: s.name for s in session.exec(select(Source)).all()}
    return {
        "waiting": push.waiting_count(session, now),
        "problems": len(probs),
        "problem_titles": [p.title for p in probs][:10],
        "next_shift": shift,
        "working_now": current,
        "work_sources": [names.get(k, k) for k in work],
        "hours": hours,
        "write_mode": ctx.settings.write_mode.value,
        "last_sync": last.finished_at.replace(tzinfo=timezone.utc).isoformat() if last and last.finished_at else None,
        "version": __version__,
    }


def snippet(base: str, has_hours: bool, has_scrape: bool) -> str:
    base = base.rstrip("/")
    lines = [
        "# --- CalManage (paste into configuration.yaml) ---",
        "rest:",
        f"  - resource: {base}/api/m/hass/state",
        "    headers:",
        "      Authorization: !secret calmanage_token",
        f"    scan_interval: {SCAN_SECONDS}",
        "    sensor:",
        "      - name: CalManage waiting",
        "        unique_id: calmanage_waiting",
        "        icon: mdi:inbox-arrow-down",
        "        state_class: measurement",
        '        value_template: "{{ value_json.waiting }}"',
        "      - name: CalManage problems",
        "        unique_id: calmanage_problems",
        "        icon: mdi:alert-circle-outline",
        '        value_template: "{{ value_json.problems }}"',
        "        json_attributes:",
        "          - problem_titles",
        "      - name: CalManage next shift",
        "        unique_id: calmanage_next_shift",
        "        icon: mdi:briefcase-clock",
        "        device_class: timestamp",
        '        value_template: "{{ value_json.next_shift.start if value_json.next_shift else None }}"',
        '        json_attributes_path: "$.next_shift"',
        "        json_attributes:",
        "          - title",
        "          - end",
        "          - summary",
        "      - name: CalManage working now",
        "        unique_id: calmanage_working_now",
        "        icon: mdi:briefcase",
        '        value_template: "{{ \'on\' if value_json.working_now else \'off\' }}"',
    ]
    if has_hours:
        lines += [
            "      - name: CalManage paid hours",
            "        unique_id: calmanage_paid_hours",
            "        icon: mdi:clock-outline",
            "        unit_of_measurement: h",
            '        value_template: "{{ value_json.hours.paid_hours if value_json.hours else None }}"',
            '        json_attributes_path: "$.hours"',
            "        json_attributes:",
            "          - period_start",
            "          - period_end",
            "          - done_hours",
            "          - shifts",
            "      - name: CalManage pay",
            "        unique_id: calmanage_pay",
            "        icon: mdi:cash",
            "        unit_of_measurement: kr",
            '        value_template: "{{ value_json.hours.pay if value_json.hours else None }}"',
            '        json_attributes_path: "$.hours"',
            "        json_attributes:",
            "          - done_pay",
        ]
    lines += [
        "",
        "rest_command:",
        "  calmanage_sync:",
        f"    url: {base}/api/m/hass/sync",
        "    method: POST",
        "    headers:",
        "      Authorization: !secret calmanage_token",
    ]
    if has_scrape:
        lines += [
            "  calmanage_scrape:",
            f"    url: {base}/api/m/hass/scrape",
            "    method: POST",
            "    headers:",
            "      Authorization: !secret calmanage_token",
        ]
    lines += [
        "",
        "template:",
        "  - button:",
        "      - name: CalManage sync now",
        "        unique_id: calmanage_sync_now",
        "        icon: mdi:sync",
        "        press:",
        "          - action: rest_command.calmanage_sync",
    ]
    if has_scrape:
        lines += [
            "      - name: CalManage scrape now",
            "        unique_id: calmanage_scrape_now",
            "        icon: mdi:briefcase-download",
            "        press:",
            "          - action: rest_command.calmanage_scrape",
        ]
    return "\n".join(lines) + "\n"


@register
class HassModule(Module):
    key = "hass"
    name = "Home Assistant"
    description = ("CalManage data as Home Assistant sensors (waiting events, problems, next shift, hours and "
                   "pay) and two buttons (Sync now, Scrape now). Uses the REST integration: no MQTT needed.")

    def router(self, ctx):
        login = APIRouter(prefix="/api/m/hass", dependencies=[*ctx.protected, ctx.module_required(self.key)])
        open_ = APIRouter(prefix="/api/m/hass", dependencies=[ctx.module_required(self.key)])

        def ha_auth(authorization: Annotated[Optional[str], Header()] = None):
            with ctx.session() as s:
                tok = _token(ctx, s)
            if not tok or not authorization or not pysecrets.compare_digest(authorization, f"Bearer {tok}"):
                raise HTTPException(status_code=401, detail="wrong Home Assistant token")

        # ----- for the app (login) -----

        @login.get("/setup")
        def setup(request: Request):
            from ..db import session_scope
            with session_scope(ctx.engine) as s:
                tok = _token(ctx, s) or _new_token(ctx, s)
                has_hours, has_scrape = is_enabled(s, "hours"), is_enabled(s, "samesystem")
            base = f"{request.headers.get('x-forwarded-proto', request.url.scheme)}://{request.headers.get('host', request.url.netloc)}"
            return {"token": tok, "secret_line": f'calmanage_token: "Bearer {tok}"',
                    "yaml": snippet(base, has_hours, has_scrape), "scan_seconds": SCAN_SECONDS}

        @login.post("/token")
        def new_token():
            from ..db import session_scope
            with session_scope(ctx.engine) as s:
                tok = _new_token(ctx, s)
            return {"token": tok, "secret_line": f'calmanage_token: "Bearer {tok}"'}

        @login.get("/preview")
        def preview():
            with ctx.session() as s:
                return state(ctx, s)

        # ----- for Home Assistant (its token) -----

        @open_.get("/state", dependencies=[Depends(ha_auth)])
        def get_state():
            with ctx.session() as s:
                return state(ctx, s)

        @open_.post("/sync", dependencies=[Depends(ha_auth)])
        def sync_now():
            runs = ctx.run_sync()
            if runs is None:
                return {"ok": True, "note": "a sync is already running"}
            return {"ok": all(r.ok for r in runs), "sources": len(runs)}

        @open_.post("/scrape", dependencies=[Depends(ha_auth)])
        def scrape_now():
            from .samesystem import _call
            with ctx.session() as s:
                if not is_enabled(s, "samesystem"):
                    raise HTTPException(status_code=404, detail="the SameSystem module is off")
            from ..sources import plugin_for
            got = [_call(plugin_for(c, ctx.settings), "POST", "/run")
                   for c in ctx.cfg.sources if c.kind == "samesystem" and c.enabled]
            if not got:
                raise HTTPException(status_code=400, detail="no SameSystem source")
            return {"ok": all(g.get("ok") for g in got)}

        # one router object for the app: both parts
        r = APIRouter()
        r.include_router(login)
        r.include_router(open_)
        return r
