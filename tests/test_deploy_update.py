"""deploy/update.sh: deploy only revisions on origin/main, a pre-update dump first, REVISION written, app.prev
kept, /healthz checked, and --rollback. Git runs on throwaway repositories in tmp_path; docker and curl are
stubs first on PATH that write down what they were asked."""
import os
import pathlib
import subprocess

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "deploy" / "update.sh"

DUMPER = """#!/usr/bin/env bash
# a made-up backup-dump.sh: notes how it was called and what the install looked like then
set -eu
{ echo "dump $*"; [ -e app.new ] && echo "app.new existed"; echo "app was $(head -1 app/REVISION 2>/dev/null)"; } >> "$CALLS"
[ "${FAIL_DUMP:-}" = 1 ] && { echo "pg_dump: error"; exit 1; }
mkdir -p backups/pre-update
touch backups/pre-update/medialib-20261201-000000-x.dump
echo backups/pre-update/medialib-20261201-000000-x.dump
"""
OLD_DUMPER = """#!/usr/bin/env bash
# a backup-dump.sh from before pre-update dumps
echo "plain dump $*" >> "$CALLS"
"""
DOCKER = """#!/usr/bin/env bash
echo "docker $*" >> "$CALLS"
case "$*" in *"${FAIL_DOCKER:-no such step}"*) echo "docker: $* failed" >&2; exit 1 ;; esac
"""
CURL = """#!/usr/bin/env bash
echo "curl $*" >> "$CALLS"
rev=${FAKE_REV:-$(head -1 app/REVISION 2>/dev/null)}
printf '{"ok": true, "schema": 32, "revision": "%s"}' "$rev"
"""


def _git(cwd, *args, env):
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()


def _exe(path, text):
    path.write_text(text)
    path.chmod(0o755)


@pytest.fixture
def site(tmp_path):
    """origin (bare) with v1.0.0 and v1.1.0 on main, a source clone, and an install running v1.0.0."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CEILING_DIRECTORIES=str(tmp_path), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null",
               GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.test", GIT_COMMITTER_NAME="Test",
               GIT_COMMITTER_EMAIL="test@example.test", CALLS=str(tmp_path / "calls.log"), HEALTHZ_WAIT="0")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    _exe(bin_ / "docker", DOCKER)
    _exe(bin_ / "curl", CURL)
    env["PATH"] = "{}:{}".format(bin_, env["PATH"])

    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin), env=env)
    src = tmp_path / "src"
    _git(tmp_path, "clone", "-q", str(origin), str(src), env=env)
    _git(src, "checkout", "-q", "-b", "main", env=env)
    for d in ("ops", "deploy", "migrations"):
        (src / d).mkdir()
    _exe(src / "ops" / "backup-dump.sh", DUMPER.replace("set -eu", "set -eu  # --pre-update"))
    (src / "deploy" / "docker-compose.yml").write_text("services: {}  # 1.0\n")
    (src / "migrations" / "0001_init.sql").write_text("SELECT 1;\n")
    (src / "README.md").write_text("one\n")
    _git(src, "add", "-A", env=env)
    _git(src, "commit", "-q", "-m", "one", env=env)
    _git(src, "tag", "v1.0.0", env=env)
    (src / "deploy" / "docker-compose.yml").write_text("services: {}  # 1.1\n")
    (src / "migrations" / "0002_more.sql").write_text("SELECT 2;\n")
    (src / "README.md").write_text("two\n")
    _git(src, "commit", "-q", "-am", "two", env=env)
    _git(src, "add", "-A", env=env)
    _git(src, "commit", "-q", "--allow-empty", "-m", "two b", env=env)
    _git(src, "tag", "v1.1.0", env=env)
    _git(src, "push", "-q", "origin", "main", "--tags", env=env)

    base = tmp_path / "install"
    (base / "app").mkdir(parents=True)
    subprocess.run("git -C {} archive v1.0.0 | tar -x -C {}".format(src, base / "app"), shell=True, check=True, env=env)
    (base / "app" / "REVISION").write_text("v1.0.0\n")
    (base / "docker-compose.yml").write_text((base / "app" / "deploy" / "docker-compose.yml").read_text())
    (base / ".env").write_text("ML_UID=1000\nMEDIALIB_SRC={}   # the clone\n".format(src))
    env["MEDIALIB_DIR"] = str(base)
    return {"env": env, "src": src, "base": base, "calls": tmp_path / "calls.log", "tmp": tmp_path}


def run(site, *args, **env):
    e = dict(site["env"], **env)
    return subprocess.run(["bash", str(SCRIPT), *args], cwd=site["tmp"], env=e, capture_output=True, text=True,
                          timeout=60)


def calls(site):
    return site["calls"].read_text().splitlines() if site["calls"].exists() else []


def rev(site, folder="app"):
    """REVISION's first line (git describe); the second is the full commit id"""
    return (site["base"] / folder / "REVISION").read_text().splitlines()[0]


