"""ops/backup-dump.sh and ops/backup-base.sh with stub commands: the audit chain head beside each dump, pre-update
dumps outside the prune, failed runs' leftovers, retention over completed base backups only, alerts and
healthchecks pings."""
import fcntl
import json
import os
import re
import time

import pytest

from test_ops_stub import Install, Server

HEAD = '{"id" : 4711, "hash" : "' + "ab" * 32 + '", "count" : 4711}\n'
HEAD_RULE = {"prog": "psql", "match": "FROM audit.head()", "out": HEAD}


@pytest.fixture
def server():
    s = Server()
    yield s
    s.close()


@pytest.fixture
def inst(tmp_path, server):
    i = Install(tmp_path)
    i.healthchecks(server.url)
    i.rules([HEAD_RULE])
    return i


def old(path, days):
    t = time.time() - days * 86400
    os.utime(path, (t, t))


def names(d):
    return sorted(os.listdir(d))


# ------------------------------------------------------------------------------------------------ backup-dump.sh

def test_dump_writes_the_audit_head_before_pg_dump_and_pings(inst, server):
    r = inst.run("backup-dump.sh")
    assert r.returncode == 0, r.stdout + r.stderr
    files = names(inst.dir / "backups" / "dumps")
    ts = re.match(r"medialib-(\d{8}-\d{6})\.dump$", [f for f in files if f.endswith(".dump")][0]).group(1)
    assert files == ["globals-%s.sql" % ts, "medialib-%s.audit-head.json" % ts, "medialib-%s.dump" % ts]
    head = json.loads((inst.dir / "backups" / "dumps" / ("medialib-%s.audit-head.json" % ts)).read_text())
    assert head == {"id": 4711, "hash": "ab" * 32, "count": 4711}
    progs = [c[0] for c in inst.calls() if c[0] != "docker"]
    assert progs.index("psql") < progs.index("pg_dump")
    assert ["docker", "exec", "-u", "postgres", "-e", "PGAPPNAME=medialib-dump", "medialib-db"] in \
        [c[:7] for c in inst.calls()]                                       # the database log names the job (D103)
    assert server.hc("dump") == ["start", "success"]
    assert inst.alerts() == []


def test_dump_prune_covers_audit_heads_but_not_pre_update(inst):
    d = inst.dir / "backups" / "dumps"
    for n in ("medialib-20261101-030500.dump", "medialib-20261101-030500.audit-head.json",
              "globals-20261101-030500.sql", "medialib-20261101-030500.dump.tmp"):
        (d / n).write_text("x")
        old(d / n, 20)
    (d / "medialib-20261125-030500.dump").write_text("x")          # 7 days: kept
    old(d / "medialib-20261125-030500.dump", 7)
    pre = inst.dir / "backups" / "pre-update"
    pre.mkdir()
    (pre / "medialib-20261001-120000.dump").write_text("x")
    old(pre / "medialib-20261001-120000.dump", 60)
    assert inst.run("backup-dump.sh").returncode == 0
    left = names(d)
    assert not [n for n in left if "20261101" in n]
    assert "medialib-20261125-030500.dump" in left
    assert names(pre) == ["medialib-20261001-120000.dump"]


@pytest.mark.parametrize("step", ["psql", "pg_dump", "pg_dumpall"])
def test_dump_failure_alerts_once_a_day_and_pings_fail(inst, server, step):
    inst.rules([{"prog": step, "rc": 1, "err": "stub: %s failed\n" % step}, HEAD_RULE])
    r = inst.run("backup-dump.sh")
    assert r.returncode != 0
    assert [a[3] for a in inst.alerts()] == ["media-library: the database dump failed"]
    assert "backup-dump.sh stopped with exit" in inst.alerts()[0][4]
    assert server.hc("dump") == ["start", "fail"]
    assert not [n for n in names(inst.dir / "backups" / "dumps") if n.endswith(".dump")] or step == "pg_dumpall"
    inst.run("backup-dump.sh")
    assert len(inst.alerts()) == 1                                  # not again the same day
    inst.rules([HEAD_RULE])
    assert inst.run("backup-dump.sh").returncode == 0
    assert inst.alerts()[-1][3] == "media-library: the database dump works again"
    assert server.hc("dump") == ["start", "fail", "start", "fail", "start", "success"]


def test_dump_without_an_audit_head_fails(inst):
    inst.rules([{"prog": "psql", "match": "FROM audit.head()", "out": ""}])
    assert inst.run("backup-dump.sh").returncode != 0
    assert names(inst.dir / "backups" / "dumps") == []
    assert inst.alerts()[0][3] == "media-library: the database dump failed"


