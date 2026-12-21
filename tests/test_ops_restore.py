"""ops/restore-test.sh with stub commands: every way out but the final success writes ok:false, only completed base
backups are restored, and the dump is compared with the PITR copy (audit chain head, row counts, replay position)."""
import json
import os

import pytest

from test_ops_stub import Install, Server

HASH = "c0ffee" * 10 + "abcd"
SEG = "000000010000000000000004"
BASE_DIR = "20261129-025000"
DUMP = "medialib-20261201-210500"
PITR_ROWS = '"audit.change": 5000, "catalog.item": 1000, "catalog.person": 400, "library.consumption": 300, ' \
            '"library.shelf": 0, "ingest.run": 90, "meta.schema_migration": 38'
DUMP_ROWS = '"audit.change": 4990, "catalog.item": 950, "catalog.person": 400, "library.consumption": 300, ' \
            '"library.shelf": 0, "ingest.run": 88, "meta.schema_migration": 38'


def rules(**over):
    """The answers of a good run; over = {name: rule} replaces one, and fail = a rule tried first."""
    r = {
        "lsn": {"prog": "psql", "match": "pg_current_wal_lsn", "out": "0/4000100\n"},
        "switch": {"prog": "psql", "match": "pg_switch_wal", "out": "0/4000118\n"},
        "walfile": {"prog": "psql", "match": "pg_walfile_name('0/4000100'::pg_lsn - 1)", "out": SEG + "\n"},
        "recovery": {"prog": "docker", "match": "pg_is_in_recovery", "out": "f\n"},
        "replayed": {"prog": "docker", "match": "pg_last_wal_replay_lsn", "out": "0/4000200\n"},
        "reached": {"prog": "docker", "match": "pg_wal_lsn_diff('0/4000200', '0/4000100') >= 0", "out": "t\n"},
        "pitr_chain": {"prog": "docker", "match": "-d medialib -c SELECT coalesce(first_bad", "out": "ok 5000\n"},
        "dump_chain": {"prog": "docker", "match": "-d dumpcheck -c SELECT coalesce(first_bad", "out": "ok 4990\n"},
        "pitr_rows": {"prog": "docker", "match": "-d medialib -c SELECT string_agg", "out": PITR_ROWS + "\n"},
        "dump_rows": {"prog": "docker", "match": "-d dumpcheck -c SELECT string_agg", "out": DUMP_ROWS + "\n"},
        "pitr_head": {"prog": "docker", "match": "-d medialib -c SELECT id = 4990 AND encode(hash, 'hex') = '%s' "
                      "AND row_count = 4990 FROM audit.head(4990)" % HASH, "out": "t\n"},
        "dump_head": {"prog": "docker", "match": "-d dumpcheck -c SELECT id = 4990 AND encode(hash, 'hex') = '%s' "
                      "AND row_count = 4990 FROM audit.head(4990)" % HASH, "out": "t\n"},
        "checksums": {"prog": "docker", "match": "SHOW data_checksums", "out": "on\n"},
        "gin": {"prog": "docker", "match": "-d medialib -c SELECT count(gin_index_check(c.oid))", "out": "4\n"},
    }
    fail = over.pop("fail", None)
    r.update(over)
    return ([fail] if fail else []) + list(r.values())


@pytest.fixture
def server():
    s = Server()
    yield s
    s.close()


@pytest.fixture
def inst(tmp_path, server):
    i = Install(tmp_path)
    i.healthchecks(server.url)
    i.rules(rules())
    b = i.dir / "backups"
    (b / "base" / BASE_DIR).mkdir()
    (b / "base" / BASE_DIR / "backup_manifest").write_text("{}")
    (b / "base" / "20261128-025000").mkdir()                        # older
    (b / "base" / "20261128-025000" / "backup_manifest").write_text("{}")
    (b / "base" / "20261201-025000.tmp").mkdir()                    # newer, but a failed run's leftover
    (b / "base" / "20261201-025000.tmp" / "backup_manifest").write_text("{}")
    (b / "base" / "20261202-025000").mkdir()                        # newer, no manifest: not completed
    (b / "dumps" / "medialib-20261130-210500.dump").write_text("x")
    (b / "dumps" / (DUMP + ".dump")).write_text("x")
    (b / "dumps" / (DUMP + ".audit-head.json")).write_text('{"id" : 4990, "hash" : "%s", "count" : 4990}\n' % HASH)
    (i.dir / "wal-archive" / (SEG + ".gz")).write_text("x")
    (b / "restore-test.json").write_text('{"ok": true, "started": "2026-11-22T04:00:00Z"}\n')
    return i


