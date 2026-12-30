"""The consoles' shared unlock folder is writable by every console that mounts it, so its files
are opened without following a symbolic link and only as regular files, and ended-unlocks.json is read and written with
a size cap. Each test but the honest-use check fails on the code before this change."""
import fcntl
import json
import os
import threading
import time

import pytest

from medialib.web import auth as auth_mod

OWNER = "owner@example.test"


def _auth(password_file, tmp_path, shared):
    (tmp_path / "state").mkdir(exist_ok=True)
    return auth_mod.Auth(OWNER, "https://host.test", str(password_file), None, str(tmp_path / "state"),
                         unlock_dir=str(shared))


@pytest.fixture
def password_file(tmp_path):
    p = tmp_path / "pw"
    p.write_text(auth_mod.hash_password("correct horse battery") + "\n")
    return p


@pytest.fixture
def shared(tmp_path):
    folder = tmp_path / "unlock"
    folder.mkdir(mode=0o700)
    return folder


def test_a_linked_key_file_is_not_used(tmp_path, shared):
    secret = tmp_path / "victim-secret"
    secret.write_bytes(b"s" * 40)
    (shared / "key").symlink_to(secret)
    assert auth_mod.shared_key(str(shared / "key")) is None


def test_a_fifo_as_key_neither_blocks_nor_passes(shared):
    os.mkfifo(shared / "key")
    got = []
    t = threading.Thread(target=lambda: got.append(auth_mod.shared_key(str(shared / "key"))), daemon=True)
    t.start()
    t.join(5)
    assert not t.is_alive() and got == [None]


def test_an_oversized_key_file_is_not_used(shared):
    (shared / "key").write_bytes(b"k" * 4097)
    assert auth_mod.shared_key(str(shared / "key")) is None


def test_a_linked_ended_file_ends_every_unlock(password_file, tmp_path, shared):
    a = _auth(password_file, tmp_path, shared)
    token, _ = a.start_session()
    assert a.session_until(token) is not None
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text("{}")
    (shared / "ended-unlocks.json").symlink_to(elsewhere)
    assert a.session_until(token) is None


def test_a_directory_as_ended_file_ends_every_unlock(password_file, tmp_path, shared):
    a = _auth(password_file, tmp_path, shared)
    token, _ = a.start_session()
    (shared / "ended-unlocks.json").mkdir()
    assert a.session_until(token) is None


def test_an_oversized_ended_file_is_not_parsed_and_ends_every_unlock(password_file, tmp_path, shared):
    """A huge ended-unlocks.json was parsed whole on every session check (memory)."""
    a = _auth(password_file, tmp_path, shared)
    token, _ = a.start_session()
    big = {f"f{i:015d}": time.time() + 3600 for i in range(auth_mod.ENDED_MAX_BYTES // 20)}
    (shared / "ended-unlocks.json").write_text(json.dumps(big))
    assert os.path.getsize(shared / "ended-unlocks.json") > 64 * 1024
    assert a.session_until(token) is None


def test_a_broken_ended_file_still_ends_nothing(password_file, tmp_path, shared):
    a = _auth(password_file, tmp_path, shared)
    token, _ = a.start_session()
    (shared / "ended-unlocks.json").write_text("not json")
    assert a.session_until(token) is not None


def test_a_lock_keeps_only_the_newest_entries(password_file, tmp_path, shared):
    a = _auth(password_file, tmp_path, shared)
    now = time.time()
    many = {f"o{i:015d}": now + 60 + i for i in range(600)}
    many["expired00000000"] = now - 1
    many["x" * 40] = now + 9999                          # longer than a family: not one a console wrote
    (shared / "ended-unlocks.json").write_text(json.dumps(many))
    token, _ = a.start_session()
    a.end_session(token)
    data = json.loads((shared / "ended-unlocks.json").read_text())
    assert len(data) == 512 and token.split(".")[3][:16] in data
    assert "expired00000000" not in data and "x" * 40 not in data
    assert "o000000000000599" in data and "o000000000000000" not in data


def test_a_lock_does_not_follow_a_linked_lock_file(password_file, tmp_path, shared, capsys):
    """`ended-unlocks.json.lock` planted as a link made the Lock create the link's target."""
    target = tmp_path / "victim-state" / "made-by-lock"
    target.parent.mkdir()
    (shared / "ended-unlocks.json.lock").symlink_to(target)
    a = _auth(password_file, tmp_path, shared)
    token, _ = a.start_session()
    a.end_session(token)
    assert not target.exists()
    assert a.session_until(token) is None and "could not record the Lock" in capsys.readouterr().err


def test_a_lock_leaves_an_oversized_ended_file_as_it_is(password_file, tmp_path, shared, capsys):
    path = shared / "ended-unlocks.json"
    a = _auth(password_file, tmp_path, shared)
    token, _ = a.start_session()
    path.write_text(json.dumps({"pad": "p" * (64 * 1024 + 10)}))
    before = path.read_bytes()
    a._ended_on_disk = lambda: {}                # reach the write even though the check already refuses the unlock
    a.end_session(token)
    assert path.read_bytes() == before and "could not record the Lock" in capsys.readouterr().err


def test_a_number_too_big_for_a_float_ends_every_unlock(password_file, tmp_path, shared):
    """float() of a 400-digit integer raised OverflowError, uncaught (every request with a cookie failed)."""
    a = _auth(password_file, tmp_path, shared)
    token, _ = a.start_session()
    (shared / "ended-unlocks.json").write_text('{"aaaa": 1' + "0" * 400 + "}")
    assert a.session_until(token) is None


def test_a_lock_held_for_ever_by_another_console_does_not_hang_a_lock(password_file, tmp_path, shared, capsys):
    a = _auth(password_file, tmp_path, shared)
    token, _ = a.start_session()
    with open(shared / "ended-unlocks.json.lock", "a") as other:
        fcntl.flock(other, fcntl.LOCK_EX)
        t0 = time.monotonic()
        a.end_session(token)
        assert time.monotonic() - t0 < 5
    assert a.session_until(token) is None and "could not record the Lock" in capsys.readouterr().err


def test_a_lock_drops_entries_beyond_any_cap(password_file, tmp_path, shared):
    path = shared / "ended-unlocks.json"
    path.write_text(json.dumps({"farfuture000000": time.time() + 10 ** 6}))
    a = _auth(password_file, tmp_path, shared)
    a.end_session(a.start_session()[0])
    assert "farfuture000000" not in json.loads(path.read_text())
