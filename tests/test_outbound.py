"""Outbound fetches: cover downloads only over https from the providers' image hosts (every redirect hop
checked), metadata lookups https only, an overall deadline for both, lookups to one host not holding up
another, and the covers' fetch index safe with two writers. Servers here listen on 127.0.0.1 only."""
import http.server
import io
import json
import os
import socket
import threading
import time

import pytest
from PIL import Image

from medialib import covers, outbound
from medialib.covers import CoverError, CoverStore
from medialib.fill import service


def png(w=64, h=96):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (10, 20, 30)).save(buf, "PNG")
    return buf.getvalue()


PNG = png()


class Handler(http.server.BaseHTTPRequestHandler):

    def do_GET(self):
        self.server.seen.append(self.path)
        self.server.routes[self.path](self)

    def log_message(self, *a):
        pass


def serve(routes):
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    s.daemon_threads, s.routes, s.seen = True, routes, []
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, "http://127.0.0.1:{}".format(s.server_address[1])


def answer(body, ctype="image/png"):
    def h(req):
        req.send_response(200)
        req.send_header("Content-Type", ctype)
        req.send_header("Content-Length", str(len(body)))
        req.end_headers()
        req.wfile.write(body)
    return h


def redirect(to):
    def h(req):
        req.send_response(302)
        req.send_header("Location", to() if callable(to) else to)
        req.end_headers()
    return h


def drip(body, every=0.25):
    """A byte at a time: each socket read is quick, the whole answer is not."""
    def h(req):
        req.send_response(200)
        req.send_header("Content-Length", str(len(body)))
        req.end_headers()
        for b in body:
            try:
                req.wfile.write(bytes([b]))
                req.wfile.flush()
            except OSError:
                return
            time.sleep(every)
    return h


@pytest.fixture
def servers():
    started = []

    def start(routes):
        s, base = serve(routes)
        started.append(s)
        return s, base
    yield start
    for s in started:
        s.shutdown()


@pytest.fixture
def local_hosts(monkeypatch):
    """Let the fetchers talk plain http to 127.0.0.1 (only these tests): what the rules still refuse is then
    the address, not the scheme."""
    monkeypatch.setattr(outbound, "SCHEMES", ("https", "http"), raising=False)
    monkeypatch.setattr(outbound, "COVER_HOSTS", ("127.0.0.1",), raising=False)
    monkeypatch.setattr(outbound, "COVER_REDIRECT_HOSTS", ("127.0.0.1",), raising=False)


def stored(media):
    return [f for _, _, fs in os.walk(os.path.join(media, "covers")) for f in fs]


# ------------------------------------------------------------------ covers

def test_cover_downloads_are_https_only(tmp_path, servers):
    _, base = servers({"/c.png": answer(PNG)})
    store = CoverStore(str(tmp_path / "media"), pause=0)
    with pytest.raises(CoverError):
        store.fetch(base + "/c.png")                      # plain http, even with a real image behind it
    local = tmp_path / "local.png"
    local.write_bytes(PNG)
    with pytest.raises(CoverError):
        store.fetch("file://" + str(local))               # a file on the server
    with pytest.raises(CoverError):
        store.fetch("https://cover.example.test/c.png")   # https, but not an image host
    assert stored(str(tmp_path / "media")) == []
    assert outbound.host_ok("is3-ssl.mzstatic.com", outbound.COVER_HOSTS)
    assert not outbound.host_ok("mzstatic.com.example.test", outbound.COVER_HOSTS)
    assert not outbound.host_ok("evil-image.tmdb.org.example.test", outbound.COVER_HOSTS)


def test_every_redirect_hop_is_checked(tmp_path, servers, local_hosts):
    inner, inner_base = servers({"/inner.png": answer(PNG)})
    elsewhere = inner_base.replace("127.0.0.1", "localhost")       # the same server under a name not allowed
    _, base = servers({"/ok.png": redirect(inner_base + "/inner.png"),
                       "/away.png": redirect(elsewhere + "/inner.png"),
                       "/file.png": redirect("file:///etc/hostname")})
    media = str(tmp_path / "media")
    store = CoverStore(media, pause=0)
    assert store.fetch(base + "/ok.png")["width"] == 64              # an allowed host to an allowed host
    inner.seen.clear()
    with pytest.raises(CoverError):
        store.fetch(base + "/away.png")
    assert inner.seen == []                                         # refused before the request was made
    with pytest.raises(CoverError):
        store.fetch(base + "/file.png")
    assert len(stored(media)) == 1


def test_cover_download_has_an_overall_deadline(tmp_path, servers, local_hosts, monkeypatch):
    monkeypatch.setattr(covers, "COVER_DEADLINE", 1.0, raising=False)
    _, base = servers({"/slow.png": drip(png(20, 30), every=0.1)})
    t = time.monotonic()
    with pytest.raises(CoverError):
        CoverStore(str(tmp_path / "media"), pause=0).fetch(base + "/slow.png")
    assert time.monotonic() - t < 3


# ---------------------------------------------------------------- lookups

def test_lookups_are_https_only(tmp_path, servers):
    _, base = servers({"/x.json": answer(b'{"a": 1}', "application/json")})
    fetch = service.http_fetcher(str(tmp_path / "http"), pause=0)
    with pytest.raises(service.FillError):
        fetch(base + "/x.json")


