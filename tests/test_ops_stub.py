"""Helpers for the ops script tests (no tests here): a scratch install folder with the ops scripts in app/ops, stub
commands first on PATH (docker, psql, pg_dump, ...), an alert command that records what it was given, and a small
HTTP server for /api/health answers and healthchecks pings. No real docker or database is used."""
import http.server
import json
import os
import shutil
import subprocess
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# One stub for every command. Rules (STUB_DIR/rules.json) are tried in order: {"prog": name, "match": text that
# must be in the command line, "out": stdout, "err": stderr, "rc": exit code}. Without a rule: docker exec on
# medialib-db runs the command here, with /backups and /archive pointed at the install folder; pg_dump,
# pg_dumpall and pg_basebackup write a small file where they are told to; everything else prints nothing and
# succeeds. Every call is logged to STUB_DIR/calls.log, one JSON list per line.
STUB = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
prog, args = os.path.basename(sys.argv[0]), sys.argv[1:]
d, inst = os.environ["STUB_DIR"], os.environ["STUB_INST"]
line = " ".join([prog] + args)
with open(os.path.join(d, "calls.log"), "a") as f:
    f.write(json.dumps([prog] + args) + "\n")
try:
    with open(os.path.join(d, "rules.json")) as f:
        rules = json.load(f)
except OSError:
    rules = []
for r in rules:
    if r.get("prog", prog) == prog and r.get("match", "") in line:
        sys.stdout.write(r.get("out", ""))
        sys.stderr.write(r.get("err", ""))
        sys.exit(r.get("rc", 0))
MAP = (("/backups", inst + "/backups"), ("/archive", inst + "/wal-archive"))
def here(p):
    for a, b in MAP:
        if p == a or p.startswith(a + "/"):
            return b + p[len(a):]
    return p
if prog == "docker":
    if args[:1] == ["exec"]:
        rest = args[1:]
        while rest and rest[0].startswith("-"):
            rest = rest[2:] if rest[0] in ("-u", "-e", "-w") else rest[1:]
        if rest and rest[0] == "medialib-db":
            r = subprocess.run([here(a) for a in rest[1:]], capture_output=True, text=True)
            out = r.stdout
            for a, b in MAP:
                out = out.replace(b, a)
            sys.stdout.write(out)
            sys.stderr.write(r.stderr)
            sys.exit(r.returncode)
    sys.exit(0)
if prog in ("pg_dump", "pg_dumpall") and "-f" in args:
    with open(args[args.index("-f") + 1], "w") as f:
        f.write(prog + " output\n")
if prog == "pg_basebackup":
    t = args[args.index("-D") + 1]
    os.makedirs(t)
    with open(os.path.join(t, "backup_manifest"), "w") as f:
        f.write('{ "PostgreSQL-Backup-Manifest-Version": 2,\n"WAL-Ranges": [\n{ "Timeline": 1, "Start-LSN": "0/2000028", "End-LSN": "0/2000100" }\n] }\n')
    open(os.path.join(t, "base.tar.gz"), "w").close()
sys.exit(0)
'''

ALERT = r'''#!/usr/bin/env python3
import json, os, sys
with open(os.environ["ALERTS_FILE"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
sys.exit(int(os.environ.get("ALERT_RC", "0")))
'''

STUBBED = ("docker", "psql", "pg_dump", "pg_dumpall", "pg_basebackup", "pg_verifybackup", "pg_archivecleanup",
           "pg_restore", "pg_ctl", "pg_amcheck")


class Install:
    """A scratch install folder: <tmp>/inst with app/ops (copied), backups/{dumps,base}, wal-archive, state,
    secrets and .env; <tmp>/bin with the stubs."""

    def __init__(self, tmp_path, alert_command=True):
        self.tmp = tmp_path
        self.dir = tmp_path / "inst"
        self.ops = self.dir / "app" / "ops"
        shutil.copytree(os.path.join(ROOT, "ops"), self.ops)
        for sub in ("backups/dumps", "backups/base", "wal-archive", "state", "secrets", "logs"):
            (self.dir / sub).mkdir(parents=True)
        self.stub = tmp_path / "stub"
        self.stub.mkdir()
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        for name in STUBBED:
            self._exe(name, STUB)
        self._exe("alert-stub", ALERT)
        self.alerts_file = tmp_path / "alerts.jsonl"
        env_lines = ["# test install", "ML_UID=1000"]
        if alert_command:
            env_lines.append('ALERT_COMMAND="{} --prio high --"  # the notifier'.format(self.bin / "alert-stub"))
        self.write_env(env_lines)
        self.rules([])

    def _exe(self, name, text):
        p = self.bin / name
        p.write_text(text)
        p.chmod(0o755)

    def write_env(self, lines):
        (self.dir / ".env").write_text("\n".join(lines) + "\n")

    def add_env(self, line):
        with open(self.dir / ".env", "a") as f:
            f.write(line + "\n")

    def rules(self, rules):
        (self.stub / "rules.json").write_text(json.dumps(rules))

    def healthchecks(self, base_url, keys=("DUMP", "BASE", "RESTORE", "HEALTH")):
        (self.dir / "secrets" / "healthchecks.env").write_text(
            "".join("HC_PING_{0}={1}/hc/{2}\n".format(k, base_url, k.lower()) for k in keys))

    def run(self, script, *args, env=None, timeout=60):
        e = {"PATH": "{}:{}".format(self.bin, os.environ["PATH"]), "HOME": str(self.tmp), "LANG": "C.UTF-8",
             "STUB_DIR": str(self.stub), "STUB_INST": str(self.dir), "ALERTS_FILE": str(self.alerts_file),
             "GIT_CEILING_DIRECTORIES": str(self.tmp), "TMPDIR": str(self.tmp)}
        if "TZ" in os.environ:                # the script's `date` and the test's date.today() name the same day
            e["TZ"] = os.environ["TZ"]
        e.update(env or {})
        return subprocess.run(["bash", str(self.ops / script), *args], capture_output=True, text=True, env=e,
                              timeout=timeout, cwd=str(self.tmp))

    def alerts(self):
        """What the alert command got: [[--prio, high, --, title, body], ...]"""
        if not self.alerts_file.exists():
            return []
        return [json.loads(x) for x in self.alerts_file.read_text().splitlines()]

    def calls(self):
        p = self.stub / "calls.log"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def memo(self, kind):
        p = self.dir / "logs" / "alert-memos" / kind
        return p.read_text().strip() if p.exists() else None


class Server:
    """127.0.0.1 HTTP server: answers[path] = (status, body); every request path is recorded."""

    def __init__(self):
        self.answers = {}
        self.paths = []
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                outer.paths.append(self.path)
                status, body = outer.answers.get(self.path, (200, "OK"))
                data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:{}".format(self.httpd.server_address[1])
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def hc(self, key):
        """The healthchecks pings of one key: ['start', 'success', 'fail', ...] in order."""
        out = []
        for p in self.paths:
            if p == "/hc/" + key:
                out.append("success")
            elif p.startswith("/hc/" + key + "/"):
                out.append(p.rsplit("/", 1)[1])
        return out

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
