"""The Tailscale-User-Login header counts only from the peers in MEDIALIB_TRUSTED_PEERS, when that is set."""
import json
import socket
import threading
import urllib.request

import pytest

from medialib.web import auth as auth_mod
from medialib.web import server

OWNER = "owner@example.test"


def test_parse_peers():
    assert server.parse_peers("") is None and server.parse_peers(None) is None and server.parse_peers(" , ") is None
    nets = server.parse_peers("192.0.2.1, 198.51.100.0/24,2001:db8::/32")
    assert [str(n) for n in nets] == ["192.0.2.1/32", "198.51.100.0/24", "2001:db8::/32"]
    with pytest.raises(ValueError, match="MEDIALIB_TRUSTED_PEERS"):
        server.parse_peers("192.0.2.1, not-an-address")


def test_peer_trusted():
    nets = server.parse_peers("192.0.2.1,198.51.100.0/24")
    assert server.peer_trusted("192.0.2.1", nets) and server.peer_trusted("198.51.100.77", nets)
    assert server.peer_trusted("::ffff:198.51.100.5", nets), "an IPv4 peer on a dual-stack socket"
    assert not server.peer_trusted("192.0.2.2", nets) and not server.peer_trusted("127.0.0.1", nets)
    assert not server.peer_trusted("garbage", nets)


def test_from_env_passes_the_peers(monkeypatch):
    monkeypatch.setenv("MEDIALIB_TRUSTED_PEERS", "192.0.2.1")
    assert server.from_env(None)["trusted_peers"] == "192.0.2.1"
    monkeypatch.delenv("MEDIALIB_TRUSTED_PEERS")
    assert server.from_env(None)["trusted_peers"] == ""


@pytest.fixture
def serve(cfg, tmp_path):
    started = []

    def start(peers):
        (tmp_path / "password").write_text(auth_mod.hash_password("made-up password") + "\n")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        origin = "http://127.0.0.1:{}".format(port)
        app = server.App(cfg, owner_login=OWNER, origin=origin, password_file=str(tmp_path / "password"),
                         passkeys_file=str(tmp_path / "passkeys.json"), state_dir=str(tmp_path / "state"),
                         cookie_secure=False, trusted_peers=peers)
        httpd = server.Server(("127.0.0.1", port), server.make_handler(app))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        started.append((httpd, app))
        return origin

    yield start
    for httpd, app in started:
        httpd.shutdown()
        httpd.server_close()
        app.close()


def _session(origin):
    req = urllib.request.Request(origin + "/api/session", headers={"Tailscale-User-Login": OWNER})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


@pytest.mark.parametrize("peers, owner", [
    ("", True),                           # unset: every peer, as before
    ("127.0.0.1", True),                  # the test client is the trusted peer
    ("127.0.0.0/8, 203.0.113.3", True),
    ("203.0.113.3", False),               # the header from anyone else is ignored
    ("198.51.100.0/24", False),
])
def test_header_counts_only_from_trusted_peers(serve, peers, owner):
    s = _session(serve(peers))
    assert s["owner"] is owner
    assert s["login"] == (OWNER if owner else "")


def test_an_ipv4_mapped_entry_matches_the_ipv4_peer():
    nets = server.parse_peers("::ffff:198.51.100.5, ::ffff:203.0.113.0/120")
    assert server.peer_trusted("198.51.100.5", nets)
    assert server.peer_trusted("::ffff:198.51.100.5", nets)
    assert server.peer_trusted("203.0.113.9", nets)
    assert not server.peer_trusted("198.51.100.6", nets)
