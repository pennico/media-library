"""The app role's rights (D94): each migration is applied to a scratch database that already holds rows from
before it (migtest), so what it does to existing data is tested too."""
import pytest
from psycopg import errors

import migtest
from conftest import new_book, tx
from medialib import audit_head, db


def _priv(conn, sql):
    return conn.execute("SELECT " + sql + " AS ok").fetchone()["ok"]


def test_audit_head_and_no_backdated_history(cfg):
    with migtest.scratch(cfg, upto=32) as s:
        with db.connect(s.cfg) as app:
            with tx(app, source="yamtrack", client="test"):
                item, _ = new_book(app, "Made-up history book")
                app.execute("SELECT audit.record_external('library.entry', jsonb_build_object('item_id', %s::bigint),"
                            " '{\"rating\": 4}', '{\"rating\": 6}', '2020-02-02 10:00:00+00')", (item,))
            assert _priv(app, "has_function_privilege('audit.record_external(text, jsonb, jsonb, jsonb, timestamptz)',"
                              " 'EXECUTE')"), "before 0033 the app could back-date history"
            rows = app.execute("SELECT count(*) AS n, max(id) AS m FROM audit.change").fetchone()
        assert s.migrate(33) == [33]
        with db.connect(s.cfg) as app:
            with pytest.raises(errors.InsufficientPrivilege):
                with tx(app, source="yamtrack", client="test"):
                    app.execute("SELECT audit.record_external('library.entry', jsonb_build_object('item_id', %s::bigint),"
                                " '{}', '{\"rating\": 9}', '2020-01-01 00:00:00+00')", (item,))
            # the head of the chain as the earlier migrations and writes left it
            head = audit_head.read(app)
            last = app.execute("SELECT encode(hash, 'hex') AS h FROM audit.change WHERE id = %s", (rows["m"],)).fetchone()
            assert head == {"id": rows["m"], "hash": last["h"], "count": rows["n"]}
            assert audit_head.valid(head)
            assert audit_head.read(app, rows["m"] - 1)["id"] == rows["m"] - 1
            assert audit_head.read(app, rows["m"] - 1)["count"] == rows["n"] - 1
            assert audit_head.read(app, 0) == {"id": None, "hash": None, "count": 0}
            assert not _priv(app, "has_function_privilege('ml_readonly', 'audit.head(bigint)', 'EXECUTE')")