def run(inst, **env):
    e = {"MEDIALIB_WAL_WAIT_S": "0", "MEDIALIB_REPLAY_WAIT_S": "3"}
    e.update(env)
    return inst.run("restore-test.sh", env=e)


def result(inst):
    return json.loads((inst.dir / "backups" / "restore-test.json").read_text())


@pytest.mark.parametrize("good", [True, False])
def test_the_result_replaces_a_planted_link_instead_of_writing_through_it(inst, tmp_path, good):
    """backups/ is the database container's folder: a link it put at the result's name (or at the old fixed temp
    name) must not make the job, which runs as the install user, write into the file it points to."""
    victim = tmp_path / "victim"
    victim.write_text("untouched\n")
    out = inst.dir / "backups" / "restore-test.json"
    out.unlink(missing_ok=True)
    out.symlink_to(victim)
    (inst.dir / "backups" / "restore-test.json.tmp").symlink_to(victim)
    if not good:
        (inst.dir / "backups" / "base" / BASE_DIR / "backup_manifest").unlink()
        (inst.dir / "backups" / "base" / "20261128-025000" / "backup_manifest").unlink()
    r = run(inst)
    assert (r.returncode == 0) is good, r.stdout + r.stderr
    assert victim.read_text() == "untouched\n"
    assert not out.is_symlink() and result(inst)["ok"] is good
    assert not list((inst.dir / "backups").glob(".restore-test.*"))


@pytest.mark.parametrize("umask", [0o002, 0o077])
@pytest.mark.parametrize("good", [True, False])
def test_the_result_is_mode_644_whatever_the_umask(inst, good, umask):
    if not good:
        (inst.dir / "backups" / "base" / BASE_DIR / "backup_manifest").unlink()
        (inst.dir / "backups" / "base" / "20261128-025000" / "backup_manifest").unlink()
    old = os.umask(umask)
    try:
        r = run(inst)
    finally:
        os.umask(old)
    assert (r.returncode == 0) is good, r.stdout + r.stderr
    assert (inst.dir / "backups" / "restore-test.json").stat().st_mode & 0o777 == 0o644


def test_a_good_run_compares_everything_and_records_it(inst, server):
    r = run(inst)
    assert r.returncode == 0, r.stdout + r.stderr
    j = result(inst)
    assert j["ok"] is True and j["errors"] == []
    assert set(j) >= {"ok", "started", "finished", "pitr", "dump"}
    p, d = j["pitr"], j["dump"]
    assert p["base"] == "/backups/base/" + BASE_DIR                 # completed only: not the .tmp, not the unfinished
    assert {"seconds", "audit", "amcheck", "data_checksums", "rows"} <= set(p)
    assert p["audit"] == "ok 5000" and p["data_checksums"] == "on" and p["amcheck"] == "ok"
    assert p["gin_check"] == "ok 4"                                # every GIN index checked after pg_amcheck
    calls = [" ".join(c) for c in inst.calls()]
    amcheck = [i for i, c in enumerate(calls) if " pg_amcheck " in c]
    gin = [i for i, c in enumerate(calls) if "gin_index_check" in c]
    assert amcheck and gin and amcheck[0] < gin[0]                 # amcheck is installed by pg_amcheck first
    assert p["audit_head"] == "ok 4990" and d["audit_head"] == "ok 4990"
    assert p["required_lsn"] == "0/4000100" and p["replayed_to"] == "0/4000200" and p["wal_file"] == SEG
    assert p["rows"]["catalog.item"] == 1000 and d["rows"]["catalog.item"] == 950
    assert d["file"] == "/backups/dumps/%s.dump" % DUMP and d["audit"] == "ok 4990"
    assert server.hc("restore") == ["start", "success"]
    assert "docker rm -f -v medialib-restore-test" in calls        # removed with its anonymous volume
    assert not [c for c in calls if c.startswith("docker rm") and " -v " not in c]
    assert inst.alerts() == []
    calls = [" ".join(c) for c in inst.calls()]
    switch = [i for i, c in enumerate(calls) if c.startswith("docker exec -u postgres -e PGAPPNAME=medialib-restore-test medialib-db psql") and
              "pg_switch_wal()" in c]
    waited = [i for i, c in enumerate(calls) if c.startswith("docker exec medialib-db test -f /archive/" + SEG)]
    started = [i for i, c in enumerate(calls) if c.startswith("docker run -d --name medialib-restore-test")]
    assert switch and waited and started and switch[0] < waited[0] < started[0]
    assert "hot_standby = off" in [c for c in calls if "postgresql.auto.conf" in c][0]


