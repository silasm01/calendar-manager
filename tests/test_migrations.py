from alembic import command
from sqlalchemy import text

from calmanage.db import _alembic_config, init_db, make_engine


def test_upgrade_keeps_data_and_foreign_keys(tmp_path):
    """Migrations that rebuild a SQLite table must not fail on linked rows."""
    eng = make_engine(f"sqlite:///{tmp_path / 'm.db'}")
    cfg = _alembic_config(eng)
    with eng.begin() as c:
        cfg.attributes["connection"] = c
        command.upgrade(cfg, "0003")
    with eng.begin() as c:
        c.execute(text("insert into source(key,name,kind,color,enabled,legacy_name,protect) "
                       "values('family','F','ics','#000',1,'family',0)"))
        c.execute(text("insert into target(key,name,kind,allow_writes) values('t','T','caldav',0)"))
        c.execute(text("insert into route(source_key,target_key,enabled,default_privacy,buffer_before,buffer_after) "
                       "values('family','t',1,'busy',0,0)"))
        c.execute(text("insert into event(key,source_key,uid,recurrence_id,is_recurring,start,\"end\",all_day,title,"
                       "description,location,busy,content_hash,first_seen,last_seen) values('family|u|','family','u',"
                       "'',0,'2026-12-01 10:00:00','2026-12-01 11:00:00',0,'x','','',1,'h','2026-11-30','2026-11-30')"))
    init_db(eng)
    with eng.connect() as c:
        assert "legacy_name" not in [r[1] for r in c.execute(text("pragma table_info(source)"))]
        assert c.execute(text("select count(*) from event")).scalar() == 1
        assert c.execute(text("pragma foreign_keys")).scalar() == 1
