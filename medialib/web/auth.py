"""Unlock: the agent console's password and passkeys, reused read-only (D27).

Ported from agent-console (console/agent-console.py, MIT, same owner): scrypt
password check, WebAuthn ES256 passkey login (origin, single-use challenge,
relying-party hash, user verification, signature, counter), 30-minute
in-memory sessions. Five wrong passwords in ten minutes lock the password
for ten minutes; a passkey still unlocks and its refusals do not count
(owner 2026-11-08, the same in the agent and finance consoles). A try is
reserved before the slow scrypt check (begin_try / end_try), so parallel
wrong passwords cannot get past five checks.

Differences: the password hash and the passkey list belong to the agent
console and are only read here (adding or removing passkeys happens there);
the signature counters this console has seen are kept in its own state file,
so a counter can never go backwards across both consoles' views.
"""
import base64
import errno
import fcntl
import hashlib
import hmac
import json
import math
import os
import secrets
import stat
import sys
import tempfile
import threading
import time

SESSION_S = 1800
FAIL_WINDOW_S = 600
MAX_FAILS = 5

# One unlock for the consoles on this host (owner 2026-11-08): see Auth.start_session.
MAX_UNLOCK_S = 12 * 3600                 # an unlock in use lasts at most this long, then Touch ID or the password again
UNLOCK_CONTEXT = b"console-unlock-v1"
SHARED_CONTEXT = b"console-unlock-v2"      # the key with the shared key file: HMAC(key file, this + password file)
UNLOCK_COOKIE, UNLOCK_COOKIE_DEV = "__Host-console_unlock", "console_unlock"
FAMILY_LEN = 16                          # the nonce's first characters: the unlock it belongs to, kept across renewals
# Every console can write the shared unlock folder, so its files are opened without following a symbolic link and only
# as regular files, and ended-unlocks.json is read up to ENDED_MAX_BYTES: a bigger file, a link or anything but a
# regular file there means every unlock counts as ended (fail closed) until it is removed. A Lock keeps the newest
# ENDED_MAX_ENTRIES families (512 entries of at most 16 characters stay under 30 KiB).
ENDED_MAX_BYTES = 64 * 1024
ENDED_MAX_ENTRIES = 512
KEY_MAX_BYTES = 4096


def b64u(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64u(text):
    text = str(text)
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def cbor(data, i=0):
    """Minimal CBOR decoder for WebAuthn: returns (value, next index)."""
    ib = data[i]
    major, info = ib >> 5, ib & 31
    i += 1
    if info < 24:
        n = info
    elif info in (24, 25, 26, 27):
        size = 1 << (info - 24)
        n = int.from_bytes(data[i:i + size], "big")
        i += size
    else:
        raise ValueError("indefinite CBOR not supported")
    if major == 0:
        return n, i
    if major == 1:
        return -1 - n, i
    if major == 2:
        return data[i:i + n], i + n
    if major == 3:
        return data[i:i + n].decode(), i + n
    if major == 4:
        out = []
        for _ in range(n):
            v, i = cbor(data, i)
            out.append(v)
        return out, i
    if major == 5:
        out = {}
        for _ in range(n):
            k, i = cbor(data, i)
            v, i = cbor(data, i)
            out[k] = v
        return out, i
    if major == 7:
        return {20: False, 21: True, 22: None}.get(info), i
    raise ValueError("unsupported CBOR type")


def hash_password(pw):
    """Same format as agent-console's `passwd` (tests and the dev setup)."""
    salt = secrets.token_bytes(16)
    n, r, p = 2 ** 15, 8, 1
    h = hashlib.scrypt(pw.encode(), salt=salt, n=n, r=r, p=p, maxmem=64 * 1024 * 1024, dklen=32)
    return "scrypt${}${}${}${}${}".format(n, r, p, salt.hex(), h.hex())


def open_regular(path, flags, mode=0o600):
    """os.open for the shared unlock folder: refuses a symbolic link as the last part (ELOOP) and anything that is not
    a regular file (a FIFO neither blocks the open nor passes)."""
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, mode)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "not a regular file", path)
    except BaseException:
        os.close(fd)
        raise
    return fd


