"""Rule suggestions (trial).

When you decide the same kind of event the same way several times by hand,
this suggests a rule. A "kind" is:
  - the same title from the same calendar, or
  - all-day events from the same calendar.
A series counts once. A suggestion needs at least `min_count` different
events, all decided the same way, and no rule that already covers them.
You can make the rule with one tap, or hide the suggestion.

This is a trial: turn the module off and nothing of it is left except the
rules you made from it.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, col, select

from .. import rules as R
from ..fields import FieldSpec
from ..models import Decision, Event, Source, State
from . import Module, get_settings, register, save

MANUAL = ("web", "push")


def _sig(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]


def find(session: Session, tz, min_count: int = 3, dismissed: set[str] | None = None) -> list[dict]:
    dismissed = dismissed or set()
    names = {s.key: s.name for s in session.exec(select(Source)).all()}
    rows = session.exec(select(Event, Decision).join(Decision, Decision.event_key == Event.key)
                        .where(col(Decision.decided_by).in_(MANUAL),
                               col(Decision.state).in_([State.SHARED, State.SKIPPED, State.CHANGED]))).all()
    groups: dict[tuple, dict] = defaultdict(lambda: {"uids": {}, "events": []})
    for ev, d in rows:
        action = "skip" if d.state == State.SKIPPED else "share"
        keys = []
        title = (ev.title or "").strip()
        if title:
            keys.append(("title", ev.source_key, title.casefold(), title))
        if ev.all_day:
            keys.append(("allday", ev.source_key, "", ""))
        for k in keys:
            g = groups[k]
            g["uids"].setdefault(ev.uid, (action, d.privacy))
            g["events"].append(ev)

    enabled_rules = [R.conditions_of(r) for r in R.ordered_rules(session) if r.enabled]
    out = []
    for (kind, source, _, title), g in groups.items():
        decided = list(g["uids"].values())
        if len(decided) < min_count:
            continue
        actions = {a for a, _ in decided}
        if len(actions) != 1:
            continue
        action = actions.pop()
        sig = _sig(kind, source, title.casefold(), action)
        if sig in dismissed:
            continue
        cond = R.Conditions(sources=[source], title_any=[title] if kind == "title" else [],
                            all_day=True if kind == "allday" else None)
        if any(R.matches(c, ev, tz) for c in enabled_rules for ev in g["events"][:1]):
            continue  # a rule covers these already
        privacy = None
        if action == "share":
            seen = [p for _, p in decided if p]
            privacy = max(set(seen), key=seen.count) if seen else None
        src = names.get(source, source)
        what = f'"{title}" from {src}' if kind == "title" else f"all-day events from {src}"
        verb = "shared" if action == "share" else "skipped"
        rule = R.RuleIn(name=(f"{'Share' if action == 'share' else 'Skip'} {title}" if kind == "title"
                              else f"{'Share' if action == 'share' else 'Skip'} all-day from {src}")[:80],
                        conditions=cond, action=action, privacy=privacy)
        out.append({"id": sig, "text": f"You {verb} {what} {len(decided)} times. Make a rule?",
                    "count": len(decided), "action": action, "rule": rule.model_dump(),
                    "summary": R.describe(cond, names)})
    out.sort(key=lambda x: -x["count"])
    return out


class SuggestionAction(BaseModel):
    id: str
    apply_now: bool = True


@register
class SuggestionsModule(Module):
    key = "suggestions"
    name = "Rule suggestions"
    description = ("Suggests a rule when you decide the same kind of event in the same way several times. "
                   "The suggestions show on the Rules page.")
    trial = True
    fields = [FieldSpec("min_count", "Suggest after this many decisions", "number", default=3,
                        help="Different events (a series counts once), all decided the same way.")]

    def router(self, ctx):
        r = APIRouter(prefix="/api/m/suggestions", dependencies=[*ctx.protected, ctx.module_required(self.key)])

        def current(s: Session) -> list[dict]:
            st = get_settings(s, self.key)
            return find(s, ctx.settings.tz, int(st.get("min_count") or 3), set(st.get("dismissed") or []))

        @r.get("")
        def list_suggestions():
            with ctx.session() as s:
                return current(s)

        @r.post("/dismiss")
        def dismiss(body: SuggestionAction):
            from ..db import session_scope
            with session_scope(ctx.engine) as s:
                st = get_settings(s, self.key)
                st["dismissed"] = sorted(set(st.get("dismissed") or []) | {body.id})[-500:]
                save(s, self.key, settings=st, raw=True)
            return {"ok": True}

        @r.post("/accept")
        def accept(body: SuggestionAction):
            from ..db import session_scope
            with session_scope(ctx.engine) as s:
                found = next((x for x in current(s) if x["id"] == body.id), None)
                if found is None:
                    raise HTTPException(status_code=404, detail="the suggestion is gone")
                rule = R.save_rule(s, R.RuleIn.model_validate(found["rule"]), ctx.cfg)
                applied = R.apply_rules(s, ctx.settings, ctx.cfg, only_rule=rule.id).__dict__ if body.apply_now else None
                rid = rule.id
            ctx.execute()
            return {"ok": True, "rule_id": rid, "applied": applied}

        return r

