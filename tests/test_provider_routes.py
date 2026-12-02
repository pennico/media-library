"""The routes that ask the providers (look up, add, Fill missing, TMDB search and add), through the app's own
recorded-answers fetcher (MEDIALIB_HTTP_RECORDED, tests/recorded/: made-up books and a made-up film); and
the pool: a provider that hangs must not take the console's database connections with it (D15)."""
import contextlib
import dataclasses
import json
import os
import socket
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from medialib import lease
from medialib.fill import service
from medialib.fill import tmdb as tmdb_mod
from medialib.web import auth as auth_mod
from medialib.web import server

from test_add_epub import OWNER, PASSWORD, Client

RECORDED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recorded")


@pytest.fixture(scope="module")
def site(cfg, tmp_path_factory):
    tmp = tmp_path_factory.mktemp("providers")
    (tmp / "password").write_text(auth_mod.hash_password(PASSWORD) + "\n")
    (tmp / "tmdb.key").write_text("testkey\n")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    origin = "http://127.0.0.1:{}".format(port)
    cfg = dataclasses.replace(cfg, media_dir=str(tmp / "media"))
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("MEDIALIB_HTTP_RECORDED", RECORDED)
        mp.setenv("MEDIALIB_TMDB_KEY_FILE", str(tmp / "tmdb.key"))
        mp.setenv("MEDIALIB_GOOGLE_BOOKS_KEY_FILE", str(tmp / "no-google.key"))
        app = server.App(cfg, owner_login=OWNER, origin=origin, password_file=str(tmp / "password"),
                         passkeys_file=str(tmp / "pk.json"), state_dir=str(tmp / "state"), cookie_secure=False)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), server.make_handler(app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield {"origin": origin, "app": app}
    httpd.shutdown()
    app.close()


@pytest.fixture(scope="module")
def owner(site):
    c = Client(site)
    assert c.json("POST", "api/unlock", {"password": PASSWORD})[0] == 200
    return c


# ------------------------------------------------------------ recorded answers

def test_lookup_then_add_a_book(owner):
    s, r = owner.json("POST", "api/lookup", {"title": "Lantern Harbour", "author": "Ivo Testwriter"})
    assert s == 200 and r["failed"] == []
    first = r["candidates"][0]
    assert first["title"] == "Lantern Harbour" and first["authors"] == ["Ivo Testwriter"]
    assert {c["provider"] for c in r["candidates"]} == {"apple", "openlibrary"}
    s, added = owner.json("POST", "api/add", {"token": r["token"], "index": first["index"], "status": "planned"})
    assert s == 200 and added["existing"] is False
    s, d = owner.json("GET", "api/items/" + added["id"])
    assert d["title"] == "Lantern Harbour" and d["authorsList"][0]["name"] == "Ivo Testwriter"
    s, again = owner.json("POST", "api/add", {"token": r["token"], "index": first["index"]})
    assert again == {"id": added["id"], "existing": True}


def test_a_source_that_does_not_answer_is_named(owner):
    s, r = owner.json("POST", "api/lookup", {"title": "Quiet Orchard", "author": "Ivo Testwriter"})
    assert s == 200 and r["candidates"] == [] and r["failed"] == ["openlibrary"]
    s, r = owner.json("POST", "api/lookup", {"title": "Lantern Harbour", "author": "Ivo Testwriter"})
    assert r["failed"] == []
    assert owner.json("POST", "api/lookup", {"isbn": "12345"})[0] == 400


def test_fill_missing_from_recorded_answers(owner):
    s, added = owner.json("POST", "api/add-manual", {"title": "Salt Meridian", "authors": "Ivo Testwriter",
                                                     "isbn": "9780999990513", "status": "planned"})
    assert s == 200
    s, r = owner.json("POST", "api/items/{}/fill".format(added["id"]))
    assert s == 200 and r["matched"]["provider"] == "apple" and "series_error" not in r
    assert {c["field"] for c in r["changes"]} >= {"published", "description"}
    assert r["item"]["edition"]["published"].startswith("2018")


def test_tmdb_search_add_and_fill(owner):
    s, r = owner.json("POST", "api/tmdb/search", {"kind": "movie", "query": "The Paper Lighthouse"})
    assert s == 200 and [c["tmdb"] for c in r["candidates"]] == [987650001]
    s, added = owner.json("POST", "api/tmdb/add", {"kind": "movie", "tmdb": 987650001, "status": "completed"})
    assert s == 200 and added["existing"] is False
    s, d = owner.json("GET", "api/items/" + added["id"])
    assert d["title"] == "The Paper Lighthouse" and d["status"] == "completed"
    s, r = owner.json("POST", "api/items/{}/fill".format(added["id"]))
    assert s == 200 and r["item"]["id"] == added["id"]
    assert owner.json("POST", "api/tmdb/add", {"kind": "movie", "tmdb": 987650001})[1]["existing"] is True
    assert owner.json("POST", "api/tmdb/search", {"kind": "book", "query": "x"})[0] == 400


# ---------------------------------------------------- the pool and a hung source

@contextlib.contextmanager
def hanging_sources(app, n):
    """Every provider request waits (as on a silent network) until the block ends."""
    gate, entered = threading.Event(), threading.Semaphore(0)

    def hang(url):
        entered.release()
        gate.wait(60)
        raise service.FillError("no answer")
    fill, tmdb = app.fill, app.tmdb
    app.fill, app.tmdb = service.Fill(app.store, hang), tmdb_mod.Tmdb(hang, "testkey")
    try:
        yield lambda: all(entered.acquire(timeout=15) for _ in range(n))
    finally:
        gate.set()
        app.fill, app.tmdb = fill, tmdb


def get(site, path, timeout=8):
    t = time.monotonic()
    try:
        with urllib.request.urlopen(site["origin"] + "/" + path, timeout=timeout) as r:
            return r.status, time.monotonic() - t
    except urllib.error.HTTPError as e:
        return e.code, time.monotonic() - t
    except OSError as e:            # the socket timed out: the page would still be waiting
        return type(e).__name__, time.monotonic() - t


@pytest.mark.parametrize("route", ["lookup", "fill", "fill-movie", "tmdb-search", "tmdb-add", "series"])
def test_hung_sources_leave_the_database_to_the_rest(site, owner, route):
    app = site["app"]
    s, book = owner.json("POST", "api/add-manual", {"title": "Hollow Signal " + route, "authors": "Ivo Testwriter",
                                                    "isbn": "9780999990520", "status": "planned"})
    assert s == 200
    film = owner.json("POST", "api/tmdb/add", {"kind": "movie", "tmdb": 987650001})[1]["id"]     # recorded answers
    call = {"lookup": ("api/lookup", {"title": "Anything", "author": "Someone"}),
            "fill": ("api/items/{}/fill".format(book["id"]), {}),
            "fill-movie": ("api/items/{}/fill".format(film), {}),
            "tmdb-search": ("api/tmdb/search", {"kind": "movie", "query": "Anything"}),
            "tmdb-add": ("api/tmdb/add", {"kind": "movie", "tmdb": 987650999}),
            "series": ("api/series/suggest", {"items": [book["id"]]})}[route]
    n = app.pool.max_size                   # as many hung requests as the pool has connections
    with hanging_sources(app, n) as all_waiting:
        threads = [threading.Thread(target=owner.call, args=("POST",) + call) for _ in range(n)]
        for t in threads:
            t.start()
        assert all_waiting()
        app.lib_cache = None
        assert get(site, "api/library")[0] == 200
        assert get(site, "healthz")[0] == 200
        assert get(site, "api/items/" + book["id"])[0] == 200
    for t in threads:
        t.join(30)


def test_healthz_tells_busy_from_down(site):
    app = site["app"]
    held = [app.pool.getconn() for _ in range(app.pool.max_size)]
    try:
        t = time.monotonic()
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(site["origin"] + "/healthz", timeout=8)
        assert time.monotonic() - t < 4                  # within the image's 4-second probe
        assert e.value.code == 503 and json.loads(e.value.read())["error"] == "busy"
    finally:
        for c in held:
            app.pool.putconn(c)
    assert get(site, "healthz")[0] == 200


def test_a_lease_takes_a_connection_only_while_used(site):
    pool = site["app"].pool
    with lease.Lease(pool) as conn:
        assert not conn.holding
        assert conn.execute("SELECT 1 AS x").fetchone()["x"] == 1
        assert conn.holding
        lease.release(conn)
        assert not conn.holding
        with conn.transaction():
            conn.execute("SELECT 1")
            with pytest.raises(RuntimeError):
                lease.release(conn)            # never in the middle of a transaction
        assert conn.holding
    assert not conn.holding
