"""ops/backup-alert.sh: one alert a day per problem, a note when it works again, and the hourly reader of
/api/health. The health answers are the staged cases of the backup checks (restore test failed, dump older than 7 h,
no base backup, all fine) plus a failing WAL archiver, served from a local HTTP server."""
import datetime
import subprocess
import time

import pytest

from test_ops_stub import Install, Server

TITLE = "media-library: the database dump failed"


def checks(**bad):
    """The checks /api/health lists, all passing; bad = {check name: detail} fail."""
    names = [("schema version", "38 (code expects 38)"), ("page checksums on", "data_checksums"),
             ("no checksum failures", "0 failures"), ("WAL archiving", "120 archived, last 2026-11-25; 0 failures"),
             ("audit chain intact", "1 new rows checked"), ("audit chain head kept", "ok"),
             ("logical dump < 7 h", "0.5 h ago"), ("base backup < 26 h", "3.0 h ago"),
             ("restore test ok and < 8 days", "ok 20 h ago")]
    out = [{"name": n, "ok": n not in bad, "detail": bad.get(n, d)} for n, d in names]
    ok = all(c["ok"] for c in out)
    return (200 if ok else 503), {"ok": ok, "checks": out, "at": "2026-11-25T11:00:00Z", "revision": "v1.1.0"}


STAGES = {
    "a": ("restore test ok and < 8 days", "restore-test-ok-and-8-days", "FAILED 0 h ago"),
    "b": ("logical dump < 7 h", "logical-dump-7-h", "8.0 h ago"),
    "c": ("base backup < 26 h", "base-backup-26-h", "none yet"),
    "wal": ("WAL archiving", "wal-archiving", "120 archived, last 2026-11-25; 3 failures; the last attempt failed"),
}


@pytest.fixture
def server():
    s = Server()
    yield s
    s.close()


@pytest.fixture
def inst(tmp_path, server):
    i = Install(tmp_path)
    i.add_env("HEALTH_URL={}/api/health".format(server.url))
    i.healthchecks(server.url)
    return i


def health(inst, server, answer):
    server.answers["/api/health"] = answer
    return inst.run("backup-alert.sh", "health")


def yesterday():
    return (datetime.date.today() - datetime.timedelta(days=1)).isoformat()


def test_all_fine_sends_nothing_and_pings_success(inst, server):
    r = health(inst, server, checks())
    assert r.returncode == 0, r.stdout + r.stderr
    assert inst.alerts() == []
    assert server.hc("health") == ["start", "success"]


@pytest.mark.parametrize("stage", sorted(STAGES))
def test_a_failing_check_is_one_alert_with_its_name_and_detail(inst, server, stage):
    name, slug, detail = STAGES[stage]
    r = health(inst, server, checks(**{name: detail}))
    assert r.returncode == 1
    assert inst.alerts() == [["--prio", "high", "--", "media-library: {} failing".format(name), detail]]
    assert inst.memo("health-" + slug) == datetime.date.today().isoformat() + " fail"
    assert server.hc("health") == ["start", "fail"]


@pytest.mark.parametrize("tz", ["Etc/GMT-14", "Etc/GMT+12"])
def test_the_scripts_day_is_the_tests_day_in_every_time_zone(inst, monkeypatch, tz):
    """26 hours apart: at any moment at least one of the two is on another day than UTC."""
    monkeypatch.setenv("TZ", tz)
    time.tzset()
    try:
        inst.run("backup-alert.sh", "fail", "dump", "t", "b")
        assert inst.memo("dump") == datetime.date.today().isoformat() + " fail"
    finally:
        monkeypatch.undo()
        time.tzset()


def test_at_most_one_alert_per_check_and_day_then_again_the_next_day(inst, server):
    name, slug, detail = STAGES["b"]
    for _ in range(3):
        assert health(inst, server, checks(**{name: detail})).returncode == 1
    assert len(inst.alerts()) == 1
    # another check failing the same day is its own alert
    health(inst, server, checks(**{name: detail, "WAL archiving": "x; the last attempt failed"}))
    assert [a[3] for a in inst.alerts()] == ["media-library: logical dump < 7 h failing",
                                            "media-library: WAL archiving failing"]
    (inst.dir / "logs" / "alert-memos" / ("health-" + slug)).write_text(yesterday() + "\n")
    health(inst, server, checks(**{name: detail}))
    assert [a[3] for a in inst.alerts()].count("media-library: logical dump < 7 h failing") == 2


def test_a_note_when_the_check_passes_again_and_only_once(inst, server):
    name, slug, detail = STAGES["a"]
    health(inst, server, checks(**{name: detail}))
    r = health(inst, server, checks())
    assert r.returncode == 0
    assert inst.alerts()[-1][3] == "media-library: restore test ok and < 8 days passes again"
    assert inst.memo("health-" + slug) == datetime.date.today().isoformat() + " ok"
    health(inst, server, checks())
    assert len(inst.alerts()) == 2
    assert server.hc("health") == ["start", "fail", "start", "success", "start", "success"]


def test_a_flapping_check_is_told_once_a_day(inst, server):
    name, slug, detail = STAGES["a"]
    for _ in range(3):                      # fail, ok, fail, ok, ... within one day
        health(inst, server, checks(**{name: detail}))
        health(inst, server, checks())
    assert [a[3] for a in inst.alerts()] == ["media-library: restore test ok and < 8 days failing",
                                            "media-library: restore test ok and < 8 days passes again"]
    # the next day it is told again, and an ok of an earlier day is forgotten
    (inst.dir / "logs" / "alert-memos" / ("health-" + slug)).write_text(yesterday() + " ok\n")
    health(inst, server, checks())
    assert inst.memo("health-" + slug) is None
    health(inst, server, checks(**{name: detail}))
    assert len(inst.alerts()) == 3