STEPS = [
    ("sleep infinity", "could not start the throwaway container"),
    ("tar -xzf", "could not unpack /backups/base/" + BASE_DIR),
    ("pg_ctl", "PITR start failed"),
    ("-d medialib -c SELECT coalesce(first_bad", "PITR audit.verify failed"),
    ("-d medialib -c SELECT string_agg", "PITR counts failed"),
    ("pg_amcheck", "pg_amcheck found corruption"),
    ("gin_index_check", "GIN index check found corruption"),
    ("SHOW data_checksums", "PITR data_checksums unreadable"),
    ("CREATE DATABASE dumpcheck", "could not create the database for the dump"),
    ("pg_restore", "pg_restore of /backups/dumps/%s.dump failed" % DUMP),
    ("-d dumpcheck -c SELECT coalesce(first_bad", "dump audit.verify failed"),
    ("-d dumpcheck -c SELECT string_agg", "dump counts failed"),
    ("pg_last_wal_replay_lsn", "PITR replay position unreadable"),
]


@pytest.mark.parametrize("match,reason", STEPS)
def test_every_failing_step_writes_ok_false_with_the_reason(inst, server, match, reason):
    inst.rules(rules(fail={"prog": "docker", "match": match, "rc": 1, "err": "stub failed\n"}))
    r = run(inst)
    assert r.returncode == 1
    j = result(inst)                                                # the old ok:true is gone
    assert j["ok"] is False and j["error"] == reason and j["errors"] == [reason]
    assert j["started"] != "2026-11-22T04:00:00Z"
    assert [a[3] for a in inst.alerts()] == ["media-library: the restore test failed"]
    assert inst.alerts()[0][4].startswith(reason)
    assert server.hc("restore") == ["start", "fail"]
    assert "docker rm -f -v medialib-restore-test" in [" ".join(c) for c in inst.calls()]


def test_an_unexpected_stop_still_writes_ok_false(inst):
    fake = inst.bin / "mktemp"
    fake.write_text("#!/bin/sh\nexit 1\n")
    fake.chmod(0o755)
    r = run(inst)
    assert r.returncode == 1
    j = result(inst)
    assert j["ok"] is False and j["error"].startswith("stopped at line ")


def test_no_completed_base_backup(inst, server):
    base = inst.dir / "backups" / "base"
    for d in (BASE_DIR, "20261128-025000"):          # left: a .tmp with a manifest, a folder without one
        (base / d / "backup_manifest").unlink()
    assert run(inst).returncode == 1
    assert result(inst)["error"] == "no base backup yet"
    assert inst.alerts()[0][3:] == ["media-library: the restore test failed",
                                    "no base backup yet; details in logs/restore-test.log"]
    assert server.hc("restore") == ["start", "fail"]


def test_no_dump(inst):
    for f in (inst.dir / "backups" / "dumps").iterdir():
        f.unlink()
    assert run(inst).returncode == 1
    assert result(inst)["error"] == "no dump yet"


