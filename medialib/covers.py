"""Content-addressed cover store (DESIGN.md §4.2, D18).

Files live at <media_dir>/covers/<sha[:2]>/<sha>.<ext>; the database stores
the relative path. Every image is checked with Pillow (a real JPEG/PNG/WebP,
bounded size), so placeholders (SVG) and error pages never become covers.
A cover of many pixels from a small file is bounded too: refused above
MAX_PIXELS or when decoding it would take more memory than DECODE_BYTES, and
scaled down once, when stored, above STORE_PIXELS, so every stored cover can
be made into thumbnails within the app's memory.
Downloads are remembered in <media_dir>/cache/fetch-index.json, so a URL is
fetched once.
"""
import contextlib
import fcntl
import hashlib
import io
import json
import os
import tempfile
import threading
import time

from PIL import Image, JpegImagePlugin

from . import outbound

MAX_BYTES = 15 * 1024 * 1024
MIME = {"JPEG": ("image/jpeg", "jpg"), "PNG": ("image/png", "png"), "WEBP": ("image/webp", "webp")}
FORMATS = tuple(MIME)               # Pillow opens nothing else, so no other decoder ever sees the bytes
MAX_PIXELS = 40_000_000             # refused above
STORE_PIXELS = 12_000_000           # stored covers are never larger: bigger ones are scaled down once, when stored
DECODE_BYTES = 128 * 1024 * 1024    # one decode in memory, with its working copy (the app has 256 MB)
HEAVY_BYTES = 32 * 1024 * 1024      # decodes above this take turns (_HEAVY), so two never add up
_HEAVY = threading.Lock()
USER_AGENT = "media-library/0.1 (personal library; covers fetched once)"
COVER_DEADLINE = 60                      # seconds for one whole download (15 MB at most)
_INDEX_LOCK = threading.RLock()          # the fetch index: every CoverStore of this process


class CoverError(Exception):
    pass


def decode_bytes(im):
    """Memory that decoding ``im`` in full takes, with its working copy (the RGB conversion of a thumbnail, the
    alpha premultiply of a reduce). Measured with Pillow 13, per pixel: colour 4 bytes decoded (8 with the copy,
    10 with alpha), 1/L/P 1 (5), WebP about 16 while libwebp decodes into its own buffer, which is then copied."""
    per = 20 if im.format == "WEBP" else 5 if im.mode in ("1", "L", "P") else 10 if "A" in im.mode else 8
    return im.width * im.height * per


