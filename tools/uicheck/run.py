#!/usr/bin/env python3
"""Browser checks of the console, against a copy of the development database.

For each check script in checks/ (or the ones named): a fresh copy of the dev
database (``--template``, default ``medialib``) is made, migrated and given the
test items, a console is started on a free local port with a throw-away
password, the script drives it in headless Chromium (Playwright), and the copy
goes again. A script prints PASS/FAIL lines and ends with ALL PASS or N FAILED.

    .venv/bin/python tools/uicheck/run.py                 # every check
    .venv/bin/python tools/uicheck/run.py shelf keyboard  # some
    .venv/bin/python tools/uicheck/run.py --perf 10 4     # timings: 10x the library, 4x slower CPU, with budgets
    .venv/bin/python tools/uicheck/run.py --made-up shelf # on a made-up library (madeup.py) instead of the dev one
    .venv/bin/python tools/uicheck/run.py --smoke         # the smoke subset on a made-up library (what CI runs)

Needs the dev cluster (tools/devdb.py), Node and Playwright (README.md); without
--made-up also a library in the dev database and its covers in media/.
"""
import argparse
import os
import shutil
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
LOGIN = "owner@uicheck.test"
# the smoke subset a public CI runs on made-up data (README.md): checks that pass on any library and wait for what the
# page shows rather than for animations; the rest stay a by-hand run
SMOKE = ["shelf", "keyboard", "panel-bottom", "full-page", "series", "panel-nav", "reopen", "regressions", "collection-edit",
         "spreadsheet"]


def external_db():
    """A database server named in the environment (CI: a service container) instead of the dev cluster."""
    return bool(os.environ.get("MEDIALIB_DB_HOST"))


def dev_env():
    if external_db():                                   # the environment's own settings, as tests/conftest.py takes them
        return {k: os.environ[k] for k in ("MEDIALIB_DB_HOST", "MEDIALIB_DB_PORT", "MEDIALIB_SECRETS_DIR") if k in os.environ}
    out = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "devdb.py"), "env"], check=True,
                         capture_output=True, text=True).stdout
    env = {}
    for line in out.splitlines():
        if line.startswith("export ") and "=" in line:
            k, _, v = line[7:].partition("=")
            env[k] = v
    return env


def superuser(env):
    import psycopg
    e = dict(os.environ, **env)
    secret = open(os.path.join(e["MEDIALIB_SECRETS_DIR"], "postgres.pw")).read().strip()
    return psycopg.connect(host=e["MEDIALIB_DB_HOST"], port=e.get("MEDIALIB_DB_PORT", "5432"), user="postgres", password=secret,
                           dbname="postgres", autocommit=True, connect_timeout=10)


def psql(env, sql):
    with superuser(env) as conn:
        conn.execute(sql)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def busy_template(env, template):
    """Sessions on the template database (a copy needs it alone): a console or psql left on it."""
    with superuser(env) as conn:
        return conn.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = %s", (template,)).fetchone()[0]


