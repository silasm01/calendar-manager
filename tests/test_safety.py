import httpx
import pytest
from sqlmodel import Session, select

from calmanage import decisions
from calmanage.config import Settings, TargetConfig, WriteMode
from calmanage.http import WriteRefused, read_only_client
from calmanage.models import PlannedWrite
from calmanage.sync import sync_all
from calmanage.targets import execute_pending, is_live

from .conftest import NOW, RONJA_BLOCKED_URL

DENTIST = "family|dentist@test|"


@pytest.mark.parametrize("method", ["PUT", "DELETE", "POST", "PATCH", "MKCALENDAR", "MOVE", "COPY"])
def test_read_client_refuses_writing_methods(method):
    hits = []
    transport = httpx.MockTransport(lambda r: hits.append(r) or httpx.Response(201))
    with read_only_client(transport=transport) as client:
        with pytest.raises(WriteRefused):
            client.request(method, "https://radicale.test/u/ronja-blocked/x.ics", content=b"x")
    assert hits == []  # the request never left the client


def test_default_write_mode_is_dry_run():
    assert Settings().write_mode == WriteMode.DRY_RUN


def test_live_needs_both_locks():
    locked = TargetConfig(key="t", name="T", allow_writes=False)
    opened = TargetConfig(key="t", name="T", allow_writes=True)
    dry, live = Settings(write_mode=WriteMode.DRY_RUN), Settings(write_mode=WriteMode.LIVE)
    assert not is_live(locked, dry)
    assert not is_live(opened, dry)
    assert not is_live(locked, live)
    assert is_live(opened, live)


class Recorder:
    def __init__(self):
        self.requests = []

    def factory(self, target):
        return httpx.Client(transport=httpx.MockTransport(self.handle))

    def handle(self, request):
        self.requests.append(request)
        return httpx.Response(201)


def test_dry_run_share_sends_nothing(engine, settings, cfg, server):
    rec = Recorder()
    sync_all(engine, settings, cfg, client_factory=server.client, now=NOW, write_client_factory=rec.factory)
    with Session(engine) as s:
        decisions.share(s, settings, cfg, DENTIST, by="test", buffer_before=15, buffer_after=30)
        decisions.skip(s, settings, cfg, DENTIST, by="test")
        s.commit()
        execute_pending(s, settings, cfg, client_factory=rec.factory)
        s.commit()
        planned = s.exec(select(PlannedWrite)).all()
    # The delete replaces the put that was not sent.
    assert [(p.op, p.mode, p.status) for p in planned] == [("put", "dry-run", "superseded"),
                                                            ("delete", "dry-run", "planned")]
    assert "BEGIN:VCALENDAR" in planned[0].payload and "buffers 15/30" in planned[0].summary
    assert rec.requests == []
    assert {r.method for r in server.requests} == {"GET"}


def test_dry_run_writes_are_never_sent_after_switching_to_live(engine, settings, cfg, server):
    rec = Recorder()
    sync_all(engine, settings, cfg, client_factory=server.client, now=NOW)
    with Session(engine) as s:
        decisions.share(s, settings, cfg, DENTIST, by="test")
        s.commit()
    cfg.target("ronja-blocked").allow_writes = True
    live = settings.model_copy(update={"write_mode": WriteMode.LIVE})
    with Session(engine) as s:
        assert execute_pending(s, live, cfg, client_factory=rec.factory) == {"sent": 0, "failed": 0}
    assert rec.requests == []


def test_live_mode_with_both_locks_sends(engine, settings, cfg, server):
    """Only with a fake server: proves the live path works when you choose it."""
    rec = Recorder()
    cfg.target("ronja-blocked").allow_writes = True
    live = settings.model_copy(update={"write_mode": WriteMode.LIVE})
    sync_all(engine, live, cfg, client_factory=server.client, now=NOW, write_client_factory=rec.factory)
    with Session(engine) as s:
        decisions.share(s, live, cfg, DENTIST, by="test")
        s.commit()
        assert execute_pending(s, live, cfg, client_factory=rec.factory) == {"sent": 1, "failed": 0}
        s.commit()
    (req,) = rec.requests
    assert req.method == "PUT"
    assert str(req.url).startswith(RONJA_BLOCKED_URL + "calmanage-")
    assert b"SUMMARY:Busy" in req.content and b"dentist@test" not in req.content