def test_a_dump_without_its_audit_head_fails(inst):
    (inst.dir / "backups" / "dumps" / (DUMP + ".audit-head.json")).unlink()
    assert run(inst).returncode == 1
    assert result(inst)["error"] == "no audit head for /backups/dumps/%s.dump" % DUMP


@pytest.mark.parametrize("text", ['{"id": 1, "hash": "nothex", "count": 1}', "garbage",
                                  '{"id": "1; DROP", "hash": "%s", "count": 1}' % HASH])
def test_an_unreadable_audit_head_fails(inst, text):
    (inst.dir / "backups" / "dumps" / (DUMP + ".audit-head.json")).write_text(text)
    assert run(inst).returncode == 1
    assert result(inst)["error"] == "unreadable audit head for /backups/dumps/%s.dump" % DUMP


def test_an_empty_chain_head_passes(inst):
    (inst.dir / "backups" / "dumps" / (DUMP + ".audit-head.json")).write_text('{"id": null, "hash": null, "count": 0}')
    assert run(inst).returncode == 0
    assert result(inst)["pitr"]["audit_head"] == "ok empty"


def test_a_head_missing_in_the_pitr_copy_fails_with_the_full_record(inst, server):
    over = rules()
    for r in over:
        if r["match"].startswith("-d medialib -c SELECT id = 4990"):
            r["out"] = "f\n"
    inst.rules(over)
    r = run(inst)
    assert r.returncode == 1
    j = result(inst)
    assert j["ok"] is False
    assert j["pitr"]["audit_head"] == "mismatch: f" and j["dump"]["audit_head"] == "ok 4990"
    assert j["errors"] == ["PITR audit head: mismatch: f"]
    assert j["pitr"]["rows"] and j["dump"]["rows"]
    assert inst.alerts()[0][4].startswith("PITR audit head: mismatch: f")
    assert server.hc("restore") == ["start", "fail"]


def test_a_head_query_that_fails_is_a_mismatch(inst):
    inst.rules(rules(fail={"prog": "docker", "match": "-d dumpcheck -c SELECT id = 4990", "rc": 1,
                           "err": "ERROR:  function audit.head(integer) does not exist\n"}))
    assert run(inst).returncode == 1
    j = result(inst)
    assert j["dump"]["audit_head"].startswith("mismatch: ERROR:  function audit.head")


@pytest.mark.parametrize("dump_rows,error", [
    ('"audit.change": 5001, "catalog.item": 1000', "audit.change: the dump has 5001 rows, more than PITR (5000)"),
    ('"audit.change": 5000, "catalog.item": 0, "catalog.person": 400, "library.consumption": 300',
     "catalog.item: empty in the dump, 1000 rows in PITR"),
    ('"audit.change": 5000, "catalog.item": 1000, "catalog.person": 400', "library.consumption: empty in the dump, "
     "300 rows in PITR"),
    ('"audit.change": 5000, "catalog.item": 780, "catalog.person": 400, "library.consumption": 300',
     "catalog.item: dump 780 rows, PITR 1000"),
    ('"audit.change": 5000, "catalog.item": 1000, "catalog.person": 299, "library.consumption": 300',
     "catalog.person: dump 299 rows, PITR 400"),
])
def test_row_counts_out_of_line_fail(inst, dump_rows, error):
    inst.rules(rules(dump_rows={"prog": "docker", "match": "-d dumpcheck -c SELECT string_agg", "out": dump_rows}))
    assert run(inst).returncode == 1
    j = result(inst)
    assert j["ok"] is False and error in j["errors"]


def test_counts_within_the_margin_pass(inst):
    # 900 of 1000 (diff 100), 330 of 400 (diff 70 < 100): deletions after the dump are fine
    rows = '"audit.change": 4000, "catalog.item": 900, "catalog.person": 330, "library.consumption": 300'
    inst.rules(rules(dump_rows={"prog": "docker", "match": "-d dumpcheck -c SELECT string_agg", "out": rows}))
    r = run(inst)
    assert r.returncode == 0, result(inst)


