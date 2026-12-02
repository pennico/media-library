"""The health check (DESIGN.md §5.8): WAL archiving that is off or stalled fails it, /api/health and /healthz say the
revision, and the Sync page is told when an hourly feed counts as late."""
import datetime

import pytest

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
