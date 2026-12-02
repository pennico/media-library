"""Upload limits: covers of many pixels from a small file (refused, scaled down when stored, never decoded in full
for a thumbnail), EPUBs that are zip bombs (a padded 'mimetype', too many entries), the stale temporary files of
uploads, and the byte caps of covers, EPUBs and JSON bodies. Made-up files only, built cheaply in the tests."""
import contextlib
import dataclasses
import io
import os
import socket
import struct
import threading
import time
import types
import uuid
import zipfile
import zlib

import pytest
from PIL import Image, ImageFile

from medialib import covers, epubmeta
from medialib.web import auth as auth_mod
from medialib.web import queries, server, writes
from test_web import OWNER, PASSWORD, Client, make_epub, raw_post


def png(width, height, color_type=0, depth=1):
    """A PNG of one colour made row by row, without Pillow holding the picture: kilobytes for millions of pixels.
    color_type 0 = grey (depth 1: mode '1'), 2 = RGB, 3 = palette."""
    rowlen = (width * {0: 1, 2: 3, 3: 1}[color_type] * depth + 7) // 8
    row, z = bytes(1 + rowlen), zlib.compressobj(9)
    idat = b"".join(z.compress(row) for _ in range(height)) + z.flush()

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    head = chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, depth, color_type, 0, 0, 0))
    plte = chunk(b"PLTE", b"\x00\x00\x00\xff\xff\xff") if color_type == 3 else b""
    return b"\x89PNG\r\n\x1a\n" + head + plte + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def epub_with_cover(image, ext="png"):
    opf = ('<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
           '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Pixel test {}</dc:title>'
           '<dc:creator>Ada Tester</dc:creator></metadata><manifest><item id="img" href="cover.{}" media-type="image/{}"'
           ' properties="cover-image"/></manifest></package>').format(uuid.uuid4().hex[:8], ext, ext)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" '
                   'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/content.opf" '
                   'media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("OEBPS/content.opf", opf)
        z.writestr("OEBPS/cover." + ext, image)
    return buf.getvalue()


@pytest.fixture
def no_decode(monkeypatch):
    """Any full decode of a picture fails the test: the limits must refuse before Pillow loads the pixels."""
    def load(self):
        raise AssertionError("decoded {}x{} {}".format(self.width, self.height, self.format))
    monkeypatch.setattr(ImageFile.ImageFile, "load", load)


# ---------------------------------------------------------------- covers

def test_a_small_file_of_many_pixels_is_refused(tmp_path, no_decode):
    bomb = png(8000, 8000)                                    # 64 MP of 1-bit grey: about 8 KB
    assert len(bomb) < 50_000
    with pytest.raises(covers.CoverError, match="too many pixels"):
        covers.inspect(bomb)
    with pytest.raises(covers.CoverError):
        covers.CoverStore(str(tmp_path)).put(bomb)
    assert not (tmp_path / "covers").exists()


def test_pictures_too_costly_to_decode_are_refused(no_decode):
    with pytest.raises(covers.CoverError, match="too many pixels for a PNG"):
        covers.inspect(png(5000, 4000, color_type=2, depth=8))      # 20 MP colour: 160 MB to decode
    webp = io.BytesIO()
    Image.new("RGB", (3000, 3000), (10, 20, 30)).save(webp, "WEBP")
    with pytest.raises(covers.CoverError, match="too many pixels for a WEBP"):
        covers.inspect(webp.getvalue())                       # 9 MP WebP: libwebp needs about 16 bytes a pixel


def jpeg_head(width, height, sof=0xC2, sampling=0x11, scan=3):
    """The headers of a 3-component JPEG of any size and no picture data: Pillow reads up to the first scan's header.
    sof 0xC2 = progressive, 0xC0 = baseline; sampling of the first component (0x11 = 4:4:4, 0x22 = 4:2:0); scan = the
    components in the first scan (fewer than 3: a baseline JPEG in several scans)."""
    frame = struct.pack(">BHHB", 8, height, width, 3) + bytes([1, sampling, 0, 2, 0x11, 1, 3, 0x11, 1])
    first = bytes([scan]) + b"".join(bytes([i + 1, 0]) for i in range(scan)) + bytes([0, 63, 0])
    return (b"\xff\xd8\xff" + bytes([sof]) + struct.pack(">H", 2 + len(frame)) + frame
            + b"\xff\xda" + struct.pack(">H", 2 + len(first)) + first + bytes(64) + b"\xff\xd9")