def coefficient_bytes(im):
    """Memory libjpeg keeps for a JPEG in several scans (progressive, or a first scan without every component): the
    DCT coefficients of the whole picture at full size, 2 bytes each, until the last scan, whatever the draft scale
    (about 6 bytes a pixel at 4:4:4, 3 at 4:2:0). 0 for a JPEG of one scan and other formats. Call it right after
    Image.open, before draft(): it reads the full size and the scan header Pillow has just read past."""
    if not isinstance(im, JpegImagePlugin.JpegImageFile) or not im.info.get("progressive") and _one_scan(im):
        return 0
    width, height = im.size
    hmax, vmax = max([c[1] for c in im.layer] + [1]), max([c[2] for c in im.layer] + [1])
    blocks = sum(-(-width * h // (hmax * 8)) * -(-height * v // (vmax * 8)) for _, h, v, _ in im.layer)
    return blocks * 64 * 2


def _one_scan(im):
    """True when the JPEG's first scan holds every component, so libjpeg decodes it as it reads. Pillow's reader
    stops right after that scan's header (FF DA, length, component count, 2 bytes a component, 3 more): it is read
    back from there, and anything else counts as several scans."""
    fp, at = im.fp, im.fp.tell()
    try:
        for n in range(1, 5):
            if at >= 8 + 2 * n:
                fp.seek(at - 8 - 2 * n)
                if fp.read(5) == b"\xff\xda" + (6 + 2 * n).to_bytes(2, "big") + bytes([n]):
                    return n == len(im.layer)
        return False
    finally:
        fp.seek(at)


def _heavy(cost):
    return _HEAVY if cost > HEAVY_BYTES else contextlib.nullcontext()


def inspect(data):
    """Validate image bytes -> {mime, ext, width, height}."""
    if not data or len(data) > MAX_BYTES:
        raise CoverError("empty or larger than {} bytes".format(MAX_BYTES))
    try:
        with Image.open(io.BytesIO(data), formats=FORMATS) as im:
            fmt, (width, height) = im.format, im.size
            _check_pixels(im)
            im.verify()
    except CoverError:
        raise
    except Exception as e:  # noqa: BLE001 - Pillow raises many kinds
        raise CoverError("not a readable image: {}".format(e)) from e
    if fmt not in MIME:
        raise CoverError("unsupported image format {}".format(fmt))
    if width < 16 or height < 16:
        raise CoverError("image too small ({}x{}): a placeholder".format(width, height))
    mime, ext = MIME[fmt]
    return {"mime": mime, "ext": ext, "width": width, "height": height}


def _check_pixels(im):
    """Refuse what could not be decoded safely: above MAX_PIXELS, or a full decode above DECODE_BYTES. A JPEG
    above STORE_PIXELS is decoded at half size to be scaled down (draft), so that is what it costs, plus the
    full-size coefficients of a JPEG in several scans."""
    width, height = im.size
    if width * height > MAX_PIXELS:
        raise CoverError("too many pixels ({}x{}, {:.0f} MP; the limit is {} MP)".format(
            width, height, width * height / 1e6, MAX_PIXELS // 1_000_000))
    cost = decode_bytes(im)
    if im.format == "JPEG" and width * height > STORE_PIXELS:
        cost //= 4
    coefficients = coefficient_bytes(im)
    if cost + coefficients > DECODE_BYTES:
        raise CoverError("too many pixels for a {}{} ({}x{}): save it as a {}JPEG or smaller".format(
            "progressive " if coefficients else "", im.format, width, height, "baseline " if coefficients else ""))


def _shrink(data, fmt):
    """Bytes of a cover above STORE_PIXELS at half its width and height (at most MAX_PIXELS / 4, so under
    STORE_PIXELS), in the same format, orientation and colour profile kept. Half size is cheap: a JPEG is decoded at
    half size (draft), anything else is reduced 2x2 without a full-size copy."""
    with Image.open(io.BytesIO(data), formats=(fmt,)) as im:
        half = ((im.width + 1) // 2, (im.height + 1) // 2)
        coefficients = coefficient_bytes(im)
        if fmt == "JPEG":
            im.draft(None, half)
        if decode_bytes(im) + coefficients > DECODE_BYTES:  # a JPEG the draft could not halve
            raise CoverError("too many pixels to scale down ({}x{} {})".format(im.width, im.height, fmt))
        keep = {k: im.info[k] for k in ("exif", "icc_profile") if im.info.get(k)}
        with _HEAVY:
            small = im if im.size == half else im.reduce(2) if im.mode in ("RGB", "RGBA", "L", "LA") else \
                im.resize(half, Image.Resampling.NEAREST)      # palette and 1-bit: averaging indexes would be wrong
            out = io.BytesIO()
            small.save(out, fmt, **dict(keep, **({"quality": 90} if fmt in ("JPEG", "WEBP") else {})))
    return out.getvalue()


class CoverStore:
    def __init__(self, media_dir, offline=False, pause=0.5, log=print):
        self.root = os.path.abspath(media_dir)
        self.offline = offline
        self.pause = pause
        self.log = log
        self._index_path = os.path.join(self.root, "cache", "fetch-index.json")
        try:
            with open(self._index_path, encoding="utf-8") as fh:
                self._index = json.load(fh)
        except (OSError, ValueError):
            self._index = {}
        self.fetched = 0

    def path(self, rel):
        return os.path.join(self.root, rel)

    def put(self, data):
        meta = inspect(data)
        if meta["width"] * meta["height"] > STORE_PIXELS:
            try:
                data = _shrink(data, next(f for f, (mime, _) in MIME.items() if mime == meta["mime"]))
            except Exception as e:  # noqa: BLE001 - Pillow raises many kinds for a damaged picture
                raise CoverError("not a readable image: {}".format(e)) from e
            meta = inspect(data)
        sha = hashlib.sha256(data).hexdigest()
        rel = "covers/{}/{}.{}".format(sha[:2], sha, meta["ext"])
        dest = self.path(rel)
        if not os.path.exists(dest):
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(dest), prefix=".tmp-")
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp, 0o644)
            os.replace(tmp, dest)
        return {"sha256": sha, "local_path": rel, "mime": meta["mime"], "width": meta["width"],
                "height": meta["height"], "bytes": len(data)}

    def put_file(self, path):
        with open(path, "rb") as fh:
            return self.put(fh.read())

    def fetch(self, url):
        """Download once; returns the stored image info (+ fetched_at). Only https from the providers' image
        hosts (outbound.py), within COVER_DEADLINE seconds."""
        with _INDEX_LOCK:
            hit = self._index.get(url)
        if hit and os.path.exists(self.path(hit["local_path"])):
            return hit
        if self.offline:
            raise CoverError("offline and not cached")
        try:
            data = outbound.get(url, {"User-Agent": USER_AGENT}, COVER_DEADLINE, timeout=20, max_bytes=MAX_BYTES,
                                hosts=outbound.COVER_HOSTS, redirect_hosts=outbound.COVER_REDIRECT_HOSTS)
        except outbound.ERRORS as e:
            raise CoverError("download failed: {}".format(e)) from e
        finally:
            time.sleep(self.pause)
        info = dict(self.put(data), fetched_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        with _INDEX_LOCK:
            self._index[url] = info
        self.fetched += 1
        try:
            self._save_index()
        except OSError as e:                    # the index only saves a download next time: the cover is stored
            self.log("covers: fetch index not saved: {}".format(e))
        return info

    def _save_index(self):
        """Merge with the file (another process, e.g. the hourly lists run, may have added entries) and write it
        through a temporary file of its own, so two writers never rename each other's file away. A thread lock
        and a lock file keep the read-merge-write whole."""
        folder = os.path.dirname(self._index_path)
        os.makedirs(folder, exist_ok=True)
        with _INDEX_LOCK, open(self._index_path + ".lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                with open(self._index_path, encoding="utf-8") as fh:
                    on_disk = json.load(fh)
            except (OSError, ValueError):
                on_disk = {}
            if isinstance(on_disk, dict):
                on_disk.update(self._index)
                self._index = on_disk
            fd, tmp = tempfile.mkstemp(dir=folder, prefix=".fetch-index-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(self._index, fh, indent=0, sort_keys=True)
                os.chmod(tmp, 0o644)
                os.replace(tmp, self._index_path)
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)


def make_thumb(src, dest, width):
    """A JPEG of the cover at ``src``, ``width`` px wide (or the original's width, if narrower: never enlarged),
    written atomically to ``dest``. Safe to run twice at once for the same file: each writer has its own temporary
    name, and the last rename wins with the same picture. Opens only JPEG/PNG/WebP, and raises CoverError before
    decoding a picture too large to decode safely (one stored before the limits)."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    try:
        im = Image.open(src, formats=FORMATS)
    except Image.DecompressionBombError as e:
        raise CoverError("too many pixels: {}".format(e)) from e
    with im:
        width = min(width, im.width)
        h = max(1, round(im.height * width / im.width))
        coefficients = coefficient_bytes(im)     # full size: the draft does not shrink them
        im.draft("RGB", (width, h))          # a JPEG is decoded at 1/2..1/8 scale, never below the size wanted
        cost = decode_bytes(im) + coefficients
        if im.width * im.height > MAX_PIXELS or cost > DECODE_BYTES:
            raise CoverError("too many pixels to make a thumbnail ({}x{} {})".format(im.width, im.height, im.format))
        with _heavy(cost):
            if im.mode != "RGB":
                im = im.convert("RGB")
            im = im.resize((width, h), Image.Resampling.LANCZOS, reducing_gap=3.0)
        tmp = "{}.{}.tmp".format(dest, threading.get_ident())
        try:
            im.save(tmp, "JPEG", quality=78, optimize=True)     # baseline: decodes faster than progressive
            os.replace(tmp, dest)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
