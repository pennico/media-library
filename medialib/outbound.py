"""Outbound HTTPS: metadata lookups (fill/service.py) and cover downloads (covers.py).

- https only, on the first request and on every redirect hop: no http://, no file://;
- cover downloads only from the providers' image hosts (the same four the console's CSP lets the page show),
  checked again on every redirect hop;
- one overall deadline per fetch, from the connect to the last byte: a watchdog shuts the fetch's sockets
  down when it passes (TLS handshake, status line and headers, every redirect hop, the body), so a server
  that sends a byte now and then cannot hold a lookup (and the page waiting on it) for minutes. Not covered:
  the name lookup, which is the system resolver's.

Errors are OSError subclasses (Refused, TimeoutError) or urllib's own, so callers that already turn
OSError into their own error keep doing so. Their text is generic: it is shown in the console.
"""
import http.client
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

SCHEMES = ("https",)
# Cover images: Apple (*.mzstatic.com), Open Library, Google Books, TMDB. A leading dot = any subdomain.
COVER_HOSTS = ("image.tmdb.org", "covers.openlibrary.org", ".mzstatic.com", "books.google.com")
# Open Library answers a cover URL with a redirect to its files at the Internet Archive.
COVER_REDIRECT_HOSTS = COVER_HOSTS + ("archive.org", ".archive.org")
CHUNK = 64 * 1024


class Refused(OSError):
    """An address (or a redirect) that is not fetched."""


def host_ok(host, hosts):
    host = (host or "").lower().rstrip(".")
    return any(host == h or (h.startswith(".") and host.endswith(h)) for h in hosts)


def check(url, hosts=None):
    """Refuse what is not https (or, with hosts, not one of those hosts)."""
    u = urllib.parse.urlsplit(str(url or ""))
    if u.scheme.lower() not in SCHEMES or not u.hostname:
        raise Refused("only https addresses are fetched")
    if hosts is not None and not host_ok(u.hostname, hosts):
        raise Refused("{} is not one of the image hosts covers come from".format(u.hostname))
    return u


class _Watchdog:
    """One fetch's deadline over every socket it opens: at the deadline they are shut down, which ends any
    read or write in progress (connect, TLS handshake, status line, headers, body), on every redirect hop."""

    def __init__(self, seconds):
        self.seconds, self.end, self.expired = seconds, time.monotonic() + seconds, False
        self._socks, self._lock = [], threading.Lock()
        self._timer = threading.Timer(seconds, self._fire)
        self._timer.daemon = True
        self._timer.start()

    def left(self):
        left = self.end - time.monotonic()
        if left <= 0 or self.expired:
            raise TimeoutError("no complete answer within {:g} s".format(self.seconds))
        return left

    def _fire(self):
        with self._lock:
            self.expired = True
            for s in self._socks:
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def stop(self):
        self._timer.cancel()
        with self._lock:
            for s in self._socks:
                s.close()
            self._socks = []

    def connect(self, address, timeout, source_address=None):
        """http.client's socket.create_connection, with each socket watched (a duplicate of it: TLS takes the
        original over) and each attempt given only the time left."""
        host, port = address
        err = None
        for af, kind, proto, _, addr in socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM):
            wait = min(timeout, self.left())
            sock = socket.socket(af, kind, proto)
            try:
                with self._lock:
                    if self.expired:
                        raise TimeoutError("no complete answer within {:g} s".format(self.seconds))
                    self._socks.append(sock.dup())
                sock.settimeout(wait)
                if source_address:
                    sock.bind(source_address)
                sock.connect(addr)
                return sock
            except OSError as e:
                sock.close()
                if self.expired:
                    raise
                err = e
        raise err or OSError("no address for {}".format(host))

    def connection(self, cls):
        def make(host, **kw):
            conn = cls(host, **kw)
            conn._create_connection = self.connect
            return conn
        return make


class _HTTPS(urllib.request.HTTPSHandler):
    def __init__(self, watch):
        super().__init__()
        self.watch = watch

    def https_open(self, req):
        return self.do_open(self.watch.connection(http.client.HTTPSConnection), req, context=self._context)


class _HTTP(urllib.request.HTTPHandler):
    def __init__(self, watch):
        super().__init__()
        self.watch = watch

    def http_open(self, req):
        return self.do_open(self.watch.connection(http.client.HTTPConnection), req)


class _Redirects(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def __init__(self, hosts, watch, timeout):
        self.hosts, self.watch, self.timeout = hosts, watch, timeout

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check(newurl, self.hosts)
        req.timeout = min(self.timeout, self.watch.left())      # the next hop gets what is left, at most
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener(redirect_hosts, watch, timeout):
    handlers = [urllib.request.ProxyHandler(), _HTTPS(watch), _Redirects(redirect_hosts, watch, timeout),
                urllib.request.HTTPDefaultErrorHandler(), urllib.request.HTTPErrorProcessor()]
    if "http" in SCHEMES:                       # tests against 127.0.0.1 only
        handlers.append(_HTTP(watch))
    opener = urllib.request.OpenerDirector()
    for h in handlers:
        opener.add_handler(h)
    return opener


def _socket_timeout(r, seconds):
    sock = getattr(getattr(getattr(r, "fp", None), "raw", None), "_sock", None)
    if sock is not None:
        sock.settimeout(max(seconds, 0.05))


def get(url, headers, deadline, timeout=10, max_bytes=5_000_000, hosts=None, redirect_hosts=None):
    """GET url -> the body (bytes; more than max_bytes stops the read, the caller tells it by its size).
    deadline: seconds for the whole fetch; timeout: for each socket wait.
    Raises Refused, TimeoutError, urllib.error.HTTPError / URLError, OSError, http.client.HTTPException."""
    check(url, hosts)
    if deadline <= 0:
        raise TimeoutError("no time left for this request")
    req = urllib.request.Request(url, headers=headers)
    watch = _Watchdog(deadline)
    opener = _opener(redirect_hosts if redirect_hosts is not None else hosts, watch, timeout)
    try:
        with opener.open(req, timeout=min(timeout, deadline)) as r:
            chunks, n = [], 0
            while True:
                _socket_timeout(r, min(timeout, watch.left()))
                b = r.read1(CHUNK)
                if not b:
                    break
                chunks.append(b)
                n += len(b)
                if n > max_bytes:
                    break
        watch.left()                # a shut-down socket can look like the end of the headers or the body
        return b"".join(chunks)
    except (OSError, http.client.HTTPException) as e:
        if watch.expired or time.monotonic() >= watch.end:
            raise TimeoutError("no complete answer within {:g} s".format(deadline)) from e
        raise
    finally:
        watch.stop()


ERRORS = (urllib.error.URLError, OSError, http.client.HTTPException)