def test_jpegs_in_several_scans_count_their_full_size_coefficients(tmp_path, no_decode):
    # libjpeg keeps every coefficient of a progressive JPEG at full size, whatever the draft: about 6 bytes a pixel
    # at 4:4:4, so a 40 MP one of under 1 MB took about 290 MB to scale down
    for sampling in (0x11, 0x22):
        with pytest.raises(covers.CoverError, match="too many pixels for a progressive JPEG"):
            covers.inspect(jpeg_head(6400, 6250, sampling=sampling))
        with pytest.raises(covers.CoverError):
            covers.CoverStore(str(tmp_path)).put(jpeg_head(6400, 6250, sampling=sampling))
    with pytest.raises(covers.CoverError, match="too many pixels"):
        covers.inspect(jpeg_head(6400, 6250, sof=0xC0, scan=1))       # baseline, one component a scan
    assert covers.inspect(jpeg_head(6400, 6250, sof=0xC0))["width"] == 6400    # one scan: decoded as it is read
    assert not (tmp_path / "covers").exists()


def test_coefficients_follow_the_jpegs_subsampling():
    def coefficients(**options):
        out = io.BytesIO()
        Image.new("RGB", (400, 304), (40, 50, 60)).save(out, "JPEG", **options)
        with Image.open(io.BytesIO(out.getvalue())) as im:
            return covers.coefficient_bytes(im)
    assert coefficients(progressive=True, subsampling=0) == 400 * 304 * 6
    assert coefficients(progressive=True, subsampling=2) == 400 * 304 * 3
    assert coefficients(subsampling=0) == coefficients(subsampling=2) == 0


def test_thumbnails_of_a_progressive_jpeg_count_its_coefficients(tmp_path, monkeypatch):
    class Turns:
        taken = 0

        def __enter__(self):
            Turns.taken += 1

        def __exit__(self, *exc):
            return False
    for name, options in (("progressive", {"progressive": True, "subsampling": 0}), ("baseline", {"subsampling": 0})):
        Image.new("RGB", (800, 600), (70, 80, 90)).save(tmp_path / (name + ".jpg"), "JPEG", **options)
    monkeypatch.setattr(covers, "_HEAVY", Turns())
    monkeypatch.setattr(covers, "HEAVY_BYTES", 1_000_000)     # the progressive one keeps 2.9 MB at any draft scale
    covers.make_thumb(str(tmp_path / "baseline.jpg"), str(tmp_path / "t.jpg"), 160)
    assert Turns.taken == 0                                   # a 200x150 draft: light
    covers.make_thumb(str(tmp_path / "progressive.jpg"), str(tmp_path / "t.jpg"), 160)
    assert Turns.taken == 1                                   # heavy: takes its turn
    monkeypatch.setattr(covers, "DECODE_BYTES", 2_000_000)
    with pytest.raises(covers.CoverError, match="too many pixels"):
        covers.make_thumb(str(tmp_path / "progressive.jpg"), str(tmp_path / "t.jpg"), 160)
    covers.make_thumb(str(tmp_path / "baseline.jpg"), str(tmp_path / "t.jpg"), 160)


def test_only_jpeg_png_and_webp_are_opened():
    gif = io.BytesIO()
    Image.new("RGB", (100, 150), (1, 2, 3)).save(gif, "GIF")
    with pytest.raises(covers.CoverError):
        covers.inspect(gif.getvalue())