def run_one(name, args, base_env, template, media):
    db = "uicheck_" + secrets.token_hex(4)
    pw = secrets.token_urlsafe(12)
    port = free_port()
    state = tempfile.mkdtemp(prefix="uicheck-")           # the throw-away password's hash and the server's log: removed after
    env = dict(os.environ, **base_env, MEDIALIB_DB_NAME=db)
    server = None
    try:
        psql(base_env, 'CREATE DATABASE "{}" TEMPLATE "{}" OWNER ml_owner'.format(db, template))
        for cmd in (["migrate"], ["test-data"]):
            r = subprocess.run([sys.executable, "-m", "medialib"] + cmd, cwd=ROOT, env=env, capture_output=True, text=True)
            if r.returncode:
                return False, ["setup: medialib {} failed:".format(cmd[0])] + (r.stderr or r.stdout).strip().splitlines()[-8:]
        sys.path.insert(0, ROOT)
        from medialib.web import auth
        with open(os.path.join(state, "pw"), "w") as fh:
            fh.write(auth.hash_password(pw) + "\n")
        # lookups (Fill missing, Suggest series, TMDB) answer from recorded/ only: a check never reaches the network
        env.update(MEDIALIB_MEDIA_DIR=media, OWNER_LOGIN=LOGIN, MEDIALIB_COOKIE_SECURE="0",
                   MEDIALIB_HTTP_RECORDED=os.path.join(HERE, "recorded"),
                   MEDIALIB_ORIGIN="http://127.0.0.1:{}".format(port), MEDIALIB_PASSWORD_FILE=os.path.join(state, "pw"),
                   MEDIALIB_PASSKEYS_FILE=os.path.join(state, "passkeys.json"), MEDIALIB_STATE_DIR=state)
        log = open(os.path.join(state, "server.log"), "w")
        server = subprocess.Popen([sys.executable, "-m", "medialib", "serve", "--host", "127.0.0.1", "--port", str(port)],
                                  cwd=ROOT, env=env, stdout=log, stderr=log)
        base = "http://127.0.0.1:{}/".format(port)
        up = False
        for _ in range(100):
            if server.poll() is not None:
                break
            try:
                up = urllib.request.urlopen(base + "healthz", timeout=2).status == 200
                break
            except OSError:
                time.sleep(0.2)
        if not up:
            log.flush()
            return False, ["setup: the console did not start:"] + open(os.path.join(state, "server.log")).read().strip().splitlines()[-8:]
        node_env = dict(os.environ, ML_BASE=base, ML_PW=pw, ML_LOGIN=LOGIN)
        r = subprocess.run(["node", os.path.join("checks", name + ".js")] + args, cwd=HERE, env=node_env,
                           capture_output=True, text=True, timeout=600)
        lines = [ln for ln in (r.stdout + r.stderr).splitlines()
                 if ln.startswith(("PASS", "FAIL", "ALL PASS", "items", "PAGEERR", "SKIP", "INFO")) or " FAILED" in ln or "wall" in ln or "Error" in ln or "waiting for" in ln or ".js:" in ln]
        return r.returncode == 0 and any(ln.startswith("ALL PASS") for ln in lines), lines
    finally:
        if server:
            server.terminate()
            server.wait(10)
        psql(base_env, 'DROP DATABASE IF EXISTS "{}" WITH (FORCE)'.format(db))
        shutil.rmtree(state, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("checks", nargs="*", help="names in checks/ (default: all but perf; with --smoke: the smoke subset)")
    ap.add_argument("--template", default="medialib", help="the dev database to copy (default medialib)")
    ap.add_argument("--media", help="the covers folder the console serves (default media/; with --made-up its own)")
    ap.add_argument("--made-up", action="store_true", help="build a made-up library first (madeup.py) and copy that "
                    "instead of the dev one; it goes again afterwards")
    ap.add_argument("--smoke", action="store_true", help="the smoke subset (SMOKE) on a made-up library: what a public CI runs")
    ap.add_argument("--perf", nargs="*", metavar="N THROTTLE", help="run the timings instead: clone factor, CPU slowdown; "
                    "fails when a step misses its budget (perf.js)")
    a = ap.parse_args()
    made_up = a.made_up or a.smoke
    env = dev_env()
    if not external_db():
        subprocess.run([sys.executable, os.path.join(ROOT, "tools", "devdb.py"), "start"], check=False, capture_output=True)
    template, media, scratch = a.template, a.media or os.path.join(ROOT, "media"), None
    if made_up:
        sys.path.insert(0, HERE)
        import madeup
        template = "uicheck_madeup_" + secrets.token_hex(4)
        scratch = media = a.media or tempfile.mkdtemp(prefix="uicheck-madeup-")
        if a.media:
            scratch = None                                  # a folder named here is kept
        try:
            madeup.create(template, media, log=lambda m: print("made-up library: " + m))
        except Exception as e:  # noqa: BLE001 - say what went wrong, clean up below
            print("setup: the made-up library could not be built: {}".format(e))
            if scratch:
                shutil.rmtree(scratch, ignore_errors=True)
            return 2
    try:
        n = busy_template(env, template)
        for _ in range(50 if made_up else 0):           # the builder's own sessions take a moment to end
            if not n:
                break
            time.sleep(0.1)
            n = busy_template(env, template)
        if n:
            print("{} session(s) on the database {}: a copy needs it alone. Stop the dev console or psql on it, "
                  "or copy it once to another name and pass --template.".format(n, template))
            return 2
        if a.perf is not None:
            todo = [("perf", a.perf or ["10", "4"])]
        else:
            names = a.checks or (SMOKE if a.smoke else
                                 sorted(f[:-3] for f in os.listdir(os.path.join(HERE, "checks")) if f.endswith(".js") and f != "perf.js"))
            todo = [(n, []) for n in names]
        failed = 0
        for name, args in todo:
            ok, lines = run_one(name, args, env, template, media)
            print("== {} {}".format(name, "ok" if ok else "FAILED"))
            for ln in lines:
                if not ln.startswith("PASS") or not ok or name == "perf":
                    print("   " + ln)
            failed += not ok
        print("{} of {} checks failed".format(failed, len(todo)) if failed else "all {} checks pass".format(len(todo)))
        return 1 if failed else 0
    finally:
        if made_up:
            psql(env, 'DROP DATABASE IF EXISTS "{}" WITH (FORCE)'.format(template))
            if scratch:
                shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
