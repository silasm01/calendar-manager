"""Home Assistant module."""

from datetime import datetime, timedelta, timezone

import yaml

from calmanage.db import session_scope
from calmanage.models import Event, Source

from .test_api import H, client_for


def test_setup_state_and_buttons(settings, cfg, server):
    c, app = client_for(settings, cfg, server)
    with c:
        assert c.get("/api/m/hass/setup").status_code == 404                # off
        c.put("/api/modules/hass", json={"enabled": True}, headers=H)
        c.put("/api/modules/hours", json={"enabled": True}, headers=H)
        c.post("/api/sync")
        now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
        with session_scope(app.state.engine) as s:
            s.add(Source(key="work", name="Work", kind="ics", color="#000", protect=True,
                         settings='{"url": "https://x.test/w.ics"}'))
            s.flush()
            s.add(Event(key="work|a|", source_key="work", uid="a", content_hash="h", title="Arbejde",
                        start=now + timedelta(hours=20), end=now + timedelta(hours=26)))
        st = c.get("/api/m/hass/setup").json()
        tok = st["token"]
        assert st["secret_line"] == f'calmanage_token: "Bearer {tok}"'
        conf = yaml.safe_load(st["yaml"].replace("!secret calmanage_token", "x"))
        names = [x["name"] for x in conf["rest"][0]["sensor"]]
        assert "CalManage pay" in names and "CalManage next shift" in names
        assert conf["rest"][0]["resource"].endswith("/api/m/hass/state")
        assert "calmanage_scrape" not in conf["rest_command"]                 # SameSystem module off

        assert c.get("/api/m/hass/state").status_code == 401                 # a login cookie is not enough
        assert c.get("/api/m/hass/state", headers={"Authorization": "Bearer nope"}).status_code == 401
        got = c.get("/api/m/hass/state", headers={"Authorization": f"Bearer {tok}"}).json()
        assert got["waiting"] >= 1 and got["problems"] == 0
        assert got["next_shift"]["title"] == "Arbejde" and got["hours"]["shifts"] >= 0
        assert c.post("/api/m/hass/sync", headers={"Authorization": f"Bearer {tok}"}).json()["ok"]
        assert c.post("/api/m/hass/scrape", headers={"Authorization": f"Bearer {tok}"}).status_code == 404
        # a new token stops the old one
        new = c.post("/api/m/hass/token", headers=H).json()["token"]
        assert c.get("/api/m/hass/state", headers={"Authorization": f"Bearer {tok}"}).status_code == 401
        assert c.get("/api/m/hass/state", headers={"Authorization": f"Bearer {new}"}).status_code == 200
