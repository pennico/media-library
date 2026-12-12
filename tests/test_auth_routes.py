"""The console's own login rules over HTTP: book files and the reader page need the owner's Tailscale login, Lock
ends the whole unlock (renewed copies too, across a restart), the unlock / renew / lock / session routes, the
password lockout's message, the console CSP's script hashes, and the reading-app lockout (including the one
unauthenticated POST, /kosync/users/create). The server runs for real on a free local port, like test_web.py."""
import base64
import dataclasses
import hashlib
import http.client
import json
import os
import socket
import threading
import uuid
import zipfile
from html.parser import HTMLParser

import pytest

from conftest import add_entry, new_book, tx
from medialib import db, files
from medialib.web import auth as auth_mod
from medialib.web import reader as reader_mod
from medialib.web import server, writes

OWNER = "owner@example.test"
PASSWORD = "correct horse battery staple"
USER = "reader"
READER_PW = "wxyz-abcd-efgh-ijkl-mnop"
KEY = hashlib.md5(READER_PW.encode()).hexdigest()


@pytest.fixture(scope="module")
def site(cfg, tmp_path_factory):
    tmp = tmp_path_factory.mktemp("authroutes")
    (tmp / "password").write_text(auth_mod.hash_password(PASSWORD) + "\n")
    (tmp / "reader.pw").write_text(READER_PW + "\n")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    origin = "http://127.0.0.1:{}".format(port)
    cfg = dataclasses.replace(cfg, media_dir=str(tmp / "media"))
    app = server.App(cfg, owner_login=OWNER, origin=origin, password_file=str(tmp / "password"),
                     passkeys_file=str(tmp / "passkeys.json"), state_dir=str(tmp / "state"), cookie_secure=False,
                     reader_user=USER, reader_password_file=str(tmp / "reader.pw"))
    httpd = server.Server(("127.0.0.1", port), server.make_handler(app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    with db.connect(cfg) as conn:
        with tx(conn, source="yamtrack", client="test"):
            item, ed = new_book(conn, "Gatetest " + uuid.uuid4().hex[:6])
            add_entry(conn, item, "planned")
        pid = str(conn.execute("SELECT public_id FROM catalog.media_item WHERE id = %s", (item,)).fetchone()["public_id"])
        epub = tmp / "book.epub"
        with zipfile.ZipFile(epub, "w") as z:
            z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
            z.writestr("META-INF/container.xml", "<container/>")
            z.writestr("OEBPS/text.html", "<p>made-up text</p>")
        writes.attach_file(conn, OWNER, pid, str(epub), files.sha256_file(epub), cfg.media_dir)
        fid = str(conn.execute("SELECT public_id FROM catalog.edition_file WHERE edition_id = %s", (ed,))
                  .fetchone()["public_id"])
    yield {"port": port, "origin": origin, "app": app, "item": pid, "file": fid, "tmp": tmp}
    httpd.shutdown()
    app.close()


@pytest.fixture
def fresh(site):
    """A console with no failed tries and no unlocks yet (the module's server, new Auth and Reader objects)."""
    app, tmp = site["app"], site["tmp"]
    app.auth = auth_mod.Auth(OWNER, site["origin"], str(tmp / "password"), str(tmp / "passkeys.json"),
                             str(tmp / "state"))
    app.reader = reader_mod.Reader(USER, str(tmp / "reader.pw"))
    yield site
    app.auth = auth_mod.Auth(OWNER, site["origin"], str(tmp / "password"), str(tmp / "passkeys.json"),
                             str(tmp / "state"))
    app.reader = reader_mod.Reader(USER, str(tmp / "reader.pw"))


def call(site, method, path, body=None, login=OWNER, cookie=None, raw=None, console=True, **headers):
    """One request on its own connection: (status, JSON or bytes, response headers)."""
    h = {"Content-Type": "application/json"}
    if login:
        h["Tailscale-User-Login"] = login
    if console:
        h.update({"X-Console-Action": "1", "Origin": site["origin"]})
    if cookie:
        h["Cookie"] = "console_unlock=" + cookie
    h.update({k.replace("_", "-"): v for k, v in headers.items()})
    h = {k: v for k, v in h.items() if v is not None}
    data = raw if raw is not None else (json.dumps(body or {}).encode() if method in ("POST", "PATCH", "PUT") else None)
    c = http.client.HTTPConnection("127.0.0.1", site["port"], timeout=20)
    try:
        c.request(method, "/" + path, body=data, headers=h)
        r = c.getresponse()
        payload = r.read()
        try:
            payload = json.loads(payload) if r.getheader("Content-Type", "").startswith("application/json") else payload
        except ValueError:
            pass
        return r.status, payload, r.headers
    finally:
        c.close()


def set_cookie(headers):
    """The unlock value a response sets ('' when it clears it, None when it sends none)."""
    v = headers.get("Set-Cookie")
    return None if v is None else v.split(";")[0].split("=", 1)[1]


def unlock(site):
    s, r, h = call(site, "POST", "api/unlock", {"password": PASSWORD})
    assert s == 200, r
    return set_cookie(h), r["expiresAt"]


def later(monkeypatch, seconds):
    real = auth_mod.time.time
    monkeypatch.setattr(auth_mod.time, "time", lambda: real() + seconds)


# ------------------------------------------------------- book files and the reader

def test_book_files_and_the_reader_need_the_owners_login(site):
    f = "api/files/" + site["file"]
    for login in (None, "someone@else.test"):
        assert call(site, "GET", f, login=login)[0] == 403
        assert call(site, "HEAD", f, login=login)[0] == 403
        assert call(site, "GET", "read?file=" + site["file"], login=login)[0] == 403
        assert call(site, "GET", "api/library", login=login)[0] == 200              # the catalog stays open (D20)
    s, data, h = call(site, "GET", f)                                               # no unlock needed
    assert s == 200 and data[:2] == b"PK" and "attachment" in h["Content-Disposition"]
    s, page, _ = call(site, "GET", "read?file=" + site["file"])
    assert s == 200 and b"reader.js" in page
    basic = "Basic " + base64.b64encode("{}:{}".format(USER, READER_PW).encode()).decode()
    s, data, _ = call(site, "GET", "opds/files/" + site["file"], console=False, Authorization=basic)
    assert s == 200 and data[:2] == b"PK"                                           # reading apps: through OPDS


# ------------------------------------------------------- unlock, renew, lock, session

def test_session_route(fresh):
    site = fresh
    s, r, h = call(site, "GET", "api/session")
    assert s == 200 and r["owner"] is True and r["login"] == OWNER and r["unlockedUntil"] is None
    assert r["password"] is True and r["passkeys"] == {"available": False, "count": 0}
    assert call(site, "GET", "api/session", login="someone@else.test")[1]["owner"] is False
    token, until = unlock(site)
    s, r, h = call(site, "GET", "api/session", cookie=token)
    assert r["unlockedUntil"] == until and "Set-Cookie" not in h
    assert call(site, "GET", "api/session", cookie=token, login="someone@else.test")[1]["unlockedUntil"] is None
    assert call(site, "GET", "api/session", cookie=token[:-2] + "xx")[1]["unlockedUntil"] is None


def test_renew_route(fresh, monkeypatch):
    site = fresh
    assert call(site, "POST", "api/unlock/renew")[0] == 401
    assert call(site, "POST", "api/unlock/renew", cookie="v1.1.2.abc.def")[0] == 401
    token, until = unlock(site)
    s, r, h = call(site, "POST", "api/unlock/renew", cookie=token)
    assert s == 200 and r["expiresAt"] == until and set_cookie(h) is None           # at most once a minute
    later(monkeypatch, 120)
    s, r, h = call(site, "POST", "api/unlock/renew", cookie=token)
    fresh_token = set_cookie(h)
    assert s == 200 and r["expiresAt"] > until and fresh_token and fresh_token != token
    assert call(site, "GET", "api/session", cookie=fresh_token)[1]["unlockedUntil"] == r["expiresAt"]


def test_lock_route_clears_the_cookie(fresh):
    site = fresh
    s, r, h = call(site, "POST", "api/lock")
    assert s == 200 and set_cookie(h) == "" and "Max-Age=0" in h["Set-Cookie"]
    token, _ = unlock(site)
    assert call(site, "PATCH", "api/items/" + site["item"], {"entry": {"rating": 5}}, cookie=token)[0] == 200
    assert call(site, "POST", "api/lock", cookie=token)[0] == 200
    assert call(site, "PATCH", "api/items/" + site["item"], {"entry": {"rating": 6}}, cookie=token)[0] == 401


def test_lock_ends_every_copy_of_the_unlock_and_survives_a_restart(fresh, monkeypatch):
    site = fresh
    old, _ = unlock(site)
    later(monkeypatch, 120)
    s, _, h = call(site, "POST", "api/unlock/renew", cookie=old)
    new = set_cookie(h)
    assert s == 200 and new and new != old
    other = unlock(site)[0]                                     # another device's unlock is not this one
    assert call(site, "POST", "api/lock", cookie=new)[0] == 200
    for value in (old, new):
        assert call(site, "GET", "api/session", cookie=value)[1]["unlockedUntil"] is None
        assert call(site, "POST", "api/unlock/renew", cookie=value)[0] == 401
        assert call(site, "PATCH", "api/items/" + site["item"], {"entry": {"rating": 7}}, cookie=value)[0] == 401
    assert call(site, "GET", "api/session", cookie=other)[1]["unlockedUntil"] is not None
    tmp = site["tmp"]
    again = auth_mod.Auth(OWNER, site["origin"], str(tmp / "password"), None, str(tmp / "state"))   # a restart
    assert again.session_until(old) is None and again.session_until(new) is None
    assert again.session_until(other) is not None


# ------------------------------------------------------- the password lockout's message

def test_lockout_says_how_long_and_mentions_passkeys_only_when_there_are_some(fresh, monkeypatch):
    site = fresh
    msgs = [call(site, "POST", "api/unlock", {"password": "wrong"}) for _ in range(auth_mod.MAX_FAILS)]
    assert [m[0] for m in msgs] == [401] * auth_mod.MAX_FAILS
    assert msgs[0][1]["error"] == "Wrong password." and msgs[1][1]["error"] == "Wrong password."
    assert msgs[2][1]["error"] == "Wrong password (2 tries left)." and msgs[3][1]["error"] == "Wrong password (1 try left)."
    assert "Try again in 10 min" in msgs[4][1]["error"]
    s, r, _ = call(site, "POST", "api/unlock", {"password": PASSWORD})
    assert s == 429 and r["error"] == "Too many wrong passwords. Try again in 10 min." and 590 <= r["retryAfter"] <= 600
    later(monkeypatch, 270)
    s, r, _ = call(site, "POST", "api/unlock", {"password": PASSWORD})
    assert s == 429 and "Try again in 6 min." in r["error"] and "Touch ID" not in r["error"]
    (site["tmp"] / "passkeys.json").write_text(json.dumps([{"id": "made-up", "x": "1", "y": "2"}]))
    try:
        s, r, _ = call(site, "POST", "api/unlock", {"password": PASSWORD})
        assert s == 429 and r["error"].endswith("Try again in 6 min, or use Touch ID / Face ID.")
    finally:
        os.remove(site["tmp"] / "passkeys.json")


# ------------------------------------------------------- the login trail (stderr)

def auth_lines(capsys):
    return [line.split(" ", 1)[1] for line in capsys.readouterr().err.splitlines() if " auth " in line]


def test_unlock_and_lock_write_one_line_each_without_the_password(fresh, capsys):
    site = fresh
    capsys.readouterr()
    assert call(site, "POST", "api/unlock", {"password": "wrong guess"})[0] == 401
    token, _ = unlock(site)
    assert call(site, "POST", "api/lock", cookie=token)[0] == 200
    assert call(site, "POST", "api/lock")[0] == 200                                 # nothing to lock
    out = auth_lines(capsys)
    assert out == ["auth unlock fail login={} peer=127.0.0.1 fails=1".format(OWNER),
                   "auth unlock ok login={} peer=127.0.0.1 via=password".format(OWNER),
                   "auth lock ok login={} peer=127.0.0.1".format(OWNER),
                   "auth lock no-unlock login={} peer=127.0.0.1".format(OWNER)]
    text = "\n".join(out)
    assert "wrong guess" not in text and PASSWORD not in text and token not in text


def test_a_locked_out_unlock_and_refused_callers_are_logged(fresh, capsys):
    site = fresh
    for _ in range(auth_mod.MAX_FAILS):
        call(site, "POST", "api/unlock", {"password": "wrong"})
    capsys.readouterr()
    assert call(site, "POST", "api/unlock", {"password": PASSWORD})[0] == 429
    assert call(site, "POST", "api/unlock", {"password": PASSWORD}, login="someone@else.test")[0] == 403
    assert call(site, "POST", "api/passkey/login", {}, login=None)[0] == 403
    assert call(site, "POST", "api/lock", Origin="https://elsewhere.example")[0] == 403
    assert call(site, "POST", "api/unlock", {"password": PASSWORD}, X_Console_Action=None)[0] == 403
    assert call(site, "PATCH", "api/items/" + site["item"], {"entry": {"rating": 1}}, login=None)[0] == 403
    assert auth_lines(capsys) == [
        "auth unlock refused login={} peer=127.0.0.1 why=locked-out".format(OWNER),
        "auth unlock refused login=someone@else.test peer=127.0.0.1 why=not-owner",
        "auth passkey refused login=- peer=127.0.0.1 why=not-owner",
        "auth lock refused login={} peer=127.0.0.1 why=cross-origin".format(OWNER),
        "auth unlock refused login={} peer=127.0.0.1 why=no-action-header".format(OWNER)]   # not other writes


def test_a_password_that_cannot_be_encoded_is_a_logged_wrong_one(fresh, capsys):
    site = fresh
    capsys.readouterr()
    s, r, _ = call(site, "POST", "api/unlock", raw=b'{"password": "\\ud800"}')       # a lone surrogate
    assert s == 401 and r["error"] == "Wrong password."
    assert auth_lines(capsys) == ["auth unlock fail login={} peer=127.0.0.1 fails=1".format(OWNER)]


def test_a_forged_header_cannot_add_a_line_or_a_field(fresh, capsys):
    site = fresh
    capsys.readouterr()
    call(site, "POST", "api/unlock", {"password": "wrong"}, login="x via=password ok")
    out = auth_lines(capsys)
    assert out == ["auth unlock refused login=x?via=password?ok peer=127.0.0.1 why=not-owner"]
    assert server.log_field("a\nb\r c\x00" + "z" * 100) == "a?b??c?" + "z" * 73
    assert server.log_field("") == "-" and server.log_field(None) == "-"


# ------------------------------------------------------- console CSP

class Scripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inline, self._in = [], None

    def handle_starttag(self, tag, attrs):
        if tag == "script" and "src" not in dict(attrs):
            self._in = []

    def handle_data(self, data):
        if self._in is not None:
            self._in.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._in is not None:
            self.inline.append("".join(self._in))
            self._in = None


def test_console_csp_allows_its_inline_scripts_by_hash_only(site):
    s, page, h = call(site, "GET", "", console=False)
    csp = h["Content-Security-Policy"]
    script_src = csp.split("script-src", 1)[1].split(";")[0]
    assert s == 200 and "unsafe-inline" not in script_src and "'unsafe-inline'" in csp.split("style-src", 1)[1].split(";")[0]
    p = Scripts()
    p.feed(page.decode("utf-8"))
    assert p.inline                                       # the page has inline scripts, and each is allowed
    for text in p.inline:
        digest = base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode()
        assert "'sha256-{}'".format(digest) in script_src.split()
    assert len([x for x in script_src.split() if x.startswith("'sha256-")]) == len(p.inline)
    s, _, h = call(site, "GET", "api/library", console=False)
    assert "unsafe-inline" not in h["Content-Security-Policy"].split("script-src", 1)[1].split(";")[0]


def test_page_csp_hashes_every_inline_script_and_skips_src():
    html = b"<script>a()</script><script src='x.js'></script><SCRIPT type=module>\r\nb()</SCRIPT >"
    want = [base64.b64encode(hashlib.sha256(t).digest()).decode() for t in (b"a()", b"\nb()")]
    src = server.page_csp(html).split("script-src", 1)[1].split(";")[0].split()
    assert src == ["'self'"] + ["'sha256-{}'".format(w) for w in want]


# ------------------------------------------------------- reading apps

def kosync(site, path, user=USER, key=KEY, method="GET", body=None, **headers):
    return call(site, method, path, body, console=False, x_auth_user=user, x_auth_key=key, Origin="tauri://localhost",
                Accept="application/vnd.koreader.v1+json", **headers)


def test_reading_apps_lock_after_twenty_wrong_logins(fresh):
    site = fresh
    for _ in range(reader_mod.MAX_FAILS):
        assert kosync(site, "kosync/users/auth", key="0" * 32)[0] == 401
    s, r, _ = kosync(site, "kosync/users/auth", key="0" * 32)
    assert s == 429 and "Too many failed logins" in r["message"]
    assert kosync(site, "kosync/users/auth")[0] == 429                    # the right login too, until the window ends
    basic = "Basic " + base64.b64encode("{}:{}".format(USER, READER_PW).encode()).decode()
    assert call(site, "GET", "opds", console=False, Authorization=basic)[0] == 429


def test_register_needs_a_json_body_and_only_the_configured_name_counts(fresh):
    site = fresh
    form = {"username": "x", "password": "y"}
    for ctype in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x", None):
        for _ in range(reader_mod.MAX_FAILS + 1):     # what a cross-site form or no-cors fetch can send
            s, _, _ = call(site, "POST", "kosync/users/create", raw=json.dumps(form).encode(), console=False,
                           Origin="https://elsewhere.example", Content_Type=ctype)
            assert s == 415
    for _ in range(reader_mod.MAX_FAILS + 1):          # another user name: refused, never counted
        assert call(site, "POST", "kosync/users/create", {"username": "newuser", "password": KEY}, console=False)[0] == 402
    assert kosync(site, "kosync/users/auth")[0] == 200
    s, r, _ = call(site, "POST", "kosync/users/create", {"username": USER, "password": KEY}, console=False,
                   Origin="tauri://localhost", Content_Type="application/json; charset=utf-8")
    assert s == 201 and r["username"] == USER                               # Readest's first use
    for _ in range(reader_mod.MAX_FAILS):              # the configured name with a wrong key counts
        assert call(site, "POST", "kosync/users/create", {"username": USER, "password": "0" * 32}, console=False)[0] == 402
    assert kosync(site, "kosync/users/auth")[0] == 429
