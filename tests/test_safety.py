import httpx
import pytest
from sqlmodel import Session, select

from calmanage.config import Settings, TargetConfig, WriteMode
from calmanage.http import WriteRefused, read_only_client
from calmanage.models import Event, PlannedWrite
from calmanage.sync import sync_all
from calmanage.targets import DryRunWriter, LiveWritesNotAvailable, writer_for

from .conftest import NOW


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


def test_dry_run_is_used_unless_both_locks_are_open(tmp_path):
    t_locked = TargetConfig(key="t", name="T", allow_writes=False)
    t_open = TargetConfig(key="t", name="T", allow_writes=True)
    dry = Settings(write_mode=WriteMode.DRY_RUN)
    live = Settings(write_mode=WriteMode.LIVE)
    assert isinstance(writer_for(t_locked, dry), DryRunWriter)
    assert isinstance(writer_for(t_open, dry), DryRunWriter)
    assert isinstance(writer_for(t_locked, live), DryRunWriter)
    with pytest.raises(LiveWritesNotAvailable):
        writer_for(t_open, live)


def test_dry_run_writer_only_records(engine, settings, cfg, server):
    sync_all(engine, settings, cfg, client_factory=server.client, now=NOW)
    n_requests = len(server.requests)
    writer = writer_for(cfg.target("ronja-blocked"), settings)
    with Session(engine) as s:
        ev = s.get(Event, "family|dentist@test|")
        writer.put(s, ev, title="Busy", description="", buffer_before=15, buffer_after=30)
        writer.delete(s, ev)
        s.commit()
        planned = s.exec(select(PlannedWrite)).all()
    assert [(p.op, p.mode, p.status) for p in planned] == [("put", "dry-run", "planned"),
                                                            ("delete", "dry-run", "planned")]
    assert "buffers 15/30" in planned[0].summary
    assert len(server.requests) == n_requests  # no network at all
