"""Web Push notifications.

After each sync the app tells you about:
- new events that no rule decided (one push per event or series, with
  "Share" and "Skip" buttons),
- changed events that could not update because of an overlap,
- problems (calmanage.problems): a calendar that failed to sync 3 times in
  a row, failed writes, a failed backup, module checks.

If more than `summary_over` items arrive at once, you get one summary push.
During quiet hours the items wait and come as one summary when quiet
hours end. Each item is told only once.

Pushes only inform. A button press makes the same decision as the inbox,
so dry-run mode still applies.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Literal, Optional

from pydantic import BaseModel, Field, field_validator
from sqlmodel import Session, col, select

from . import decisions
from .auth import _key as signing_key
from .config import CalendarConfig, Settings
from .models import AppMeta, Decision, Event, PushNotice, PushSubscription, Route, Source, State, SyncRun, utcnow

log = logging.getLogger(__name__)

TOKEN_DAYS = 14


# ---------- preferences ----------

class PushPrefs(BaseModel):
    enabled: bool = True
    quiet_start: Optional[str] = "22:00"   # local HH:MM; None = no quiet hours
    quiet_end: Optional[str] = "07:00"
    summary_over: int = Field(default=3, ge=1, le=50)
    daily_at: Optional[str] = None          # local HH:MM for one daily summary; None = off
    later_hours: int = Field(default=3, ge=1, le=72)   # "Later" on a push hides the event this long

    @field_validator("quiet_start", "quiet_end", "daily_at")
    @classmethod
    def _hhmm(cls, v):
        if v in (None, ""):
            return None
        h, _, m = v.partition(":")
        if not (h.isdigit() and m.isdigit() and 0 <= int(h) < 24 and 0 <= int(m) < 60 and len(m) == 2):
            raise ValueError("use HH:MM")
        return f"{int(h):02d}:{m}"


def get_prefs(session: Session) -> PushPrefs:
    row = session.get(AppMeta, "push_prefs")
    return PushPrefs.model_validate_json(row.value) if row else PushPrefs()


def save_prefs(session: Session, prefs: PushPrefs) -> None:
    row = session.get(AppMeta, "push_prefs") or AppMeta(key="push_prefs", value="")
    row.value = prefs.model_dump_json()
    session.add(row)


def in_quiet(prefs: PushPrefs, local: datetime) -> bool:
    if not prefs.quiet_start or not prefs.quiet_end or prefs.quiet_start == prefs.quiet_end:
        return False
    now = local.hour * 60 + local.minute
    start = int(prefs.quiet_start[:2]) * 60 + int(prefs.quiet_start[3:])
    end = int(prefs.quiet_end[:2]) * 60 + int(prefs.quiet_end[3:])
    return start <= now < end if start < end else (now >= start or now < end)


# ---------- VAPID keys ----------

def _vapid(session: Session):
    from py_vapid import Vapid02 as Vapid  # RFC 8292 "vapid t=..., k=..." header
    row = session.get(AppMeta, "vapid_private_pem")
    if row is None:
        v = Vapid()
        v.generate_keys()
        row = AppMeta(key="vapid_private_pem", value=v.private_pem().decode())
        session.add(row)
        session.commit()
        return v
    return Vapid.from_pem(row.value.encode())


def public_key(session: Session) -> str:
    from cryptography.hazmat.primitives import serialization
    v = _vapid(session)
    raw = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


# ---------- action tokens ----------
# A notification button must work even if the session cookie has expired.
# The token allows exactly the actions in it, for one event, for 14 days.

def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def make_action_token(session: Session, event_key: str, actions: list[str], series: bool = False) -> str:
    body = _b64(json.dumps({"p": "push-action", "e": event_key, "a": actions, "s": series,
                            "exp": int(time.time()) + TOKEN_DAYS * 86400}).encode())
    sig = _b64(hmac.new(signing_key(session), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def read_action_token(session: Session, token: str) -> dict | None:
    if not token or token.count(".") != 1:
        return None
    body, sig = token.split(".")
    good = _b64(hmac.new(signing_key(session), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, good):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except ValueError:
        return None
    if data.get("p") != "push-action" or int(data.get("exp", 0)) < time.time():
        return None
    return data


class ActionError(ValueError):
    pass


def handle_action(session: Session, settings: Settings, cfg: CalendarConfig, token: str,
                  action: Literal["share", "skip", "later"]) -> list[str]:
    data = read_action_token(session, token)
    if data is None:
        raise ActionError("the link is not valid or has expired")
    if action not in data["a"]:
        raise ActionError("this action is not allowed for this notification")
    key = data["e"]
    d = session.get(Decision, key)
    ev = session.get(Event, key)
    if ev is None or ev.removed_at is not None:
        raise ActionError("the event was deleted")
    if d is not None and d.state not in (State.NEW, State.CHANGED):
        raise ActionError(f"already decided ({d.state.value})")
    if action == "later":
        until = datetime.now(timezone.utc) + timedelta(hours=get_prefs(session).later_hours)
        return decisions.snooze(session, key, until, series=bool(data.get("s")))
    fn = decisions.share if action == "share" else decisions.skip
    return fn(session, settings, cfg, key, by="push", series=bool(data.get("s")))


# ---------- sending ----------

Sender = Callable[[PushSubscription, dict], None]


class Gone(Exception):
    """The push service says the subscription no longer exists."""


def webpush_sender(session: Session, settings: Settings) -> Sender:
    from pywebpush import WebPushException, webpush
    vapid = _vapid(session)

    def send(sub: PushSubscription, payload: dict) -> None:
        try:
            webpush({"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
                    data=json.dumps(payload), vapid_private_key=vapid,
                    vapid_claims={"sub": settings.vapid_subject}, ttl=24 * 3600, timeout=10)
        except WebPushException as exc:
            status = getattr(exc.response, "status_code", None)
            if status in (404, 410):
                raise Gone() from exc
            raise
    return send


def send_all(session: Session, payload: dict, sender: Sender) -> int:
    sent = 0
    for sub in session.exec(select(PushSubscription)).all():
        try:
            sender(sub, payload)
            sub.last_ok_at, sub.failures = utcnow(), 0
            session.add(sub)
            sent += 1
        except Gone:
            log.info("push subscription %s is gone; removed", sub.id)
            session.delete(sub)
        except Exception as exc:  # noqa: BLE001
            sub.failures += 1
            session.add(sub)
            log.warning("push to subscription %s failed: %s", sub.id, exc)
    return sent


# ---------- what to tell ----------

@dataclass
class Item:
    dedupe: str
    kind: str
    event_key: Optional[str]
    title: str
    body: str
    actions: list[dict]
    token: Optional[str]


def _fmt(ev: Event, tz) -> str:
    if ev.all_day and ev.start_date:
        d = datetime.fromisoformat(ev.start_date)
        return f"{d:%a} {d.day} {d:%b} · all day"
    s = ev.start.replace(tzinfo=timezone.utc).astimezone(tz)
    e = ev.end.replace(tzinfo=timezone.utc).astimezone(tz)
    return f"{s:%a} {s.day} {s:%b %H:%M}–{e:%H:%M}"


def _share_label(session: Session, source_key: str) -> str:
    r = session.exec(select(Route).where(Route.source_key == source_key, Route.enabled == True,  # noqa: E712
                                         Route.mode == "ask")).first()
    return "Share as busy" if (r and r.default_privacy == "busy") else "Share"


LATER = {"action": "later", "title": "Later"}   # a third button; phones that show two drop it


def collect(session: Session, settings: Settings, now: datetime) -> list[Item]:
    """Items nobody was told about yet (no PushNotice with the same dedupe)."""
    tz = settings.tz
    now_n = now.astimezone(timezone.utc).replace(tzinfo=None)
    told = set(session.exec(select(PushNotice.dedupe)).all())
    names = {s.key: s.name for s in session.exec(select(Source)).all()}
    routed = decisions.ask_sources(session)  # only "ask" routes need a decision
    items: list[Item] = []

    rows = session.exec(select(Event, Decision).join(Decision, Decision.event_key == Event.key)
                        .where(col(Event.removed_at).is_(None), Event.end > now_n,
                               col(Decision.state).in_([State.NEW, State.CHANGED]))
                        .order_by(col(Event.start))).all()
    series_done: set[tuple[str, str]] = set()
    for ev, d in rows:
        if ev.source_key not in routed:
            continue
        src = names.get(ev.source_key, ev.source_key)
        if d.snoozed_until is not None and d.snoozed_until > now_n:
            continue  # "decide later": not yet
        if d.state == State.NEW and d.decided_by is None:
            dedupe = f"new|{ev.key}"
            if d.snoozed_until is not None:  # the snooze is over: tell you again
                dedupe = f"again|{ev.key}|{d.snoozed_until:%Y%m%d%H%M}"
            if dedupe in told:
                continue
            if ev.is_recurring:
                sk = (ev.source_key, ev.uid)
                if sk in series_done:
                    # The series push covers this date too: record it as told.
                    session.add(PushNotice(dedupe=dedupe, kind="new", event_key=ev.key, sent_at=now_n))
                    continue
                series_done.add(sk)
                n = sum(1 for e2, d2 in rows if e2.source_key == ev.source_key and e2.uid == ev.uid
                        and d2.state == State.NEW and d2.decided_by is None
                        and not (d2.snoozed_until and d2.snoozed_until > now_n))
                body = f"{_fmt(ev, tz)}" + (f" · {n} dates" if n > 1 else "")
                share = "Share all" if n > 1 else _share_label(session, ev.source_key)
                token = make_action_token(session, ev.key, ["share", "skip", "later"], series=n > 1)
                items.append(Item(dedupe, "new", ev.key, f"{src}: {ev.title or '(no title)'}", body,
                                  [{"action": "share", "title": share}, {"action": "skip", "title": "Skip"},
                                   LATER], token))
            else:
                token = make_action_token(session, ev.key, ["share", "skip", "later"])
                items.append(Item(dedupe, "new", ev.key, f"{src}: {ev.title or '(no title)'}", _fmt(ev, tz),
                                  [{"action": "share", "title": _share_label(session, ev.source_key)},
                                   {"action": "skip", "title": "Skip"}, LATER], token))
        elif d.state == State.CHANGED and d.conflict:
            dedupe = f"changed|{ev.key}|{hashlib.sha256(d.conflict.encode()).hexdigest()[:12]}"
            if dedupe in told:
                continue
            token = make_action_token(session, ev.key, ["share", "skip"])
            items.append(Item(dedupe, "changed", ev.key, f"{ev.title or 'Event'} moved – check it",
                              f"{_fmt(ev, tz)}. {d.conflict}",
                              [{"action": "share", "title": "Update copy"}, {"action": "skip", "title": "Remove"}],
                              token))

    # Problems: failing syncs, failed writes, backups, module checks.
    from .problems import find
    for pr in find(session, now):
        if pr.key not in told:
            items.append(Item(pr.key, "problem", None, pr.title, pr.detail[:200], [], None))
    return items


def _payload(item: Item) -> dict:
    url = f"/?event={item.event_key}" if item.event_key else "/settings"
    return {"title": item.title, "body": item.body, "tag": item.dedupe, "url": url,
            "actions": item.actions, "token": item.token}


@dataclass
class NotifyReport:
    sent: int = 0
    held: int = 0
    summarized: int = 0


def notify(session: Session, settings: Settings, now: datetime | None = None,
           sender: Sender | None = None) -> NotifyReport:
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    now_n = now.replace(tzinfo=None)
    rep = NotifyReport()
    prefs = get_prefs(session)
    fresh = collect(session, settings, now)
    has_subs = session.exec(select(PushSubscription)).first() is not None

    if not prefs.enabled or not has_subs:
        # Record them as told: turning push on later must not send old news.
        for it in fresh:
            session.add(PushNotice(dedupe=it.dedupe, kind=it.kind, event_key=it.event_key,
                                   title=it.title, body=it.body, sent_at=now_n))
        return rep

    if in_quiet(prefs, now.astimezone(settings.tz)):
        for it in fresh:
            session.add(PushNotice(dedupe=it.dedupe, kind=it.kind, event_key=it.event_key,
                                   title=it.title, body=it.body, held=True))
            rep.held += 1
        return rep

    # Quiet hours are over: held items that still need you go into the count.
    held = session.exec(select(PushNotice).where(PushNotice.held == True,  # noqa: E712
                                                 col(PushNotice.sent_at).is_(None))).all()
    still = []
    for n in held:
        d = session.get(Decision, n.event_key) if n.event_key else None
        if n.event_key is None or (d and d.state in (State.NEW, State.CHANGED)):
            still.append(n)
        n.sent_at = now_n
        session.add(n)

    sender = sender or webpush_sender(session, settings)
    total = len(fresh) + len(still)
    if total == 0:
        return rep
    if len(still) or total > prefs.summary_over:
        title = "Good morning" if still else "CalManage"
        body = f"{total} {'event needs' if total == 1 else 'events need'} a decision"
        failed = [it for it in fresh if it.kind == "problem"]
        if failed:
            body += " · " + "; ".join(it.title for it in failed)
        rep.sent += send_all(session, {"title": title, "body": body, "tag": "summary", "url": "/",
                                       "actions": [], "token": None}, sender)
        rep.summarized = total
    else:
        for it in fresh:
            rep.sent += send_all(session, _payload(it), sender)
    for it in fresh:
        session.add(PushNotice(dedupe=it.dedupe, kind=it.kind, event_key=it.event_key,
                               title=it.title, body=it.body, sent_at=now_n))
    return rep


def waiting_count(session: Session, now: datetime) -> int:
    """Events in the inbox now (new or changed, ask routes, not snoozed, not ended)."""
    now_n = now.astimezone(timezone.utc).replace(tzinfo=None)
    routed = decisions.ask_sources(session)
    rows = session.exec(select(Event, Decision).join(Decision, Decision.event_key == Event.key)
                        .where(col(Event.removed_at).is_(None), Event.end > now_n,
                               col(Decision.state).in_([State.NEW, State.CHANGED]))).all()
    return sum(1 for ev, d in rows if ev.source_key in routed
               and not (d.snoozed_until and d.snoozed_until > now_n)
               and (d.state == State.NEW or d.conflict))


def daily_summary(session: Session, settings: Settings, now: datetime | None = None,
                  sender: Sender | None = None) -> bool:
    """One push a day at prefs.daily_at, if something waits. Runs every few minutes."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    prefs = get_prefs(session)
    if not prefs.enabled or not prefs.daily_at:
        return False
    local = now.astimezone(settings.tz)
    if local.strftime("%H:%M") < prefs.daily_at:
        return False
    today = local.date().isoformat()
    row = session.get(AppMeta, "daily_summary_sent") or AppMeta(key="daily_summary_sent", value="")
    if row.value == today:
        return False
    row.value = today
    session.add(row)
    from .problems import find
    n = waiting_count(session, now)
    probs = find(session, now)
    if n == 0 and not probs:
        return False
    parts = []
    if n:
        parts.append(f"{n} {'event needs' if n == 1 else 'events need'} a decision")
    if probs:
        parts.append("; ".join(p.title for p in probs[:3]))
    sender = sender or webpush_sender(session, settings)
    send_all(session, {"title": "Today in CalManage", "body": " · ".join(parts), "tag": "daily", "url": "/",
                       "actions": [], "token": None}, sender)
    return True


def send_test(session: Session, settings: Settings, sender: Sender | None = None) -> int:
    sender = sender or webpush_sender(session, settings)
    return send_all(session, {"title": "CalManage", "body": "Test: notifications work on this device.",
                              "tag": "test", "url": "/settings/notifications", "actions": [], "token": None}, sender)
