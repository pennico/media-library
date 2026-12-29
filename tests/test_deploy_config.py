"""The deployment's fixed facts that live in more than one file: the PostgreSQL image (compose, CI, the restore test,
the dev cluster's version), the database log's line prefix, each program's application_name, the cron lines'
log folder (one no container mounts), and that the import snapshot is mounted per run only (D108)."""
import dataclasses
import os
import re

import pytest

from medialib import __main__ as cli
from medialib import config, db

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
        return fh.read()


def compose_image():
    m = re.search(r"^    image: (postgres:\S+)", read("deploy/docker-compose.yml"), re.M)
    assert m, "no postgres image line in deploy/docker-compose.yml"
    return m.group(1)


def test_the_postgres_image_is_pinned_by_tag_and_digest_everywhere():
    image = compose_image()
    m = re.fullmatch(r"postgres:(18\.\d+)-bookworm@sha256:[0-9a-f]{64}", image)
    assert m, image
    ci = re.findall(r"image: (postgres:\S+)", read(".github/workflows/ci.yml"))
    assert ci and set(ci) == {image}
    assert "IMG=${MEDIALIB_PG_IMAGE:-" + image + "}" in read("ops/restore-test.sh")
    assert 'PG_VERSION = "{}"'.format(m.group(1)) in read("tools/devdb.py")


def test_the_database_log_says_who_and_which_program():
    compose = read("deploy/docker-compose.yml")
    assert '- "log_line_prefix=%m [%p] %q%u@%d %a "' in compose


@pytest.mark.parametrize("cmd, name", [("serve", "medialib-console"), ("purge-trash", "medialib-purge-trash"),
                                       ("joplin-lists", "medialib-joplin-lists"), ("migrate", "medialib-migrate")])
def test_each_command_connects_under_its_own_name(cmd, name):
    assert cli.app_name(cmd) == name


def test_the_command_line_passes_its_name_to_the_connections(monkeypatch):
    seen = {}

    def stop(**kw):
        seen.update(kw)
        raise SystemExit(0)
    monkeypatch.setattr(config, "from_env", stop)
    with pytest.raises(SystemExit):
        cli.main(["purge-trash"])
    assert seen == {"app_name": "medialib-purge-trash"}


def test_the_database_sees_the_application_name(cfg):
    assert cfg.app_name == "medialib"                                  # library use and tools keep the plain name
    named = dataclasses.replace(cfg, app_name=cli.app_name("check"))
    with db.connect(named) as conn:
        assert conn.execute("SELECT current_setting('application_name') AS a").fetchone()["a"] == "medialib-check"


def test_every_cron_line_logs_into_a_folder_no_container_mounts():
    install = read("docs/INSTALL.md")
    cron = [line for line in install.splitlines() if re.match(r'\s*echo "[0-9*]', line)]
    assert len(cron) == 7
    for line in cron:
        target = re.search(r">>? (\S+) 2>&1\"$", line)
        assert target and re.fullmatch(r"\$BASE/logs/[a-z-]+\.log", target.group(1)), line
    for compose in ("deploy/docker-compose.yml", "deploy/joplin/compose.yml"):
        mounts = re.findall(r"^\s+- (\S+):/", read(compose), re.M)
        assert mounts and not [m for m in mounts if m.rstrip("/") in ("./logs", ".", "./")], (compose, mounts)
    assert "local f=$BASE/logs/$1.log" in read("ops/lib.sh")
    assert "\nMEMOS=$BASE/logs/alert-memos\n" in read("ops/backup-alert.sh")          # not state/: the console's


def test_no_compose_file_mounts_the_import_snapshot():
    # D108: the import and adopt-files take the snapshot folder with `docker compose run -v` for that run only.
    for compose in ("deploy/docker-compose.yml", "deploy/joplin/compose.yml"):
        text = read(compose)
        assert "SNAPSHOT_DIR" not in text and ":/snapshot" not in text, compose
    assert "SNAPSHOT_DIR" not in read("deploy/env.example")
    assert "SNAPSHOT_DIR" not in read(".github/workflows/ci.yml")
    runs = [line for line in read("docs/INSTALL.md").splitlines()
            if re.search(r"tools (import|adopt-files) /snapshot", line)]
    assert len(runs) == 3 and all(re.search(r'run --rm -v "\$PWD/snapshot:/snapshot:ro" tools ', r) for r in runs), runs