def test_covers_above_12_mp_are_scaled_down_when_stored(tmp_path):
    store = covers.CoverStore(str(tmp_path))
    info = store.put(png(4000, 4000))                         # 16 MP, 1-bit: cheap to decode, too big to keep
    assert info["width"] * info["height"] <= covers.STORE_PIXELS and info["mime"] == "image/png"
    with Image.open(store.path(info["local_path"])) as im:
        assert im.size == (info["width"], info["height"]) and abs(im.width - im.height) <= 1
    jpeg = io.BytesIO()
    exif = Image.Exif()
    exif[0x0112] = 6                                          # orientation: rotated, kept in the smaller copy
    Image.new("RGB", (5000, 3000), (90, 60, 30)).save(jpeg, "JPEG", exif=exif)
    info = store.put(jpeg.getvalue())
    assert (info["width"], info["height"]) == (2500, 1500)   # decoded at half size: no full decode
    with Image.open(store.path(info["local_path"])) as im:
        assert im.format == "JPEG" and im.getexif().get(0x0112) == 6
    small = io.BytesIO()
    Image.new("RGB", (300, 450), (1, 2, 3)).save(small, "PNG")
    assert store.put(small.getvalue())["bytes"] == len(small.getvalue())     # small covers are kept as they are


def test_thumbnails_refuse_a_cover_stored_before_the_limits(tmp_path, no_decode):
    src = tmp_path / "old.png"
    src.write_bytes(png(8000, 8000))
    with pytest.raises(covers.CoverError):
        covers.make_thumb(str(src), str(tmp_path / "t.jpg"), 320)
    src.write_bytes(png(14000, 14000))                        # past Pillow's own bomb limit
    with pytest.raises(covers.CoverError):
        covers.make_thumb(str(src), str(tmp_path / "t.jpg"), 320)
    assert not (tmp_path / "t.jpg").exists()


def test_warm_thumbs_skips_a_bad_cover_and_warms_the_rest(tmp_path, monkeypatch):
    media = tmp_path / "media"
    rows = []
    for name, data in (("huge", png(14000, 14000)), ("many", png(8000, 8000)), ("good", None)):
        rel = "covers/xx/{}.png".format(name)
        (media / "covers" / "xx").mkdir(parents=True, exist_ok=True)
        if data is None:
            Image.new("RGB", (300, 450), (5, 6, 7)).save(media / rel, "PNG")
        else:
            (media / rel).write_bytes(data)
        rows.append({"sha256": name * 8, "local_path": rel})
    conn = types.SimpleNamespace(execute=lambda *a: types.SimpleNamespace(fetchall=lambda: rows))
    pool = types.SimpleNamespace(connection=contextlib.contextmanager(lambda: (yield conn)))
    fake = types.SimpleNamespace(pool=pool, cfg=types.SimpleNamespace(media_dir=str(media)))
    calls = []
    real = server.make_thumb
    monkeypatch.setattr(server, "make_thumb", lambda src, dest, w: (calls.append(os.path.basename(src)), real(src, dest, w)))
    server.App.warm_thumbs(fake, widths=(320, 160))
    assert sorted(os.listdir(media / "thumbs")) == ["goodgoodgoodgoodgoodgoodgoodgood-160.jpg",
                                                     "goodgoodgoodgoodgoodgoodgoodgood-320.jpg"]
    assert calls.count("huge.png") == 1 and calls.count("many.png") == 1   # tried once, not once per size


def test_add_from_epub_with_a_cover_of_many_pixels(app, tmp_path):
    store = covers.CoverStore(str(tmp_path / "media"))

    def add(image):
        path = tmp_path / (uuid.uuid4().hex + ".epub")
        data = epub_with_cover(image)
        path.write_bytes(data)
        writes.check_epub(str(path))
        summary = writes.epub_summary(epubmeta.read(str(path)), "x.epub")
        import hashlib
        r = writes.add_from_epub(app, OWNER, str(path), summary, hashlib.sha256(data).hexdigest(),
                                 str(tmp_path / "media"), store)
        return [c for c in queries.detail(app, r["id"])["covers"] if c["chosen"]]

    assert add(png(8000, 8000)) == []                         # refused: the book is added without a cover
    chosen = add(png(4000, 4000))                             # 16 MP: kept, scaled down
    w, h = (int(x) for x in chosen[0]["size"].split("×"))
    assert len(chosen) == 1 and w * h <= covers.STORE_PIXELS


