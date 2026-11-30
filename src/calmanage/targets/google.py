"""Google Calendar target, with a service account.

Set-up (once):
1. In Google Cloud: make a project, turn on the Google Calendar API, make a
   service account, and download a JSON key for it.
2. In Google Calendar: share each target calendar with the service
   account's email address, with "Make changes to events".
3. Put the key file where the app can read it, and set
   CALMANAGE_GOOGLE_CREDENTIALS (or credentials_file on the target).

Each copy gets a stable event ID made from the copy UID, so a repeated
write replaces the same event. Copies have no reminders, so the people who
see the calendar get no alerts for them.
"""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import httpx

from ..copies import Effective, copy_times
from ..models import Event
from ..fields import FieldSpec
from . import TargetWriter, register

API = "https://www.googleapis.com/calendar/v3"
SCOPE = "https://www.googleapis.com/auth/calendar.events https://www.googleapis.com/auth/calendar.readonly"

_tokens: dict[str, tuple[str, float]] = {}
_token_lock = threading.Lock()


def event_id(copy_uid: str) -> str:
    """Google event IDs use only a-v and 0-9. "cm" + hex digits fits that."""
    return "cm" + copy_uid.rsplit("-", 1)[-1]


def render_google(event: Event, eff: Effective, copy_uid: str) -> tuple[str, str]:
    start, end = copy_times(event, eff)
    if eff.privacy == "busy":
        summary, description, location = "Busy", "", ""
    elif eff.privacy == "title":
        summary, description, location = event.title or "Busy", "", ""
    else:
        summary, description, location = event.title or "Busy", event.description, event.location

    def when(v):
        if isinstance(v, datetime):
            return {"dateTime": v.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        return {"date": v.isoformat()}

    body = {
        "id": event_id(copy_uid),
        "status": "confirmed",
        "summary": summary,
        "start": when(start),
        "end": when(end),
        "transparency": "opaque",
        "reminders": {"useDefault": False, "overrides": []},
        "extendedProperties": {"private": {"calmanage": "1", "calmanagePrivacy": eff.privacy}},
    }
    if description:
        body["description"] = description
    if location:
        body["location"] = location
    stable = "|".join([copy_uid, str(start), str(end), summary, description, location, eff.privacy])
    return (json.dumps(body, ensure_ascii=False, sort_keys=True),
            hashlib.sha256(stable.encode("utf-8")).hexdigest()[:32])


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _signed_jwt(info: dict, now: int) -> str:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    header = {"alg": "RS256", "typ": "JWT", "kid": info.get("private_key_id", "")}
    claims = {"iss": info["client_email"], "scope": SCOPE,
              "aud": info.get("token_uri", "https://oauth2.googleapis.com/token"),
              "iat": now, "exp": now + 3600}
    signing_input = f"{_b64(json.dumps(header).encode())}.{_b64(json.dumps(claims).encode())}"
    key = serialization.load_pem_private_key(info["private_key"].encode(), password=None)
    sig = key.sign(signing_input.encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{signing_input}.{_b64(sig)}"


def load_credentials(path: Path) -> dict:
    try:
        info = json.loads(Path(path).read_text())
    except FileNotFoundError:
        raise LookupError(f"Google key file not found: {path}") from None
    if info.get("type") != "service_account" or "private_key" not in info:
        raise LookupError("the Google key file is not a service account key")
    return info


CALENDAR_ID_FIELD = FieldSpec(
    "calendar_id", "Calendar ID", required=True, placeholder="...@group.calendar.google.com",
    help="Google Calendar → Settings and sharing → Integrate calendar → Calendar ID.")
CREDENTIALS_FIELD = FieldSpec(
    "credentials_file", "Service account key file",
    help="Path inside the container. Empty: CALMANAGE_GOOGLE_CREDENTIALS.")


def access_token(info: dict, client: httpx.Client) -> str:
    """A cached access token for the service account (one login per hour)."""
    email = info["client_email"]
    with _token_lock:
        tok = _tokens.get(email)
        if tok and tok[1] - 60 > time.time():
            return tok[0]
        now = int(time.time())
        r = client.post(info.get("token_uri", "https://oauth2.googleapis.com/token"),
                        data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                              "assertion": _signed_jwt(info, now)})
        if r.status_code != 200:
            raise RuntimeError(f"Google login failed: HTTP {r.status_code} {r.text[:200]}")
        data = r.json()
        _tokens[email] = (data["access_token"], now + int(data.get("expires_in", 3600)))
        return data["access_token"]


def credentials_for(options_owner, settings) -> dict:
    """The service account key for a Google source or target."""
    path = options_owner.opt("credentials_file") or settings.google_credentials
    if not path:
        raise LookupError(f"{options_owner.key}: set CALMANAGE_GOOGLE_CREDENTIALS or the key file")
    return load_credentials(Path(path))


@register("google")
class GoogleWriter(TargetWriter):
    label = "Google calendar"
    description = ("A Google calendar you own. Share it with the service account email, "
                   "with \"Make changes to events\".")
    fields = [CALENDAR_ID_FIELD, CREDENTIALS_FIELD]
    render = staticmethod(render_google)

    def __init__(self, target, settings, client):
        super().__init__(target, settings, client)
        cal = target.resolved_calendar_id()
        if not cal:
            raise LookupError(f"target {target.key}: no calendar ID")
        self.info = credentials_for(target, settings)
        self.events_url = f"{API}/calendars/{quote(cal, safe='')}/events"
        self.calendar_url = f"{API}/calendars/{quote(cal, safe='')}"

    # ----- auth -----

    def _token(self) -> str:
        return access_token(self.info, self.client)

    def _req(self, method: str, url: str, **kw) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._token()}"}
        return self.client.request(method, url, headers=headers, **kw)

    # ----- writes -----

    def put(self, copy_uid: str, payload: str) -> None:
        body = json.loads(payload)
        url = f"{self.events_url}/{body['id']}"
        params = {"sendUpdates": "none"}
        r = self._req("PUT", url, json=body, params=params)
        if r.status_code == 404:
            r = self._req("POST", self.events_url, json=body, params=params)
            if r.status_code == 409:  # made meanwhile: replace it
                r = self._req("PUT", url, json=body, params=params)
        if r.status_code not in (200, 201):
            raise RuntimeError(f"Google HTTP {r.status_code}: {_reason(r)}")

    def delete(self, copy_uid: str) -> None:
        r = self._req("DELETE", f"{self.events_url}/{event_id(copy_uid)}", params={"sendUpdates": "none"})
        if r.status_code not in (200, 204, 404, 410):
            raise RuntimeError(f"Google HTTP {r.status_code}: {_reason(r)}")

    def check(self) -> str:
        r = self._req("GET", self.calendar_url)
        if r.status_code != 200:
            return (f"cannot read the calendar (HTTP {r.status_code}: {_reason(r)}). Share it with "
                    f"{self.info['client_email']} with \"Make changes to events\"")
        return (f"OK: can read \"{r.json().get('summary', '?')}\" as {self.info['client_email']}. "
                "Write access is tested on the first live write.")


def _reason(r: httpx.Response) -> str:
    try:
        return r.json()["error"]["message"][:200]
    except Exception:  # noqa: BLE001
        return r.text[:200]