def test_fail_ok_fail_of_a_job_on_one_day_is_one_alert(inst):
    for what in ("fail", "ok", "fail", "ok"):
        inst.run("backup-alert.sh", what, "dump", "media-library: the database dump " + what, "x")
    assert [a[3] for a in inst.alerts()] == ["media-library: the database dump fail",
                                            "media-library: the database dump ok"]


def test_a_check_no_longer_listed_is_told_fixed_once_all_pass(inst, server):
    down = {"ok": False, "checks": [{"name": "database reachable", "ok": False, "detail": "OperationalError"}]}
    assert health(inst, server, (503, down)).returncode == 1
    assert inst.alerts()[-1][3:] == ["media-library: database reachable failing", "OperationalError"]
    assert health(inst, server, checks()).returncode == 0
    assert inst.alerts()[-1][3] == "media-library: database-reachable passes again"
    assert inst.memo("health-database-reachable") == datetime.date.today().isoformat() + " ok"


def test_console_down_or_unreadable_is_an_alert(inst, server, tmp_path):
    inst.add_env("HEALTH_URL=http://127.0.0.1:9/api/health")      # nothing listens there
    r = inst.run("backup-alert.sh", "health")
    assert r.returncode == 1
    assert inst.alerts()[0][3] == "media-library: the console does not answer"
    assert server.hc("health") == ["start", "fail"]
    # the console answers, but not with the health JSON: still one alert that day
    inst.add_env("HEALTH_URL={}/api/health".format(server.url))
    assert health(inst, server, (502, "<html>Bad gateway</html>")).returncode == 1
    assert len(inst.alerts()) == 1
    assert inst.memo("health-console") == datetime.date.today().isoformat() + " fail"
    assert health(inst, server, checks()).returncode == 0
    assert inst.alerts()[-1][3] == "media-library: the console answers again"


def test_unreadable_answer_on_the_first_run_alerts(inst, server):
    assert health(inst, server, (200, '{"ok": true}')).returncode == 1
    assert inst.alerts()[0][3] == "media-library: the console does not answer"


def test_fail_and_ok_modes_never_fail_the_caller(inst):
    r = inst.run("backup-alert.sh", "fail", "dump", TITLE, "why")
    assert r.returncode == 0 and inst.alerts() == [["--prio", "high", "--", TITLE, "why"]]
    assert inst.run("backup-alert.sh", "fail", "dump", TITLE, "why").returncode == 0
    assert len(inst.alerts()) == 1                                  # once a day
    assert inst.run("backup-alert.sh", "ok", "base", "t", "b").returncode == 0
    assert len(inst.alerts()) == 1                                  # base had not failed: no note
    assert inst.run("backup-alert.sh", "ok", "dump", "works again", "b").returncode == 0
    assert inst.alerts()[-1][3] == "works again" and inst.memo("dump") == datetime.date.today().isoformat() + " ok"
    assert inst.run("backup-alert.sh", "fail", "Bad Kind!", "t").returncode == 0
    assert inst.run("backup-alert.sh", "nonsense").returncode == 0


def test_a_failed_alert_command_is_tried_again_next_time(inst):
    r = inst.run("backup-alert.sh", "fail", "base", "t", "b", env={"ALERT_RC": "1"})
    assert r.returncode == 0
    assert inst.memo("base") is None                                # not sent: not remembered
    inst.run("backup-alert.sh", "fail", "base", "t", "b")
    assert len(inst.alerts()) == 2 and inst.memo("base")


def test_the_first_run_of_a_kind_writes_no_error_noise(inst, server):
    """No memo yet (a new kind or check): nothing about the missing memo file reaches the job's log."""
    for r in (inst.run("backup-alert.sh", "ok", "dump", "media-library: the database dump works again"),
              inst.run("backup-alert.sh", "fail", "base", TITLE, "why"),
              health(inst, server, checks())):
        assert r.returncode == 0
        assert "No such file" not in r.stdout + r.stderr, r.stdout + r.stderr


def test_without_alert_command_the_alert_is_only_printed(tmp_path):
    inst = Install(tmp_path, alert_command=False)
    r = inst.run("backup-alert.sh", "fail", "dump", TITLE, "why")
    assert r.returncode == 0
    assert TITLE in r.stdout and "no ALERT_COMMAND" in r.stdout
    assert inst.alerts() == []


def test_no_healthchecks_file_means_no_ping(tmp_path, server):
    inst = Install(tmp_path)
    inst.add_env("HEALTH_URL={}/api/health".format(server.url))
    assert health(inst, server, checks()).returncode == 0
    assert server.paths == ["/api/health"]


def test_the_health_log_is_appended_and_rotated_above_1_mb(inst, server):
    server.answers["/api/health"] = checks()
    log = inst.dir / "logs" / "health.log"
    log.write_text("old line\n" * 120000)                          # > 1 MB
    cmd = 'bash "{}" health >> "{}" 2>&1'.format(inst.ops / "backup-alert.sh", log)
    for _ in range(2):
        subprocess.run(["bash", "-c", cmd], env={
            "PATH": "{}:/usr/bin:/bin".format(inst.bin), "STUB_DIR": str(inst.stub), "STUB_INST": str(inst.dir),
            "ALERTS_FILE": str(inst.alerts_file)}, check=False, timeout=60)
    old = (inst.dir / "logs" / "health.log.1").read_text()
    assert old.startswith("old line") and "every check passes" not in old
    new = log.read_text()
    assert new.count("every check passes") == 2 and "old line" not in new