def test_update_to_a_tag(site):
    r = run(site, "v1.1.0")
    assert r.returncode == 0, r.stdout + r.stderr
    c = calls(site)
    # the dump came first, with the old code, before app.new existed
    assert c[0] == "dump --pre-update to-v1.1.0" and "app.new existed" not in c and c[1] == "app was v1.0.0"
    docker = [x for x in c if x.startswith("docker ")]
    assert docker == ["docker compose up -d --wait db", "docker compose build --pull app",
                      "docker compose run --rm tools migrate", "docker compose up -d app"]
    assert c.index("docker compose build --pull app") > 0 and c[-1].startswith("curl ")
    assert rev(site) == "v1.1.0" and rev(site, "app.prev") == "v1.0.0"
    full = _git(site["src"], "rev-parse", "v1.1.0^{commit}", env=site["env"])
    assert (site["base"] / "app" / "REVISION").read_text().splitlines()[1] == full   # what is installed, by its id
    assert (site["base"] / "app" / "README.md").read_text() == "two\n"
    assert not (site["base"] / "app.new").exists()
    assert "# 1.1" in (site["base"] / "docker-compose.yml").read_text()
    assert "# 1.0" in (site["base"] / "docker-compose.yml.prev").read_text()
    assert "pre-update dump: backups/pre-update/medialib-20261201-000000-x.dump" in r.stdout
    assert "warning" not in r.stdout


