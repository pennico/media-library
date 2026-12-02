"""Outbound HTTPS: metadata lookups (fill/service.py) and cover downloads (covers.py).

- https only, on the first request and on every redirect hop: no http://, no file://;
- cover downloads only from the providers' image hosts (the same four the console's CSP lets the page show),
  checked again on every redirect hop;
- one overall deadline per fetch: the body is read in pieces with a time check, so a server that sends a
  byte now and then cannot hold a lookup (and the page waiting on it) for minutes.

Errors are OSError subclasses (Refused, TimeoutError) or urllib's own, so callers that already turn
OSError into their own error keep doing so. Their text is generic: it is shown in the console.
"""
import http.client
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


class _Redirects(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def __init__(self, hosts):
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check(newurl, self.hosts)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener(redirect_hosts):
    handlers = [urllib.request.ProxyHandler(), urllib.request.HTTPSHandler(), _Redirects(redirect_hosts),
                urllib.request.HTTPDefaultErrorHandler(), urllib.request.HTTPErrorProcessor()]
    if "http" in SCHEMES:                       # tests against 127.0.0.1 only
        handlers.append(urllib.request.HTTPHandler())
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
    end = time.monotonic() + deadline
    if deadline <= 0:
        raise TimeoutError("no time left for this request")
    req = urllib.request.Request(url, headers=headers)
    with _opener(redirect_hosts if redirect_hosts is not None else hosts).open(req, timeout=min(timeout, deadline)) as r:
        chunks, n = [], 0
        while True:
            left = end - time.monotonic()
            if left <= 0:
                raise TimeoutError("no complete answer within {:g} s".format(deadline))
            _socket_timeout(r, min(timeout, left))
            b = r.read1(CHUNK)
            if not b:
                break
            chunks.append(b)
            n += len(b)
            if n > max_bytes:
                break
        return b"".join(chunks)


ERRORS = (urllib.error.URLError, OSError, http.client.HTTPException)
