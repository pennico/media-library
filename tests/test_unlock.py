"""One unlock for the consoles on this host (owner 2026-11-08): a signed cookie that any console reading the same
password file accepts, renewed by use, at most 12 hours. No database needed."""
from medialib.web import auth as auth_mod

OWNER = "owner@example.test"


def _auth(pw_file, tmp_path, session_s=1800):
    return auth_mod.Auth(OWNER, "https://host.test", str(pw_file), str(tmp_path / "pk.json"), str(tmp_path), session_s)


def _pw(tmp_path, text="correct horse battery"):
    p = tmp_path / "pw"
    p.write_text(auth_mod.hash_password(text) + "\n")
    return p


def test_one_unlock_for_every_console_with_the_same_password_file(tmp_path):
    pw = _pw(tmp_path)
    media, finance = _auth(pw, tmp_path), _auth(pw, tmp_path)
    token, until = finance.start_session()
    assert media.session_until(token) == until
    assert media.session_until(token[:-2] + "xx") is None
    first, end, nonce, mac = token.split(".")[1:]
    assert media.session_until("v1.{}.{}.{}.{}".format(first, int(end) + 3600, nonce, mac)) is None
    assert auth_mod.UNLOCK_COOKIE == "__Host-console_unlock"          # the finance console's cookie too


def test_a_new_password_ends_every_unlock(tmp_path):
    pw = _pw(tmp_path)
    a = _auth(pw, tmp_path)
    token, _ = a.start_session()
    _pw(tmp_path, "another one entirely")
    assert a.session_until(token) is None


def test_renewed_by_use_never_past_twelve_hours(tmp_path, monkeypatch):
    a = _auth(_pw(tmp_path), tmp_path, session_s=600)
    t0 = 1_800_000_000.0
    monkeypatch.setattr(auth_mod.time, "time", lambda: t0)
    token, until = a.start_session()
    assert until == t0 + 600 and a.renew(token) is None
    monkeypatch.setattr(auth_mod.time, "time", lambda: t0 + 300)
    token2, until2 = a.renew(token)
    assert until2 == t0 + 900
    monkeypatch.setattr(auth_mod.time, "time", lambda: t0 + auth_mod.MAX_UNLOCK_S - 100)
    capped, cap_until = a.start_session(first=t0)
    assert cap_until == t0 + auth_mod.MAX_UNLOCK_S
    monkeypatch.setattr(auth_mod.time, "time", lambda: t0 + auth_mod.MAX_UNLOCK_S + 1)
    assert a.session_until(capped) is None


def test_lock_refuses_that_unlock_here(tmp_path):
    a = _auth(_pw(tmp_path), tmp_path)
    token, _ = a.start_session()
    a.end_session(token)
    assert a.session_until(token) is None


def test_lock_ends_the_unlock_it_renews_everywhere_on_the_state_folder(tmp_path, monkeypatch):
    pw = _pw(tmp_path)
    a, other = _auth(pw, tmp_path), _auth(pw, tmp_path)          # two console processes, one state folder
    t0 = 1_800_000_000.0
    monkeypatch.setattr(auth_mod.time, "time", lambda: t0)
    old, _ = a.start_session()
    elsewhere, _ = a.start_session()                             # another unlock, from another device
    assert other.session_until(old)                              # read before the Lock: nothing cached stays
    monkeypatch.setattr(auth_mod.time, "time", lambda: t0 + 300)
    new, _ = a.renew(old)
    assert new != old and a.session_until(old) and a.session_until(new)
    a.end_session(new)                                           # Lock, with the value the browser holds now
    assert a.session_until(old) is None and a.session_until(new) is None and a.renew(old) is None
    assert other.session_until(old) is None and other.session_until(new) is None
    restarted = _auth(pw, tmp_path)
    assert restarted.session_until(old) is None and restarted.session_until(new) is None
    assert restarted.session_until(elsewhere) and other.session_until(elsewhere)


def test_ended_unlocks_are_kept_until_their_cap(tmp_path, monkeypatch):
    a = _auth(_pw(tmp_path), tmp_path)
    t0 = 1_800_000_000.0
    monkeypatch.setattr(auth_mod.time, "time", lambda: t0)
    first, _ = a.start_session()
    a.end_session(first)
    monkeypatch.setattr(auth_mod.time, "time", lambda: t0 + auth_mod.MAX_UNLOCK_S + 10)
    second, _ = a.start_session()
    a.end_session(second)                                        # prunes what is past its cap
    import json
    kept = json.loads((tmp_path / "ended-unlocks.json").read_text())
    assert len(kept) == 1 and min(kept.values()) > t0 + auth_mod.MAX_UNLOCK_S


def _shared(pw_file, tmp_path, unlock_dir, state):
    (tmp_path / state).mkdir(exist_ok=True)
    return auth_mod.Auth(OWNER, "https://host.test", str(pw_file), None, str(tmp_path / state),
                         unlock_dir=str(unlock_dir) if unlock_dir else None)


def test_the_shared_unlock_folder_ends_a_lock_in_every_console(tmp_path):
    """With the consoles' shared folder the key is a random file the first console makes, and a Lock in one console is
    refused by the others, each with its own state folder."""
    import json
    pw, shared = _pw(tmp_path), tmp_path / "unlock"
    shared.mkdir()
    media, finance = _shared(pw, tmp_path, shared, "m"), _shared(pw, tmp_path, shared, "f")
    token, until = media.start_session()
    key = (shared / "key").read_bytes()
    assert len(key) == 32 and [x.name for x in shared.iterdir()] == ["key"]
    assert finance.session_until(token) == until
    alone = _shared(pw, tmp_path, None, "a")                     # without the folder: the old key
    assert alone.session_until(token) is None and media.session_until(alone.start_session()[0]) is None
    finance.end_session(token)
    assert media.session_until(token) is None                    # locked in the other console
    assert set(json.loads((shared / "ended-unlocks.json").read_text())) == {token.split(".")[3][:auth_mod.FAMILY_LEN]}
    later = _shared(pw, tmp_path, shared, "m")
    assert later.session_until(token) is None and (shared / "key").read_bytes() == key
    (shared / "key").write_bytes(b"short")
    assert later.session_until(later.start_session()[0]) is not None   # unusable: this process's own unlock
    assert finance.session_until(later.start_session()[0]) is None


def test_two_consoles_making_the_key_at_once_agree(tmp_path):
    path = str(tmp_path / "key")
    keys = {auth_mod.shared_key(path) for _ in range(3)}
    assert len(keys) == 1 and len(keys.pop()) == 32
    assert [p.name for p in tmp_path.iterdir()] == ["key"]


def test_a_lock_that_cannot_be_written_still_locks_here(tmp_path, capsys):
    pw, shared = _pw(tmp_path), tmp_path / "unlock"
    shared.mkdir()
    a = _shared(pw, tmp_path, shared, "m")
    token, _ = a.start_session()
    (shared / "ended-unlocks.json.lock").mkdir()                 # opening it fails
    a.end_session(token)
    assert a.session_until(token) is None and "could not record the Lock" in capsys.readouterr().err