def shared_key(path):
    """The consoles' shared random unlock key: read, or made by the first console that needs it (written aside and
    linked into place, so two consoles starting at once agree on one key). None when it cannot be had (also a link
    or anything but a regular file of 32 to KEY_MAX_BYTES bytes)."""
    for _ in range(2):
        try:
            with os.fdopen(open_regular(path, os.O_RDONLY), "rb") as fh:
                key = fh.read(KEY_MAX_BYTES + 1)
            return key if 32 <= len(key) <= KEY_MAX_BYTES else None
        except FileNotFoundError:
            pass
        except OSError:
            return None
        try:
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".key-")
        except OSError:
            return None
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(secrets.token_bytes(32))
                fh.flush()
                os.fsync(fh.fileno())
            try:
                os.link(tmp, path)
            except FileExistsError:
                pass
            except OSError:
                return None
        finally:
            os.unlink(tmp)
    return None


class AllEnded(dict):
    """ended-unlocks.json is too big, a link or not a regular file: every unlock family counts as ended."""

    def __contains__(self, family):
        return True


def read_ended(path):
    """The families in ended-unlocks.json: {} when it is missing or not JSON, AllEnded() when it is unusable."""
    try:
        with os.fdopen(open_regular(path, os.O_RDONLY), "rb") as fh:
            raw = fh.read(ENDED_MAX_BYTES + 1)
    except FileNotFoundError:
        return {}
    except OSError:
        return AllEnded()
    if len(raw) > ENDED_MAX_BYTES:
        return AllEnded()
    try:
        data = json.loads(raw.decode("utf-8"))
        return {str(k): float(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except OverflowError:                # a number too big for a float: written by something else
        return AllEnded()
    except (ValueError, TypeError, AttributeError, RecursionError):
        return {}


def lock_exclusive(fh, wait_s=2.0):
    """flock LOCK_EX on the folder's lock file, but give up after wait_s: a console that holds it for ever must not
    hang a Lock in the others (OSError, which the Lock reports)."""
    end = time.monotonic() + wait_s
    while True:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() >= end:
                raise OSError(errno.EWOULDBLOCK, "the shared unlock folder's lock is held too long") from None
            time.sleep(0.05)


def keep_ended(data, now):
    """What a Lock writes back: the families still running, of a plausible length, the newest ENDED_MAX_ENTRIES."""
    live = [(k, v) for k, v in data.items() if 0 < len(k) <= FAMILY_LEN and math.isfinite(v)
            and now < v <= now + MAX_UNLOCK_S + 60]
    live.sort(key=lambda kv: kv[1], reverse=True)
    return dict(live[:ENDED_MAX_ENTRIES])


class Auth:
    def __init__(self, owner_login, origin, password_file, passkeys_file, state_dir, session_s=SESSION_S,
                 unlock_dir=None):
        self.owner_login = owner_login or ""
        self.origin = origin or ""
        self.rp_id = self.origin.split("://", 1)[-1].split(":")[0].split("/")[0]
        self.password_file = password_file
        self.passkeys_file = passkeys_file
        self.counters_file = os.path.join(state_dir, "passkey-counters.json") if state_dir else None
        # the consoles' shared unlock folder (MEDIALIB_UNLOCK_DIR): its random key and the unlocks ended by Lock in any
        # console; without it, the key comes from the password file alone and ended unlocks stay in the state folder
        self.unlock_dir = unlock_dir or None
        self.key_file = os.path.join(unlock_dir, "key") if unlock_dir else None
        folder = unlock_dir or state_dir
        # unlocks ended by Lock, until their 12-hour cap: shared with every console process using this folder
        self.ended_file = os.path.join(folder, "ended-unlocks.json") if folder else None
        self._ended_seen = (None, {})            # (file stat, its contents) last read
        self.session_s = session_s
        self._ended = {}                         # unlock families locked here, until their cap (also without a state folder)
        self._fallback = secrets.token_bytes(32)   # no password file: an unlock only this process knows
        self._challenges = {}
        self._fails = []
        self._inflight = 0                       # password tries being checked now
        self._lock = threading.Lock()

    # ------------------------------------------------------------ owner

    def is_owner(self, login):
        return bool(self.owner_login) and hmac.compare_digest(login or "", self.owner_login)

    # --------------------------------------------------------- sessions

    # One unlock for the consoles on this host (owner 2026-11-08, "consolidate the unlock: easier while secure"). The
    # session is a signed cookie, not an entry in this process's memory: every console that reads the same password
    # file accepts it, and cookies belong to the host, not the port, so unlocking the finance console unlocks
    # media-library too (agent-console sets it as well when you unlock there, but accepts only its own unlock: it runs
    # host actions). It locks after `session_s` without use and at the latest MAX_UNLOCK_S after Touch ID or the
    # password; a restart no longer locks it; a new password ends every unlock (the key comes from the password file).
    # Value: v1.<unlocked at>.<until>.<nonce>.<mac>, mac = HMAC-SHA256(HMAC-SHA256(password file, UNLOCK_CONTEXT), the rest).
    # The nonce's first FAMILY_LEN characters name the unlock and stay the same when it is renewed; Lock ends that
    # family (every copy of the cookie, renewed or not) in the state folder, so a restart or another console process
    # reading the same folder refuses it too, until the family's 12-hour cap. With the consoles' shared unlock folder
    # (MEDIALIB_UNLOCK_DIR) the key is HMAC(the folder's random key file, SHARED_CONTEXT + password file) and the ended
    # families are kept there, so a Lock in any console on this host (agent-console, the finance console, this one)
    # ends the unlock in all of them; a new password or a new key file ends every unlock.

    def _key(self):
        try:
            with open(self.password_file, "rb") as fh:
                raw = fh.read().strip()
        except (OSError, TypeError):
            raw = b""
        if not raw:
            return self._fallback
        if self.key_file:
            shared = shared_key(self.key_file)
            if shared is None:                   # the folder is set but unusable: an unlock only this process knows
                return self._fallback
            return hmac.new(shared, SHARED_CONTEXT + raw, hashlib.sha256).digest()
        return hmac.new(raw, UNLOCK_CONTEXT, hashlib.sha256).digest()

    def start_session(self, first=None, family=None):
        """A new unlock (`first` and `family` keep those of the unlock it renews): (cookie value, until)."""
        now = time.time()
        first = int(first or now)
        until = math.ceil(min(now + self.session_s, first + MAX_UNLOCK_S))
        family = family or secrets.token_urlsafe(12)[:FAMILY_LEN]
        body = "v1.{}.{}.{}{}".format(first, until, family, secrets.token_urlsafe(6))
        return body + "." + b64u(hmac.new(self._key(), body.encode(), hashlib.sha256).digest()), float(until)

    def _parse(self, token):
        parts = str(token or "").split(".")
        if len(parts) != 5 or parts[0] != "v1":
            return None
        body = ".".join(parts[:4])
        if not hmac.compare_digest(parts[4], b64u(hmac.new(self._key(), body.encode(), hashlib.sha256).digest())):
            return None
        try:
            first, until = int(parts[1]), int(parts[2])
        except ValueError:
            return None
        now = time.time()
        if until <= now or first > now + 60 or until - first > MAX_UNLOCK_S:
            return None
        family = parts[3][:FAMILY_LEN]
        with self._lock:
            if family in self._ended:
                return None
        if family in self._ended_on_disk():
            return None
        return first, until, family

    def session_until(self, token):
        got = self._parse(token)
        return float(got[1]) if got else None

    def renew(self, token):
        """An unlock in use goes on for another `session_s` (at most once a minute, never past MAX_UNLOCK_S after the
        unlock): (cookie value, until), or None when there is nothing to renew."""
        got = self._parse(token)
        if not got:
            return None
        first, until, family = got
        if until - time.time() > self.session_s - 60 or until >= first + MAX_UNLOCK_S:
            return None
        return self.start_session(first, family)

    def end_session(self, token):
        """Lock: the browser drops the cookie (every console's), and every copy of this unlock, renewed or not, is
        refused from now on by every console process that uses this state folder, until its 12-hour cap."""
        got = self._parse(token)
        if not got:
            return
        now, cap = time.time(), float(got[0] + MAX_UNLOCK_S)
        with self._lock:
            self._ended = {k: v for k, v in self._ended.items() if v > now}
            self._ended[got[2]] = cap
        if not self.ended_file:
            return
        try:
            os.makedirs(os.path.dirname(self.ended_file), exist_ok=True)
            lock_fd = open_regular(self.ended_file + ".lock", os.O_WRONLY | os.O_CREAT | os.O_APPEND)
            with os.fdopen(lock_fd, "a") as lk:                     # two processes locking at once keep both
                lock_exclusive(lk)
                data = self._read_ended()
                if isinstance(data, AllEnded):   # every unlock counts as ended already; keep it so until the host acts
                    raise OSError(errno.EFBIG, "ended-unlocks.json is unusable", self.ended_file)
                data[got[2]] = cap
                data = keep_ended(data, now)
                fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.ended_file))
                with os.fdopen(fd, "w") as fh:
                    json.dump(data, fh)
                os.replace(tmp, self.ended_file)
        except OSError as e:                     # the Lock still clears the cookie; the other consoles may miss it
            sys.stderr.write("unlock: could not record the Lock in {}: {}\n".format(self.ended_file, type(e).__name__))

    def _read_ended(self):
        return read_ended(self.ended_file)

    def _ended_on_disk(self):
        """The families ended in the state folder (read again only when the file changed)."""
        if not self.ended_file:
            return {}
        try:
            st = os.lstat(self.ended_file)
            key = (st.st_mtime_ns, st.st_size, st.st_ino, st.st_mode)
        except FileNotFoundError:
            return {}
        except OSError:
            return AllEnded()
        seen = self._ended_seen
        if seen[0] != key:
            seen = self._ended_seen = (key, self._read_ended())
        return seen[1]

    def locked_out(self):
        now = time.time()
        with self._lock:
            self._fails[:] = [t for t in self._fails if now - t < FAIL_WINDOW_S]
            return len(self._fails) >= MAX_FAILS

    def fail(self):
        with self._lock:
            self._fails.append(time.time())

    def lock_left(self):
        """Seconds until the password may be tried again (0: it may now): until enough failures of the sliding
        window have aged out of it, from the oldest one that counts."""
        now = time.time()
        with self._lock:
            self._fails[:] = [t for t in self._fails if now - t < FAIL_WINDOW_S]
            if len(self._fails) < MAX_FAILS:
                return 1 if self._inflight and len(self._fails) + self._inflight >= MAX_FAILS else 0
            return max(1, math.ceil(sorted(self._fails)[-MAX_FAILS] + FAIL_WINDOW_S - now))

    def fails_in_window(self):
        now = time.time()
        with self._lock:
            return sum(1 for t in self._fails if now - t < FAIL_WINDOW_S)

    def begin_try(self):
        """Check the lockout and reserve one try in one step (tries still being checked count as failures);
        False = locked out. Every True must be followed by `end_try`."""
        now = time.time()
        with self._lock:
            self._fails[:] = [t for t in self._fails if now - t < FAIL_WINDOW_S]
            if len(self._fails) + self._inflight >= MAX_FAILS:
                return False
            self._inflight += 1
            return True

    def end_try(self, ok):
        with self._lock:
            self._inflight -= 1
            if not ok:
                self._fails.append(time.time())

    # --------------------------------------------------------- password

    def password_available(self):
        return bool(self.password_file) and os.path.exists(self.password_file)

    def check_password(self, pw):
        try:
            with open(self.password_file, encoding="utf-8") as fh:
                kind, n, r, p, salt, h = fh.read().strip().split("$")
        except (OSError, ValueError, TypeError):
            return False
        if kind != "scrypt" or not isinstance(pw, str) or len(pw) > 1024:
            return False
        try:
            raw = pw.encode()
        except UnicodeEncodeError:              # a lone surrogate from JSON: a wrong password, logged and counted as one
            return False
        got = hashlib.scrypt(raw, salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p),
                             maxmem=64 * 1024 * 1024, dklen=len(h) // 2)
        return hmac.compare_digest(got.hex(), h)

    # --------------------------------------------------------- passkeys

    def passkeys_available(self):
        try:
            import cryptography.hazmat.primitives.asymmetric.ec  # noqa: F401
        except ImportError:
            return False
        return bool(self.rp_id and self.origin and self.passkeys_file)

    def load_passkeys(self):
        try:
            with open(self.passkeys_file, encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, list) else []
        except (OSError, ValueError, TypeError):
            return []

    def _counters(self):
        try:
            with open(self.counters_file, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError, TypeError):
            return {}

    def _save_counter(self, cred_id, count):
        if not self.counters_file:
            return
        data = self._counters()
        data[cred_id] = count
        os.makedirs(os.path.dirname(self.counters_file), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.counters_file))
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh)
        os.replace(tmp, self.counters_file)

    def new_challenge(self, purpose="login"):
        now = time.time()
        c = b64u(secrets.token_bytes(32))
        with self._lock:
            for k in [k for k, (_, exp) in self._challenges.items() if exp < now]:
                del self._challenges[k]
            self._challenges[c] = (purpose, now + 120)
        return c

    def login_options(self):
        return {"publicKey": {"challenge": self.new_challenge("login"), "timeout": 60000, "rpId": self.rp_id,
                              "userVerification": "required",
                              "allowCredentials": [{"type": "public-key", "id": k["id"]} for k in self.load_passkeys()]}}

    def _check_client_data(self, client_data_json, kind, purpose):
        cd = json.loads(client_data_json)
        if not isinstance(cd, dict):
            raise ValueError("malformed client data")
        if cd.get("type") != kind:
            raise ValueError("wrong ceremony type")
        with self._lock:
            got = self._challenges.pop(cd.get("challenge", ""), None)   # one use, even when the rest fails
        if not got or got[0] != purpose or got[1] < time.time():
            raise ValueError("unknown or expired challenge")
        if cd.get("origin") != self.origin or cd.get("crossOrigin"):
            raise ValueError("wrong origin")

    def _parse_auth_data(self, ad):
        if len(ad) < 37:
            raise ValueError("short authenticator data")
        if ad[:32] != hashlib.sha256(self.rp_id.encode()).digest():
            raise ValueError("wrong relying party")
        flags, count = ad[32], int.from_bytes(ad[33:37], "big")
        if not flags & 0x01 or not flags & 0x04:
            raise ValueError("user presence and verification (Touch ID / Face ID) are required")
        return count

    def login_passkey(self, req):
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        k = next((k for k in self.load_passkeys() if k.get("id") == req.get("id")), None)
        if not k:
            raise ValueError("unknown passkey (add it in the agent console)")
        client_data = unb64u(req.get("clientDataJSON", ""))
        self._check_client_data(client_data, "webauthn.get", "login")
        ad = unb64u(req.get("authenticatorData", ""))
        count = self._parse_auth_data(ad)
        pub = ec.EllipticCurvePublicNumbers(int(k["x"], 16), int(k["y"], 16), ec.SECP256R1()).public_key()
        try:
            pub.verify(unb64u(req.get("signature", "")), ad + hashlib.sha256(client_data).digest(),
                       ec.ECDSA(hashes.SHA256()))
        except InvalidSignature:
            raise ValueError("bad signature") from None
        seen = max(int(k.get("sign_count") or 0), int(self._counters().get(k["id"], 0)))
        if count and seen and count <= seen:
            raise ValueError("signature counter went backwards (cloned key?)")
        if count:
            self._save_counter(k["id"], count)
        return k