def test_the_live_wal_file_not_archived_fails(inst):
    (inst.dir / "wal-archive" / (SEG + ".gz")).unlink()
    r = run(inst)
    assert r.returncode == 1
    j = result(inst)
    assert j["errors"] == ["WAL file %s (live position 0/4000100) not archived after 0s" % SEG]
    assert j["pitr"]["wal_file"] == SEG and j["pitr"]["audit_head"] == "ok 4990"


def test_the_live_wal_file_is_waited_for(inst):
    seg = inst.dir / "wal-archive" / (SEG + ".gz")
    seg.unlink()
    fake = inst.bin / "sleep"                                       # the archiver catches up during the wait
    fake.write_text('#!/bin/sh\n: > "%s"\n' % seg)
    fake.chmod(0o755)
    assert run(inst, MEDIALIB_WAL_WAIT_S="60").returncode == 0


def test_an_idle_database_on_a_wal_file_boundary_waits_for_the_file_before_it(inst):
    """An idle database's position sits on a file boundary (0/5000000 with 1 MB files): the switch is a no-op and the
    file named by the position itself (...05) stays empty and unarchived. Everything before the position is in the
    file of position - 1 (...04), already archived; PostgreSQL 18 names it only when asked for position - 1."""
    nxt = "000000010000000000000005"
    inst.rules(rules(lsn={"prog": "psql", "match": "pg_current_wal_lsn", "out": "0/5000000\n"},
                     switch={"prog": "psql", "match": "pg_switch_wal", "out": "0/5000000\n"},
                     walfile={"prog": "psql", "match": "pg_walfile_name('0/5000000'::pg_lsn - 1)", "out": SEG + "\n"},
                     fail={"prog": "psql", "match": "pg_walfile_name('0/5000000')", "out": nxt + "\n"},
                     replayed={"prog": "docker", "match": "pg_last_wal_replay_lsn", "out": "0/5000000\n"},
                     reached={"prog": "docker", "match": "pg_wal_lsn_diff('0/5000000', '0/5000000') >= 0",
                              "out": "t\n"}))
    r = run(inst)
    assert r.returncode == 0, r.stdout + r.stderr
    p = result(inst)["pitr"]
    assert p["wal_file"] == SEG and p["required_lsn"] == "0/5000000" and p["replayed_to"] == "0/5000000"
    assert not [c for c in inst.calls() if " ".join(c).startswith("docker exec medialib-db test -f /archive/" + nxt)]


def test_a_replay_short_of_the_live_position_fails(inst):
    inst.rules(rules(reached={"prog": "docker", "match": "pg_wal_lsn_diff", "out": "f\n"}))
    assert run(inst).returncode == 1
    assert result(inst)["errors"] == ["PITR replayed to 0/4000200, short of the live position 0/4000100"]


def test_an_unreadable_live_position_fails(inst):
    inst.rules(rules(lsn={"prog": "psql", "match": "pg_current_wal_lsn", "rc": 2, "err": "no server\n"}))
    assert run(inst).returncode == 1
    j = result(inst)
    assert j["errors"] == ["could not read the live WAL position: no server"] and j["pitr"]["required_lsn"] is None
    assert not [c for c in inst.calls() if "pg_switch_wal()" in " ".join(c)]


def test_a_broken_chain_or_checksums_off_fail(inst):
    inst.rules(rules(dump_chain={"prog": "docker", "match": "-d dumpcheck -c SELECT coalesce(first_bad",
                                 "out": "17 4990\n"},
                     checksums={"prog": "docker", "match": "SHOW data_checksums", "out": "off\n"}))
    assert run(inst).returncode == 1
    assert result(inst)["errors"] == ["dump audit chain broken: 17 4990", "PITR data_checksums is off"]


def test_a_recovered_test_sends_a_note(inst):
    inst.rules(rules(fail={"prog": "docker", "match": "pg_restore", "rc": 1}))
    run(inst)
    inst.rules(rules())
    assert run(inst).returncode == 0
    assert [a[3] for a in inst.alerts()] == ["media-library: the restore test failed",
                                             "media-library: the restore test works again"]
