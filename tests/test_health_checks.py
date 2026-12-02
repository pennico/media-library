"""The health check (DESIGN.md §5.8): WAL archiving that is off or stalled fails it, the audit chain's head is kept
outside the database and a chain cut or rewritten at its end fails it (D94), /api/health and /healthz say the
revision, and the Sync page is told when an hourly feed counts as late."""
import datetime
import json
import os

import pytest

import migtest
from conftest import add_entry, new_book, tx
from medialib import __main__ as cli
from medialib import db
from medialib.web import auth as auth_mod
from medialib.web import queries, server
from test_web import Client, site  # noqa: F401 - the running console

NOW = datetime.datetime(2026, 11, 30, 12, 0, tzinfo=datetime.timezone.utc)


def archiver(last=None, failed=None, since=NOW - datetime.timedelta(days=3), archived=40, fails=0):
    return {"archived_count": archived, "last_archived_time": last, "failed_count": fails, "last_failed_time": failed,
            "now": NOW, "counting_since": since}


def ago(**kw):
    return NOW - datetime.timedelta(**kw)


@pytest.mark.parametrize("mode,a,ok,says", [
    ("on", archiver(last=ago(minutes=40)), True, "40 archived"),
    ("always", archiver(last=ago(minutes=40)), True, "40 archived"),
    ("off", archiver(last=ago(minutes=40)), False, "archive_mode is off"),
    ("on", archiver(last=ago(hours=2, minutes=5)), False, "nothing archived for over 2 h"),           # a stalled archiver
    ("on", archiver(last=ago(minutes=50), failed=ago(minutes=10), fails=3), False, "the last attempt failed"),
    ("on", archiver(last=ago(minutes=10), failed=ago(minutes=50), fails=3), True, "3 failures"),     # failed, then worked
    ("on", archiver(failed=ago(minutes=5), fails=1, archived=0), False, "the last attempt failed"),
    ("on", archiver(archived=0, since=ago(minutes=20)), True, "0 archived"),       # just started: nothing to archive yet
    ("on", archiver(archived=0, since=ago(hours=5)), False, "nothing archived for over 2 h"),
])
def test_wal_archiving_rule(mode, a, ok, says):
    got, detail = server.wal_archiving(mode, a)
    assert got is ok and says in detail, detail


def _wal(h):
    wal = [x for x in h["checks"] if x["name"] == "WAL archiving"]
    assert len(wal) == 1, h["checks"]
    return wal[0]


def test_health_is_open_and_fails_with_archiving_off(site, su, monkeypatch):  # noqa: F811
    mode = su.execute("SHOW archive_mode").fetchone()["archive_mode"]
    for c in (Client(site), Client(site, login=None)):           # no unlock, and not even the owner's login
        s, h = c.call("GET", "api/health")
        assert set(h) >= {"ok", "checks", "at", "revision"} and isinstance(h["revision"], str) and h["revision"]
        assert s == (200 if h["ok"] else 503), "a failing check: 503 with the same body"
        if mode not in ("on", "always"):        # a test cluster that does not archive: the check says so
            assert not _wal(h)["ok"] and "archive_mode is off" in _wal(h)["detail"] and s == 503
    # whatever the test cluster does: the check reads the server's archive_mode, and off fails it
    real = server.wal_archiving
    monkeypatch.setattr(server, "wal_archiving", lambda m, a: real("off", a) if m == mode else (True, "?"))
    s, h = Client(site, login=None).call("GET", "api/health")
    assert s == 503 and h["ok"] is False and not _wal(h)["ok"] and _wal(h)["detail"].startswith("archive_mode is off")
    assert isinstance(h["revision"], str) and any(c["ok"] for c in h["checks"]), "the same body, every check in it"
    s, z = Client(site, login=None).call("GET", "healthz")
    assert s == 200 and z["ok"] is True and z["revision"] == h["revision"]


def test_revision_from_env_or_file(tmp_path):
    f = tmp_path / "REVISION"
    assert server.read_revision({}, str(f)) == "unknown"
    f.write_text("v1.1.0-3-gabc1234\nsecond line\n")
    assert server.read_revision({}, str(f)) == "v1.1.0-3-gabc1234"
    assert server.read_revision({"MEDIALIB_REVISION": " abc1234 "}, str(f)) == "abc1234", "the environment wins"
    f.write_text("\x1b[31mred\x07" + "x" * 300)
    got = server.read_revision({}, str(f))
    assert "\x1b" not in got and "\x07" not in got and len(got) == 100
    f.write_text("\n")
    assert server.read_revision({"MEDIALIB_REVISION": ""}, str(f)) == "unknown"