def test_a_lookup_has_an_overall_deadline(tmp_path, servers, local_hosts, monkeypatch):
    monkeypatch.setattr(service, "FETCH_DEADLINE", 1.0, raising=False)
    _, base = servers({"/slow.json": drip(b'{"a": 1}' + b" " * 24, every=0.2)})
    fetch = service.http_fetcher(str(tmp_path / "http"), pause=0, timeout=2)
    t = time.monotonic()
    with pytest.raises(service.FillError):
        fetch(base + "/slow.json")
    assert time.monotonic() - t < 3


def test_a_slow_host_does_not_hold_up_another(tmp_path, servers, local_hosts):
    arrived, go = threading.Event(), threading.Event()

    def slow(req):
        arrived.set()
        go.wait(5)
        answer(b'{"slow": true}', "application/json")(req)
    _, slow_base = servers({"/a.json": slow})
    _, fast_base = servers({"/b.json": answer(b'{"fast": true}', "application/json")})
    fetch = service.http_fetcher(str(tmp_path / "http"), pause=0)
    got = {}
    t = threading.Thread(target=lambda: got.update(slow=fetch(slow_base + "/a.json")))
    t.start()
    try:
        assert arrived.wait(5)
        start = time.monotonic()
        assert fetch(fast_base + "/b.json") == {"fast": True}
        assert time.monotonic() - start < 1.5
    finally:
        go.set()
        t.join(10)
    assert got["slow"] == {"slow": True}


def trickle(first, rest, every):
    """A bare socket server: `first`, then one piece of `rest` every `every` seconds. Each socket read is quick,
    the status line and headers are not."""
    s = socket.create_server(("127.0.0.1", 0))

    def run():
        c, _ = s.accept()
        with c:
            c.recv(4096)
            try:
                c.sendall(first)
                for piece in rest:
                    time.sleep(every)
                    c.sendall(piece)
            except OSError:
                pass
    threading.Thread(target=run, daemon=True).start()
    return s, "http://127.0.0.1:{}/".format(s.getsockname()[1])


@pytest.mark.parametrize("first, rest", [
    (b"HTTP/1.1 200 OK\r\n", [b"X-Slow: 1\r\n"] * 8 + [b"Content-Length: 2\r\n\r\nok"]),       # header by header
    (b"", [bytes([c]) for c in b"HTTP/1.1 200 OK\r\n"] + [b"Content-Length: 2\r\n\r\nok"]),   # the status line
])
def test_the_deadline_covers_the_status_line_and_headers(local_hosts, first, rest):
    s, url = trickle(first, rest, every=0.5)
    t = time.monotonic()
    try:
        with pytest.raises(TimeoutError):
            outbound.get(url, {}, deadline=2, timeout=3)
        assert time.monotonic() - t < 3
    finally:
        s.close()


def test_the_deadline_covers_a_chain_of_redirects(servers, local_hosts):
    def hop(to):
        def h(req):
            time.sleep(0.8)                 # each hop well within the socket timeout, the chain is not
            redirect(to)(req)
        return h
    routes = {"/end": answer(b"ok", "text/plain")}
    s, base = servers(routes)
    for i in range(5):
        routes["/{}".format(i)] = hop(base + ("/{}".format(i + 1) if i < 4 else "/end"))
    t = time.monotonic()
    with pytest.raises(TimeoutError):
        outbound.get(base + "/0", {}, deadline=2, timeout=3)
    assert time.monotonic() - t < 3
    assert "/end" not in s.seen and len(s.seen) <= 3


# ------------------------------------------------------- the fetch index

def test_two_stores_keep_each_others_index_entries(tmp_path):
    """The console and the hourly lists run each have a store of their own on the same folder."""
    media = str(tmp_path / "media")
    a, b = CoverStore(media), CoverStore(media)
    entry = {"local_path": "covers/aa/x.png", "sha256": "x"}
    a._index["https://image.tmdb.org/t/p/w780/a.jpg"] = entry
    a._save_index()
    b._index["https://image.tmdb.org/t/p/w780/b.jpg"] = entry
    b._save_index()
    with open(os.path.join(media, "cache", "fetch-index.json"), encoding="utf-8") as fh:
        assert sorted(json.load(fh)) == ["https://image.tmdb.org/t/p/w780/a.jpg", "https://image.tmdb.org/t/p/w780/b.jpg"]


def test_concurrent_index_writes_do_not_fail(tmp_path):
    media = str(tmp_path / "media")
    stores, errors = [CoverStore(media), CoverStore(media)], []

    def work(k):
        for i in range(150):
            stores[k]._index["https://image.tmdb.org/{}/{}.jpg".format(k, i)] = {"local_path": "covers/x"}
            try:
                stores[k]._save_index()
            except Exception as e:      # noqa: BLE001 - any failure is the finding
                errors.append(type(e).__name__)
    ts = [threading.Thread(target=work, args=(k,)) for k in (0, 1)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert errors == []
    with open(os.path.join(media, "cache", "fetch-index.json"), encoding="utf-8") as fh:
        assert len(json.load(fh)) == 300
    assert not [f for f in os.listdir(os.path.join(media, "cache")) if f.endswith(".tmp")]


def test_an_index_that_cannot_be_written_does_not_fail_the_download(tmp_path, servers, local_hosts):
    media = tmp_path / "media"
    media.mkdir()
    (media / "cache").write_text("not a folder")          # the index cannot be written
    _, base = servers({"/c.png": answer(PNG)})
    info = CoverStore(str(media), pause=0).fetch(base + "/c.png")
    assert info["width"] == 64 and os.path.exists(os.path.join(str(media), info["local_path"]))