def test_pre_update_dump_goes_to_its_own_folder_unpruned_without_pings(inst, server):
    os.chmod(inst.dir / "backups", 0o2770)               # as INSTALL makes it: setgid, so new folders keep its group
    r = inst.run("backup-dump.sh", "--pre-update", "v1.1.0 before/the update")
    assert r.returncode == 0, r.stdout + r.stderr
    pre = inst.dir / "backups" / "pre-update"
    assert os.stat(pre).st_mode & 0o7777 == 0o2770     # inherited setgid kept (no chmod that would drop it)
    files = names(pre)
    assert len(files) == 3
    dump = [f for f in files if f.endswith(".dump")][0]
    assert re.fullmatch(r"medialib-\d{8}-\d{6}-v1\.1\.0-before-the-update\.dump", dump)
    assert dump.replace(".dump", ".audit-head.json") in files
    assert "globals-" + dump[len("medialib-"):-len(".dump")] + ".sql" in files
    assert r.stdout.strip().splitlines()[-1] == str(pre / dump)
    assert names(inst.dir / "backups" / "dumps") == []
    assert server.hc("dump") == []
    # without a label
    r = inst.run("backup-dump.sh", "--pre-update")
    assert re.search(r"/pre-update/medialib-\d{8}-\d{6}\.dump$", r.stdout.strip().splitlines()[-1])


def test_pre_update_failure_exits_non_zero_and_alerts(inst, server):
    inst.rules([HEAD_RULE, {"prog": "pg_dump", "rc": 1}])
    r = inst.run("backup-dump.sh", "--pre-update", "x")
    assert r.returncode != 0
    assert inst.alerts()[0][3] == "media-library: the database dump failed"
    assert "--pre-update" in inst.alerts()[0][4]
    assert server.hc("dump") == []


# ------------------------------------------------------------------------------------------------ backup-base.sh

def make_base(inst, name, lsn="0/1000028", manifest=True):
    d = inst.dir / "backups" / "base" / name
    d.mkdir()
    if manifest:
        (d / "backup_manifest").write_text('{"WAL-Ranges": [{ "Timeline": 1, "Start-LSN": "%s" }]}\n' % lsn)
    return d


BASE_RULES = [{"prog": "psql", "match": "pg_walfile_name", "out": "000000010000000000000007\n"}]


def test_base_removes_leftovers_and_keeps_seven_completed(inst, server):
    inst.rules(BASE_RULES)
    for day in range(1, 9):                                         # 8 completed, oldest first
        make_base(inst, "202611%02d-025000" % day, lsn="0/%d000028" % day)
    make_base(inst, "20261109-025000.tmp", manifest=False)          # a failed run's leftover, new
    make_base(inst, "20261030-025000.tmp", lsn="0/9000028")         # an old leftover with a manifest
    r = inst.run("backup-base.sh")
    assert r.returncode == 0, r.stdout + r.stderr
    left = names(inst.dir / "backups" / "base")
    assert not [n for n in left if n.endswith(".tmp")]
    assert len(left) == 7 and "20261101-025000" not in left and "20261102-025000" not in left
    assert "20261103-025000" in left
    assert ["docker", "exec", "-u", "postgres", "-e", "PGAPPNAME=medialib-base", "medialib-db"] in \
        [c[:7] for c in inst.calls()]
    sql = [c for c in inst.calls() if c[0] == "psql"][0][-1]
    assert "pg_walfile_name('0/3000028')" in sql                    # the oldest completed one, not a .tmp
    clean = [c for c in inst.calls() if c[0] == "pg_archivecleanup"][0]
    assert clean[-2:] == [str(inst.dir / "wal-archive"), "000000010000000000000007"]
    assert server.hc("base") == ["start", "success"]
    assert inst.alerts() == []


def test_base_failure_alerts_pings_fail_and_the_tmp_does_not_count(inst, server):
    inst.rules(BASE_RULES + [{"prog": "pg_verifybackup", "rc": 1}])
    make_base(inst, "20261101-025000")
    r = inst.run("backup-base.sh")
    assert r.returncode != 0
    assert inst.alerts()[0][3] == "media-library: the base backup failed"
    assert server.hc("base") == ["start", "fail"]
    left = names(inst.dir / "backups" / "base")
    assert len(left) == 2 and [n for n in left if n.endswith(".tmp")]
    inst.rules(BASE_RULES)
    assert inst.run("backup-base.sh").returncode == 0
    left = names(inst.dir / "backups" / "base")
    assert len(left) == 2 and not [n for n in left if n.endswith(".tmp")]
    assert inst.alerts()[-1][3] == "media-library: the base backup works again"


def test_base_does_not_run_twice_at_once(inst, server):
    inst.rules(BASE_RULES)
    (inst.dir / "logs").mkdir(exist_ok=True)
    with open(inst.dir / "logs" / "base.lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        r = inst.run("backup-base.sh")
    assert r.returncode == 0 and "another base backup is running" in r.stdout
    assert not [c for c in inst.calls() if c[0] == "pg_basebackup"]
    assert server.hc("base") == []


def test_base_never_opens_a_file_in_the_database_containers_folder(inst, server, tmp_path):
    """C576: backups/ is medialib-db's folder; a link it plants at the old lock name must not be opened by this host job."""
    inst.rules(BASE_RULES)
    victim = tmp_path / "victim"
    victim.write_text("keep\n")
    (inst.dir / "backups" / ".base.lock").symlink_to(victim)
    assert inst.run("backup-base.sh").returncode == 0
    assert victim.read_text() == "keep\n"
    assert (inst.dir / "logs" / "base.lock").is_file()
