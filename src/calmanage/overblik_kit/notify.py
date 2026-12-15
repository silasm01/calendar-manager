"""Send a notification through Overblik (Web Push, quiet hours, Home Assistant).

    notifier = Notifier("https://overblik.silasm01.com", token=settings.overblik_notify_token)
    notifier.send(Notification(title="Lav overnight oats", body="3 glas til tor–lør", path="/plan"))

The token is made in Overblik (Indstillinger -> app -> Token til notifikationer).
A notification that cannot be sent is logged and dropped: it never stops the app.
"""

from __future__ import annotations

import logging

import httpx

from .contract import Notification

log = logging.getLogger(__name__)


class Notifier:
    def __init__(self, overblik_url: str | None, token: str | None, client: httpx.Client | None = None):
        self.url = (overblik_url or "").rstrip("/")
        self.token = token or ""
        self.client = client

    @property
    def enabled(self) -> bool:
        return bool(self.url and self.token)

    def send(self, n: Notification) -> bool:
        if not self.enabled:
            return False
        own = self.client is None
        client = self.client or httpx.Client(timeout=5)
        try:
            r = client.post(f"{self.url}/api/notify", json=n.model_dump(mode="json"),
                            headers={"Authorization": f"Bearer {self.token}"})
            if r.status_code >= 300:
                log.warning("Overblik refused the notification: HTTP %s %s", r.status_code, r.text[:200])
                return False
            return True
        except httpx.HTTPError as exc:
            log.warning("cannot reach Overblik: %s", exc)
            return False
        finally:
            if own:
                client.close()