# ---------------------------------------------------------------- EPUB zip bombs

def mimetype_bomb(mb):
    """An EPUB whose 'mimetype' entry is the right text followed by `mb` MB of spaces (deflated: a few KB)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        zi = zipfile.ZipInfo("mimetype")
        zi.compress_type = zipfile.ZIP_DEFLATED
        with z.open(zi, "w") as fh:
            fh.write(b"application/epub+zip")
            for _ in range(mb):
                fh.write(b" " * (1 << 20))
        z.writestr("META-INF/container.xml", "<container/>")
    return buf.getvalue()


def test_a_padded_mimetype_is_refused_unread(tmp_path, monkeypatch):
    path = tmp_path / "bomb.epub"
    path.write_bytes(mimetype_bomb(8))
    assert path.stat().st_size < 100_000
    read = []
    real = zipfile.ZipExtFile.read
    monkeypatch.setattr(zipfile.ZipExtFile, "read", lambda self, n=-1: (read.append(n), real(self, n))[1])
    with pytest.raises(writes.BadRequest, match="wrong mimetype"):
        writes.check_epub(str(path))
    assert all(0 <= n <= 65 for n in read)                    # never the whole entry


def test_a_mimetype_with_a_line_break_is_still_an_epub(tmp_path):
    path = tmp_path / "crlf.epub"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip\r\n")
        z.writestr("META-INF/container.xml", "<container/>")
    writes.check_epub(str(path))


def many_entries(tmp_path, n):
    path = tmp_path / "many-{}.epub".format(n)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        z.writestr("META-INF/container.xml", "<container/>")
        for i in range(n):
            z.writestr("x/{:05d}".format(i), b"")
    return str(path)


def test_too_many_entries_are_refused_before_the_zip_is_read(tmp_path, monkeypatch):
    path = many_entries(tmp_path, 60)
    monkeypatch.setattr(epubmeta, "MAX_ENTRIES", 50)
    opened = []
    real = zipfile.ZipFile.__init__
    monkeypatch.setattr(zipfile.ZipFile, "__init__", lambda self, *a, **k: (opened.append(a), real(self, *a, **k))[1])
    with pytest.raises(writes.BadRequest, match="entries"):
        writes.check_epub(path)
    with pytest.raises(epubmeta.EpubError, match="entries"):
        epubmeta.read(path)
    assert opened == []                                       # refused from the end record alone
    monkeypatch.setattr(epubmeta, "MAX_ENTRIES", 20_000)
    monkeypatch.setattr(epubmeta, "MAX_DIRECTORY", 1000)     # the directory's bytes count too
    with pytest.raises(epubmeta.EpubError):
        epubmeta.read(path)


def count_zipfiles(monkeypatch):
    """The list of every zipfile.ZipFile made from now on (the tests' own zips are built before)."""
    opened = []
    real = zipfile.ZipFile.__init__
    monkeypatch.setattr(zipfile.ZipFile, "__init__", lambda self, *a, **k: (opened.append(a), real(self, *a, **k))[1])
    return opened


def test_a_fake_end_record_signature_does_not_skip_the_directory_check(tmp_path, monkeypatch):
    # the end record's own entry counts spell 'PK\x05\x06': a search for the last signature finds that copy,
    # while zipfile reads the record at the end and walks the whole directory by its size
    data = bytearray(open(many_entries(tmp_path, 60), "rb").read())
    at = len(data) - 22
    assert data[at:at + 4] == b"PK\x05\x06"
    data[at + 8:at + 12] = b"PK\x05\x06"
    path = tmp_path / "fake-signature.epub"
    path.write_bytes(bytes(data))
    opened = count_zipfiles(monkeypatch)
    monkeypatch.setattr(epubmeta, "MAX_DIRECTORY", 1000)         # the counts are made up: the size is what counts
    with pytest.raises(epubmeta.EpubError, match="entries"):
        epubmeta.read(str(path))
    with pytest.raises(writes.BadRequest, match="entries"):
        writes.check_epub(str(path))
    with open(path, "rb") as fh, pytest.raises(epubmeta.EpubError, match="entries"):
        epubmeta.open_zip(fh)
    assert opened == []                                       # refused from the end record alone


def test_zip64_counts_out_of_a_long_comments_reach_are_checked(tmp_path, monkeypatch):
    # a zip64 end record with the real count and size, a 32-bit one that says 1 entry in 100 bytes, and a comment
    # long enough that the zip64 record is out of a 64 KB window at the end; zipfile reads the zip64 values
    data = open(many_entries(tmp_path, 60), "rb").read()
    at = len(data) - 22
    _, _, _, _, entries, size, offset, _ = struct.unpack("<4s4H2LH", data[at:])
    zip64 = struct.pack("<4sQ2H2L4Q", b"PK\x06\x06", 44, 45, 45, 0, 0, entries, entries, size, offset)
    locator = struct.pack("<4sLQL", b"PK\x06\x07", 0, at, 1)
    comment = b"c" * 65_500
    end = struct.pack("<4s4H2LH", b"PK\x05\x06", 0, 0, 1, 1, 100, offset, len(comment)) + comment
    path = tmp_path / "zip64.epub"
    path.write_bytes(data[:at] + zip64 + locator + end)
    with epubmeta.open_zip(str(path)) as z:                   # a zip zipfile reads, by its zip64 record
        assert len(z.infolist()) == entries == 62
    opened = count_zipfiles(monkeypatch)
    monkeypatch.setattr(epubmeta, "MAX_ENTRIES", 50)
    with pytest.raises(epubmeta.EpubError, match="entries"):
        epubmeta.read(str(path))
    monkeypatch.setattr(epubmeta, "MAX_ENTRIES", 20_000)
    monkeypatch.setattr(epubmeta, "MAX_DIRECTORY", 1000)
    with pytest.raises(writes.BadRequest, match="entries"):
        writes.check_epub(str(path))
    assert opened == []


def test_a_file_without_an_end_record_is_refused_before_zipfile(tmp_path, monkeypatch):
    path = tmp_path / "not-a-zip.epub"
    path.write_bytes(b"PK\x03\x04" + bytes(5000))
    opened = count_zipfiles(monkeypatch)
    with pytest.raises(epubmeta.EpubError, match="not a zip"):
        epubmeta.read(str(path))
    with pytest.raises(writes.BadRequest, match="not a zip"):
        writes.check_epub(str(path))
    assert opened == []


def test_an_epub_that_says_it_unpacks_to_too_much_is_refused(tmp_path, monkeypatch):
    path = tmp_path / "big.epub"
    path.write_bytes(make_epub("Unpacked size test"))
    writes.check_epub(str(path))
    monkeypatch.setattr(epubmeta, "MAX_UNPACKED", 1000)
    with pytest.raises(writes.BadRequest, match="unpacked"):
        writes.check_epub(str(path))


def test_real_epub_limits():
    assert epubmeta.MAX_ENTRIES == 20_000 and epubmeta.MAX_UNPACKED >= 4 * server.MAX_EBOOK
    assert covers.MAX_PIXELS == 40_000_000 and covers.STORE_PIXELS == 12_000_000


# ---------------------------------------------------------------- through the web server

@pytest.fixture(scope="module")
def site(cfg, tmp_path_factory):
    tmp = tmp_path_factory.mktemp("limits")
    (tmp / "password").write_text(auth_mod.hash_password(PASSWORD) + "\n")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    origin = "http://127.0.0.1:{}".format(port)
    cfg = dataclasses.replace(cfg, media_dir=str(tmp / "media"))
    app = server.App(cfg, owner_login=OWNER, origin=origin, password_file=str(tmp / "password"),
                     passkeys_file=str(tmp / "passkeys.json"), state_dir=str(tmp / "state"), cookie_secure=False)
    httpd = server.Server(("127.0.0.1", port), server.make_handler(app))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    from medialib import db
    from conftest import add_entry, new_book, tx
    with db.connect(cfg) as conn:
        with tx(conn, source="yamtrack", client="test"):
            item, _ = new_book(conn, "Limits test book " + uuid.uuid4().hex[:6])
            add_entry(conn, item, "planned")
        pid = str(conn.execute("SELECT public_id FROM catalog.media_item WHERE id = %s", (item,)).fetchone()["public_id"])
    yield {"base": origin + "/", "origin": origin, "item": pid, "media": tmp / "media"}
    httpd.shutdown()
    app.close()


def test_a_thumbnail_that_cannot_be_made_fails_soft(site):
    c = Client(site).unlock()
    buf = io.BytesIO()
    Image.new("RGB", (300, 450), (40, 50, 60)).save(buf, "PNG")
    s, d = raw_post(site, c, "api/items/" + site["item"] + "/cover-upload", buf.getvalue(), "image/png")
    assert s == 200, d
    sha = [x for x in d["covers"] if x["chosen"]][0]["thumb"].split("/")[-1].split("-")[0]
    (site["media"] / "covers" / sha[:2] / (sha + ".png")).write_bytes(png(14000, 14000))   # as if stored before the limits
    for t in (site["media"] / "thumbs").glob(sha + "-*"):
        t.unlink()
    s, e = Client(site).call("GET", "thumbs/{}-160.jpg".format(sha))
    assert s == 404 and "can't be shown" in e["error"]
    assert Client(site).call("GET", "api/library")[0] == 200


def test_web_cover_upload_refuses_a_pixel_bomb(site):
    c = Client(site).unlock()
    s, e = raw_post(site, c, "api/items/" + site["item"] + "/cover-upload", png(8000, 8000), "image/png")
    assert s == 400 and "too many pixels" in e["error"]


def test_web_epub_upload_refuses_a_mimetype_bomb(site):
    c = Client(site).unlock()
    s, e = raw_post(site, c, "api/items/" + site["item"] + "/file", mimetype_bomb(4), "application/epub+zip")
    assert s == 400 and "mimetype" in e["error"]
    s, e = raw_post(site, c, "api/epub", mimetype_bomb(4), "application/epub+zip")
    assert s == 400 and "mimetype" in e["error"]


def test_stale_upload_files_are_swept(site):
    c = Client(site).unlock()
    tmp = site["media"] / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    old, fresh, kept = tmp / "upload-old123", tmp / "upload-fresh123", tmp / "epub-0123.json"
    for f in (old, fresh, kept):
        f.write_bytes(b"x")
    os.utime(old, (time.time() - 3 * 3600, time.time() - 3 * 3600))
    assert raw_post(site, c, "api/epub", b"not a zip at all", "application/epub+zip")[0] == 400
    assert not old.exists() and fresh.exists() and kept.exists()
    os.utime(fresh, (time.time() - 3 * 3600, time.time() - 3 * 3600))
    assert raw_post(site, c, "api/items/" + site["item"] + "/file", b"not a zip at all", "application/epub+zip")[0] == 400
    assert not fresh.exists() and kept.exists()


def test_over_the_byte_caps(site, monkeypatch):
    c = Client(site).unlock()
    monkeypatch.setattr(server, "MAX_COVER", 1000)
    s, e = raw_post(site, c, "api/items/" + site["item"] + "/cover-upload", b"x" * 1001, "image/png")
    assert s == 413 and "Too large" in e["error"]
    monkeypatch.setattr(server, "MAX_EBOOK", 1000)
    s, e = raw_post(site, c, "api/items/" + site["item"] + "/file", b"x" * 1001, "application/epub+zip")
    assert s == 413 and "Too large" in e["error"]
    s, e = raw_post(site, c, "api/epub", b"x" * 1001, "application/epub+zip")
    assert s == 400 and "too large" in e["error"]
    monkeypatch.setattr(server, "MAX_BODY", 100)
    s, e = c.call("PATCH", "api/items/" + site["item"], {"entry": {"review": "y" * 200}})
    assert s == 400 and "too large" in e["error"]
    assert c.call("PATCH", "api/items/" + site["item"], {"entry": {"rating": 7}})[0] == 200    # under the cap: fine