def test_sync_is_told_when_a_feed_is_late(app):
    r = queries.reading_apps(app)
    assert r["lists"]["lateAfterHours"] == r["joplin"]["lateAfterHours"] == queries.FEED_LATE_H == 3


# ----------------------------------------------------------------- the audit chain's head (D94)

def _app(c, state):
    pw = os.path.join(state, "password")
    os.makedirs(state, exist_ok=True)
    with open(pw, "w") as fh:
        fh.write(auth_mod.hash_password("made-up password") + "\n")
    return server.App(c, owner_login="owner@example.test", origin="http://127.0.0.1:1", password_file=pw,
                      passkeys_file=os.path.join(state, "passkeys.json"), state_dir=state, cookie_secure=False)


def _check(app, name):
    res = server.health(app)
    got = [c for c in res["checks"] if c["name"] == name]
    assert len(got) == 1, res["checks"]
    return got[0]


def _write(c, title):
    with db.connect(c) as conn:
        with tx(conn, source="owner", client="test"):
            item, _ = new_book(conn, title)
            add_entry(conn, item)


def _as_owner_of_audit(su, *stmts):
    """What the table's owner (or a superuser) can do: switch the append-only rule off for a moment."""
    su.execute("ALTER TABLE audit.change DISABLE TRIGGER append_only")
    su.execute("ALTER TABLE audit.change DISABLE TRIGGER append_only_truncate")
    try:
        for s in stmts:
            su.execute(s)
    finally:
        su.execute("ALTER TABLE audit.change ENABLE TRIGGER append_only")
        su.execute("ALTER TABLE audit.change ENABLE TRIGGER append_only_truncate")


RECHAIN_FROM = """DO $$
DECLARE c audit.change; prev bytea; start bigint := {start};
BEGIN
  SELECT hash INTO prev FROM audit.change WHERE id < start ORDER BY id DESC LIMIT 1;
  FOR c IN SELECT * FROM audit.change WHERE id >= start ORDER BY id LOOP
    c.prev_hash := prev;
    c.hash := sha256(coalesce(prev, '\\x'::bytea) || audit.canonical(c));
    UPDATE audit.change SET prev_hash = c.prev_hash, hash = c.hash WHERE id = c.id;
    prev := c.hash;
  END LOOP;
END $$"""


def test_health_keeps_the_audit_head(cfg, tmp_path, capsys):
    from medialib import audit_head
    with migtest.scratch(cfg) as s:
        c = s.cfg
        su = db.connect(c, db.ROLE_SUPERUSER, autocommit=True)
        state = str(tmp_path / "state")
        app = _app(c, state)
        try:
            _write(c, "Made-up head book one")
            first = _check(app, "audit chain head kept")
            assert first["ok"], first
            kept = audit_head.load(os.path.join(state, audit_head.FILE))
            with db.connect(c) as conn:
                assert kept == audit_head.read(conn) and kept["count"] > 1
            _write(c, "Made-up head book two")
            assert _check(app, "audit chain head kept")["ok"]
            kept = audit_head.load(os.path.join(state, audit_head.FILE))
            assert app.audit_head == kept

            # the CLI prints the same head, and checks a head printed earlier
            assert cli.main(["--db", c.db_name, "audit-head"]) == 0
            printed = json.loads(capsys.readouterr().out)
            assert printed == kept
            (tmp_path / "head.json").write_text(json.dumps(printed))
            assert cli.main(["--db", c.db_name, "audit-head", "--check", str(tmp_path / "head.json")]) == 0
            assert capsys.readouterr().out.startswith("ok: ")

            # 1. the newest rows taken off the end: audit.verify() still says intact, the kept head says no
            _as_owner_of_audit(su, "DELETE FROM audit.change WHERE id = (SELECT max(id) FROM audit.change)")
            assert _check(app, "audit chain intact")["ok"], "what verify() alone cannot see"
            bad = _check(app, "audit chain head kept")
            assert not bad["ok"] and "row {} is gone".format(kept["id"]) in bad["detail"], bad
            assert server.health(app)["ok"] is False
            assert cli.main(["--db", c.db_name, "audit-head", "--check", str(tmp_path / "head.json")]) == 1
            assert capsys.readouterr().out.startswith("FAIL: ")
            _write(c, "Made-up head book three")         # a new row on the cut chain does not heal it
            assert not _check(app, "audit chain head kept")["ok"]
            assert audit_head.load(os.path.join(state, audit_head.FILE)) == kept, "a failure keeps the head it had"
            # a restart reads the kept head from the state folder
            app.close()
            app = _app(c, state)
            assert app.audit_head == kept and not _check(app, "audit chain head kept")["ok"]

            # 2. the last row rewritten and its hash computed again
            os.remove(os.path.join(state, audit_head.FILE))   # after a look: forget the old head, start again
            app.close()
            app = _app(c, state)
            assert app.audit_head is None and _check(app, "audit chain head kept")["ok"]
            head = app.audit_head
            _as_owner_of_audit(su, "UPDATE audit.change SET reason = 'rewritten' WHERE id = {}".format(head["id"]),
                               RECHAIN_FROM.format(start=head["id"]))
            assert _check(app, "audit chain intact")["ok"]
            bad = _check(app, "audit chain head kept")
            assert not bad["ok"] and "rewritten" in bad["detail"], bad

            # 3. emptied
            os.remove(os.path.join(state, audit_head.FILE))
            app.close()
            app = _app(c, state)
            assert _check(app, "audit chain head kept")["ok"]
            _as_owner_of_audit(su, "TRUNCATE audit.change")
            assert _check(app, "audit chain intact")["ok"]
            bad = _check(app, "audit chain head kept")
            assert not bad["ok"] and "the chain ends at no row" in bad["detail"], bad
        finally:
            app.close()
            su.close()