def test_one_run_at_a_time(site):
    """a second update or rollback while one holds logs/deploy.lock stops at once and changes nothing"""
    import fcntl
    (site["base"] / "logs").mkdir()
    with open(site["base"] / "logs" / "deploy.lock", "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        r = run(site, "v1.1.0")
        rb = run(site, "--rollback")
    assert r.returncode == 1 and "another deploy or rollback runs" in r.stderr
    assert rb.returncode == 1 and "another deploy or rollback runs" in rb.stderr
    assert calls(site) == [] and rev(site) == "v1.0.0" and not (site["base"] / "app.prev").exists()


def test_dirty_source_is_refused(site):
    (site["src"] / "README.md").write_text("changed\n")
    r = run(site, "v1.1.0")
    assert r.returncode == 1 and "changes to tracked files" in r.stderr
    assert calls(site) == [] and rev(site) == "v1.0.0" and not (site["base"] / "app.prev").exists()


def test_untracked_files_are_fine(site):
    (site["src"] / "private").mkdir()
    (site["src"] / "private" / "notes.txt").write_text("site notes\n")
    r = run(site, "v1.1.0")
    assert r.returncode == 0, r.stdout + r.stderr
    assert not (site["base"] / "app" / "private").exists(), "only what git tracks is deployed"


def test_a_commit_not_on_origin_main_is_refused(site):
    env = site["env"]
    _git(site["src"], "checkout", "-q", "-b", "side", env=env)
    (site["src"] / "README.md").write_text("side\n")
    _git(site["src"], "commit", "-q", "-am", "side", env=env)
    _git(site["src"], "tag", "v9.9.9", env=env)
    side = _git(site["src"], "rev-parse", "HEAD", env=env)
    for target in (side, "v9.9.9", "side"):
        r = run(site, target)
        assert r.returncode == 1 and "is not on origin/main" in r.stderr, target
    assert calls(site) == [] and rev(site) == "v1.0.0"
    r = run(site, "no-such-thing")
    assert r.returncode == 1 and "no such revision" in r.stderr


def test_a_commit_on_main_only_warns(site):
    sha = _git(site["src"], "rev-parse", "v1.1.0~1", env=site["env"])
    r = run(site, sha)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "warning: {} is not a release tag".format(sha) in r.stdout
    assert rev(site) == "v1.0.0-1-g" + sha[:7] and calls(site)[0].startswith("dump --pre-update to-v1.0.0-1-g")


def test_src_on_the_command_line_wins(site):
    (site["base"] / ".env").write_text("MEDIALIB_SRC=/nonexistent\n")
    assert run(site, "v1.1.0").returncode == 1
    r = run(site, "--src", str(site["src"]), "v1.1.0")
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_failed_dump_stops_the_update(site):
    r = run(site, "v1.1.0", FAIL_DUMP="1")
    assert r.returncode == 1 and "pre-update dump failed" in r.stderr
    assert rev(site) == "v1.0.0" and not (site["base"] / "app.new").exists()
    assert not [x for x in calls(site) if x.startswith("docker ")]


def test_an_older_dump_script_makes_a_normal_dump(site):
    _exe(site["base"] / "app" / "ops" / "backup-dump.sh", OLD_DUMPER)
    r = run(site, "v1.1.0")
    assert r.returncode == 0, r.stdout + r.stderr
    assert calls(site)[0] == "plain dump " and "backups/dumps/" in r.stdout


def test_wrong_revision_on_healthz_fails_with_the_rollback_hint(site):
    r = run(site, "v1.1.0", FAKE_REV="v1.0.0")
    assert r.returncode == 1
    assert "--rollback" in r.stdout and "medialib-20261201-000000-x.dump" in r.stdout
    assert "last seen: v1.0.0" in r.stdout


def test_an_unchanged_compose_file_leaves_the_database_alone(site):
    (site["base"] / "docker-compose.yml").write_text("services: {}  # 1.1\n")       # already the release's
    r = run(site, "v1.1.0")
    assert r.returncode == 0, r.stdout + r.stderr
    assert [x for x in calls(site) if x.startswith("docker ")] == [
        "docker compose build --pull app", "docker compose run --rm tools migrate", "docker compose up -d app"]
    assert not (site["base"] / "docker-compose.yml.prev").exists()


@pytest.mark.parametrize("step", ["compose build --pull app", "tools migrate", "up -d app", "--wait db"])
def test_a_failed_build_migrate_or_start_gives_the_way_back(site, step):
    r = run(site, "v1.1.0", FAIL_DOCKER=step)
    assert r.returncode == 1
    assert "--rollback" in r.stdout and "medialib-20261201-000000-x.dump" in r.stdout
    assert rev(site) == "v1.1.0" and rev(site, "app.prev") == "v1.0.0"   # the new code stays in app/, the old in app.prev/


def test_rollback_swaps_back(site):
    assert run(site, "v1.1.0").returncode == 0
    site["calls"].unlink()
    r = run(site, "--rollback")
    assert r.returncode == 0, r.stdout + r.stderr
    assert rev(site) == "v1.0.0" and rev(site, "app.prev") == "v1.1.0"
    assert "# 1.0" in (site["base"] / "docker-compose.yml").read_text()
    assert "# 1.1" in (site["base"] / "docker-compose.yml.prev").read_text()
    # a rollback builds from the cached base image (no --pull): it must work without the registry
    assert [x for x in calls(site) if x.startswith("docker ")] == ["docker compose up -d --wait db",
                                                                   "docker compose build app",
                                                                   "docker compose up -d app"]
    assert "migrations ran since: 0002_more.sql" in r.stdout
    assert "backups/pre-update/medialib-20261201-000000-x.dump" in r.stdout
    assert not list(site["base"].glob("*.swap"))


def test_rollback_needs_app_prev(site):
    r = run(site, "--rollback")
    assert r.returncode == 1 and "no app.prev" in r.stderr and rev(site) == "v1.0.0"


def test_dry_run_changes_nothing(site):
    before = sorted(str(p.relative_to(site["base"])) for p in site["base"].rglob("*"))
    r = run(site, "--dry-run", "v1.1.0")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "would run: bash app/ops/backup-dump.sh --pre-update to-v1.1.0" in r.stdout
    assert "would run: docker compose build --pull app" in r.stdout and "would run: mv app app.prev" in r.stdout
    assert sorted(str(p.relative_to(site["base"])) for p in site["base"].rglob("*")) == before
    assert calls(site) == []
    # a dry run still refuses what a real one would
    (site["src"] / "README.md").write_text("changed\n")
    assert run(site, "--dry-run", "v1.1.0").returncode == 1


def test_usage_and_install_folder(site):
    assert run(site).returncode == 2
    assert run(site, "v1", "v2").returncode == 2
    r = run(site, "v1.1.0", MEDIALIB_DIR=str(site["tmp"]))
    assert r.returncode == 1 and "install folder" in r.stderr


# --- the change record (CHANGE_RECORD): one call when a run that took the lock ends -------------------------------

RECORDER = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$RECORDS"
case ${REC_MODE:-ok} in hang) sleep 60 ;; stubborn) trap '' TERM; sleep 60 ;; fail) echo "recorder: no folder" >&2; exit 1 ;; esac
echo 20270101-120000-0123abcd
"""


@pytest.fixture
def recorded(site):
    """CHANGE_RECORD in .env names a fake recorder that writes down its arguments; returns a reader of them."""
    rec = site["tmp"] / "bin" / "change-record"
    _exe(rec, RECORDER)
    with open(site["base"] / ".env", "a") as f:
        f.write("CHANGE_RECORD={}\n".format(rec))
    site["env"].update(RECORDS=str(site["tmp"] / "records.log"), CHANGE_RECORD_WAIT="2")
    site["env"].pop("DEPLOY_TASK", None)
    log = site["tmp"] / "records.log"
    return lambda: log.read_text().splitlines() if log.exists() else []


def _rec(line):
    """'--source deploy ... -- items' -> (options, items)"""
    words = line.split()
    i = words.index("--")
    return dict(zip(words[:i:2], words[1:i:2], strict=True)), words[i + 1:]


def test_an_update_records_ok_and_the_changed_compose_file(site, recorded):
    r = run(site, "v1.1.0")
    assert r.returncode == 0, r.stdout + r.stderr
    [line] = recorded()
    opts, items = _rec(line)
    assert opts.pop("--started").isdigit()
    assert opts == {"--source": "deploy", "--action": "deploy", "--name": "install", "--result": "OK"}
    assert items == ["compose:install"]                  # v1.1.0 brings another compose file
    assert "change record 20270101-120000-0123abcd (OK, compose:install)" in r.stdout


def test_an_unchanged_compose_file_gives_no_item(site, recorded):
    (site["base"] / "docker-compose.yml").write_text("services: {}  # 1.1\n")
    r = run(site, "v1.1.0")
    assert r.returncode == 0, r.stdout + r.stderr
    opts, items = _rec(recorded()[0])
    assert opts["--result"] == "OK" and items == []


@pytest.mark.parametrize("step", ["compose build --pull app", "tools migrate"])
def test_a_failed_update_records_fail(site, recorded, step):
    r = run(site, "v1.1.0", FAIL_DOCKER=step)
    assert r.returncode == 1
    opts, items = _rec(recorded()[0])
    assert opts["--result"] == "FAIL" and items == ["compose:install"]   # it had installed the new compose file


def test_a_stop_before_any_change_records_fail_without_items(site, recorded):
    r = run(site, "v1.1.0", FAIL_DUMP="1")
    assert r.returncode == 1 and "nothing changed" in r.stderr
    opts, items = _rec(recorded()[0])
    assert opts["--result"] == "FAIL" and items == []


def test_a_rollback_records_rolled_back(site, recorded):
    assert run(site, "v1.1.0").returncode == 0
    r = run(site, "--rollback", "--task", "T42")
    assert r.returncode == 0, r.stdout + r.stderr
    opts, items = _rec(recorded()[1])
    assert opts["--result"] == "ROLLED-BACK" and opts["--task"] == "T42" and items == ["compose:install"]


def test_a_failed_rollback_records_rollback_failed(site, recorded):
    assert run(site, "v1.1.0").returncode == 0
    r = run(site, "--rollback", FAIL_DOCKER="build app")
    assert r.returncode == 1
    opts, _ = _rec(recorded()[1])
    assert opts["--result"] == "ROLLBACK-FAILED"


@pytest.mark.parametrize("how", ["option", "option=", "env", "option wins"])
def test_the_change_ticket_reaches_the_record(site, recorded, how):
    env = {"DEPLOY_TASK": "T1"} if how in ("env", "option wins") else {}
    args = {"option": ["--task", "C7"], "option=": ["--task=C7"], "env": [], "option wins": ["--task", "C7"]}[how]
    r = run(site, *args, "v1.1.0", **env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert _rec(recorded()[0])[0]["--task"] == ("T1" if how == "env" else "C7")


@pytest.mark.parametrize("task", ["x;reboot", "C123456", "t12"])
def test_a_value_that_is_not_a_ticket_is_left_out(site, recorded, task):
    r = run(site, "--task", task, "v1.1.0")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "--task" not in _rec(recorded()[0])[0] and "is not a change ticket id" in r.stdout


@pytest.mark.parametrize("mode", ["fail", "hang", "stubborn"])
def test_a_recorder_that_fails_never_fails_the_update(site, recorded, mode):
    import time
    t = time.time()
    r = run(site, "v1.1.0", REC_MODE=mode)
    assert time.time() - t < 30                           # cut after CHANGE_RECORD_WAIT, KILL 5 s later
    assert r.returncode == 0, r.stdout + r.stderr
    assert "no change record written" in r.stdout and rev(site) == "v1.1.0"
    r = run(site, "--rollback", REC_MODE=mode, FAIL_DOCKER="build app")
    assert r.returncode == 1                              # and never turns a failure into success


def test_no_setting_no_record(site, tmp_path):
    rec = site["tmp"] / "bin" / "change-record"
    _exe(rec, RECORDER)
    site["env"]["RECORDS"] = str(tmp_path / "records.log")
    r = run(site, "v1.1.0")                               # a recorder exists but nothing names it
    assert r.returncode == 0 and "change record" not in r.stdout and not (tmp_path / "records.log").exists()
    r = run(site, "--rollback", CHANGE_RECORD=str(tmp_path / "missing"))
    assert r.returncode == 0 and "is not executable: no change record" in r.stdout


def test_the_environment_names_the_recorder_too(site, tmp_path):
    rec = site["tmp"] / "bin" / "change-record"
    _exe(rec, RECORDER)
    log = tmp_path / "records.log"
    r = run(site, "v1.1.0", CHANGE_RECORD=str(rec), RECORDS=str(log))
    assert r.returncode == 0, r.stdout + r.stderr
    assert _rec(log.read_text().splitlines()[0])[0]["--result"] == "OK"


def test_dry_runs_and_lock_refusals_record_nothing(site, recorded):
    assert run(site, "--dry-run", "v1.1.0").returncode == 0
    import fcntl
    (site["base"] / "logs").mkdir(exist_ok=True)
    with open(site["base"] / "logs" / "deploy.lock", "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert run(site, "v1.1.0").returncode == 1
    assert recorded() == []


def test_a_signal_records_interrupted(site, recorded):
    import signal
    import time
    slow = site["base"] / "app" / "ops" / "backup-dump.sh"
    started = site["tmp"] / "dump-started"
    slow.write_text(slow.read_text().replace('set -eu  # --pre-update', 'set -eu  # --pre-update\ntouch {}\nsleep 2'
                                             .format(started)))
    p = subprocess.Popen(["bash", str(SCRIPT), "v1.1.0"], cwd=site["tmp"], env=site["env"], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
    for _ in range(300):
        if started.exists():
            break
        time.sleep(0.05)
    p.send_signal(signal.SIGTERM)
    p.communicate(timeout=60)
    assert p.returncode == 143
    opts, items = _rec(recorded()[0])
    assert opts["--result"] == "INTERRUPTED" and items == []
    assert rev(site) == "v1.0.0"                          # stopped after the dump, before the swap