def test_audit_head_compare_and_file(tmp_path):
    from medialib import audit_head
    h = {"id": 10, "hash": "ab" * 32, "count": 9}
    assert audit_head.compare(None, None)[0]
    assert audit_head.compare(h, dict(h)) == (True, "row 10 as kept (9 rows up to it)")
    assert not audit_head.compare(h, dict(h, id=8))[0]
    assert not audit_head.compare(h, dict(h, hash="cd" * 32))[0]
    ok, detail = audit_head.compare(h, dict(h, count=8))         # a row in the middle gone, the rest chained again
    assert not ok and "8 rows up to row 10, 9 when it was kept" == detail
    p = str(tmp_path / "x" / audit_head.FILE)
    assert audit_head.load(p) is None
    audit_head.save(p, h)
    assert audit_head.load(p) == h and os.listdir(os.path.dirname(p)) == [audit_head.FILE]
    for junk in ("{", '{"id": "10", "hash": "ab", "count": 9}', '{"id": true, "hash": "%s", "count": 1}' % ("ab" * 32)):
        with open(p, "w") as fh:
            fh.write(junk)
        assert audit_head.load(p) is None


def test_revision_file_sits_at_the_app_root():
    # the deploy writes REVISION at the root of the archive it builds, beside medialib/ and web/
    root = os.path.dirname(os.path.dirname(os.path.abspath(server.__file__)))
    assert os.path.dirname(server.REVISION_FILE) == os.path.dirname(root)
    assert os.path.isdir(os.path.join(os.path.dirname(server.REVISION_FILE), "medialib"))


def test_only_finished_base_backups_count(cfg, tmp_path):
    # a failed base backup leaves <ts>.tmp behind, maybe with a manifest: it must not count as a fresh one
    app = _app(cfg, str(tmp_path / "state"))
    try:
        app.backup_dir = str(tmp_path / "backups")
        tmp = tmp_path / "backups" / "base" / "20261125-105650.tmp"
        tmp.mkdir(parents=True)
        (tmp / "backup_manifest").write_text("{}")
        other = tmp_path / "backups" / "base" / "latest"
        other.mkdir()
        (other / "backup_manifest").write_text("{}")
        c = _check(app, "base backup < 26 h")
        assert not c["ok"] and c["detail"] == "none yet"
        done = tmp_path / "backups" / "base" / "20261125-105650"
        done.mkdir()
        c = _check(app, "base backup < 26 h")
        assert not c["ok"], "a folder without its manifest is not finished"
        (done / "backup_manifest").write_text("{}")
        c = _check(app, "base backup < 26 h")
        assert c["ok"] and c["detail"].endswith("h ago")
    finally:
        app.close()
