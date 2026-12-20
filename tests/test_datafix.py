"""Data checks and the owner-approved corrections (D95): undated watches beside a dated one, the second
editions the Yamtrack import made, watches before the air date, ISBN groups, and what deletions leave behind
(CWA file rows, people nobody credits, places on deleted collections, Joplin notes of purged items)."""
import datetime
import uuid

import pytest

from conftest import add_entry, new_book, tx
from medialib import datafix, files
from medialib.importer import plan, sources
from medialib.web import queries, writes
from test_screen import run_import, series_details

OWNER = "owner@test"
quiet = dict(log=lambda *_: None)


def uniq(t):
    return "{} {}".format(t, uuid.uuid4().hex[:6])


def movie(conn, title=None):
    with tx(conn, source="tmdb"):
        item = conn.execute("INSERT INTO catalog.media_item (kind, title) VALUES ('movie', %s) RETURNING id",
                            (title or uniq("Made-up film"),)).fetchone()["id"]
        conn.execute("INSERT INTO catalog.movie (item_id, release_date) VALUES (%s, '2015-06-01')", (item,))
        conn.execute("INSERT INTO library.entry (item_id) VALUES (%s)", (item,))
    return item


def watch(conn, item, source, ended=None):
    with tx(conn, source=source):
        rid = conn.execute("INSERT INTO library.consumption (item_id, state, ended_on, ended_precision, source)"
                           " VALUES (%s, 'completed', %s, %s, %s) RETURNING id",
                           (item, ended, "day" if ended else None, source)).fetchone()["id"]
        conn.execute("UPDATE library.entry SET status = 'completed' WHERE item_id = %s", (item,))
    return rid


def live(conn, rid):
    return conn.execute("SELECT deleted_at IS NULL AS live FROM library.consumption WHERE id = %s", (rid,)).fetchone()["live"]


# ------------------------------------------------------------ undated watches

def test_undated_watches_are_listed_then_set_aside_as_the_owners(app):
    a, b, c = movie(app), movie(app), movie(app)
    undated_a, dated_a = watch(app, a, "netflix"), watch(app, a, "prime_video", datetime.date(2020, 3, 1))
    undated_b, _ = watch(app, b, "netflix"), watch(app, b, "prime_video", datetime.date(2021, 4, 2))
    alone = watch(app, c, "netflix")                               # no dated watch: stays
    rows = {r["id"]: r for r in datafix.undated_watches(app)}
    assert undated_a in rows and undated_b in rows and alone not in rows and dated_a not in rows
    assert rows[undated_a]["dated_id"] == dated_a
    assert set(datafix.drop_undated_watches(app, **quiet)) >= {undated_a, undated_b}   # dry run
    assert live(app, undated_a) and live(app, undated_b)
    done = datafix.drop_undated_watches(app, ids=[undated_a, alone], apply=True, **quiet)
    assert done == [undated_a]                                     # only the ids given, and only those that fit
    assert not live(app, undated_a) and live(app, undated_b) and live(app, alone)
    au = app.execute("SELECT source, client FROM audit.change WHERE table_name = 'library.consumption' AND op = 'U'"
                     " AND row_key = jsonb_build_object('id', %s::bigint) ORDER BY id DESC LIMIT 1", (undated_a,)).fetchone()
    assert au["source"] == "owner" and au["client"] == datafix.UNDATED_CLIENT
    assert app.execute("SELECT status FROM library.entry WHERE item_id = %s", (a,)).fetchone()["status"] == "completed"
    assert datafix.drop_undated_watches(app, ids=[undated_a], apply=True, **quiet) == []   # done once


def test_import_sets_aside_an_undated_watch_a_dated_one_replaces(cfg, app, tmp_path):
    title = uniq("Made-up thriller")
    first = [{"kind": "movie", "title": title, "year": 2012, "status": "completed",
              "watches": [{"state": "completed", "source": "netflix", "platform": "netflix"}]}]
    run_import(cfg, app, first, tmp_path)
    item = app.execute("SELECT id FROM catalog.media_item WHERE title = %s", (title,)).fetchone()["id"]
    later = [{"kind": "movie", "title": title, "year": 2012, "status": "completed",
              "watches": [{"state": "completed", "ended": "2019-05-04", "source": "prime_video", "platform": "prime_video"}]}]
    r = run_import(cfg, app, later, tmp_path)
    ws = app.execute("SELECT source, ended_on, deleted_at IS NULL AS live FROM library.consumption WHERE item_id = %s"
                     " ORDER BY id", (item,)).fetchall()
    assert [(w["source"], w["live"]) for w in ws] == [("netflix", False), ("prime_video", True)]
    assert "undated netflix watch set aside" in r["results"][0]["changes"]
    assert item not in {x["item_id"] for x in datafix.undated_watches(app)}


def test_import_skips_an_undated_watch_the_same_file_dates(cfg, app, tmp_path):
    title = uniq("Made-up comedy")
    items = [{"kind": "movie", "title": title, "year": 2001, "status": "completed",
              "watches": [{"state": "completed", "source": "netflix"},
                          {"state": "completed", "ended": "2018-02-03", "source": "prime_video"}]}]
    run_import(cfg, app, items, tmp_path)
    item = app.execute("SELECT id FROM catalog.media_item WHERE title = %s", (title,)).fetchone()["id"]
    ws = app.execute("SELECT source FROM library.consumption WHERE item_id = %s", (item,)).fetchall()
    assert [w["source"] for w in ws] == ["prime_video"]


def test_import_leaves_the_owners_undated_watch(cfg, app, tmp_path):
    title = uniq("Made-up drama")
    run_import(cfg, app, [{"kind": "movie", "title": title, "year": 1999, "status": "completed",
                           "watches": [{"state": "completed", "source": "owner"}]}], tmp_path)
    run_import(cfg, app, [{"kind": "movie", "title": title, "year": 1999, "status": "completed",
                           "watches": [{"state": "completed", "ended": "2017-01-01", "source": "netflix"}]}], tmp_path)
    item = app.execute("SELECT id FROM catalog.media_item WHERE title = %s", (title,)).fetchone()["id"]
    assert app.execute("SELECT count(*) AS n FROM library.consumption WHERE item_id = %s AND deleted_at IS NULL",
                       (item,)).fetchone()["n"] == 2


def test_an_undated_watch_beside_a_dated_one_is_still_skipped(cfg, app, tmp_path):
    title = uniq("Made-up western")
    run_import(cfg, app, [{"kind": "movie", "title": title, "year": 1970, "status": "completed",
                           "watches": [{"state": "completed", "ended": "2016-07-07", "source": "prime_video"}]}], tmp_path)
    run_import(cfg, app, [{"kind": "movie", "title": title, "year": 1970, "status": "completed",
                           "watches": [{"state": "completed", "source": "netflix"}]}], tmp_path)
    item = app.execute("SELECT id FROM catalog.media_item WHERE title = %s", (title,)).fetchone()["id"]
    assert [w["source"] for w in app.execute("SELECT source FROM library.consumption WHERE item_id = %s",
                                             (item,)).fetchall()] == ["prime_video"]


# ---------------------------------------------------------- before it aired

def test_a_season_watch_before_the_season_aired_is_flagged(cfg, app, tmp_path):
    show = uniq("Made-up saga")
    items = [{"kind": "series", "tmdb": series_details(show, 770_000 + int(uuid.uuid4().hex[:4], 16)), "status": "completed",
              "watches": [{"season": 1, "state": "completed", "ended": "2011-02-01", "source": "netflix"},
                          {"season": 3, "state": "completed", "ended": "2012-05-01", "source": "netflix"}]}]
    r = run_import(cfg, app, items, tmp_path)
    assert r["results"][0]["checks"] == ["season 3 watch ends 2012-05-01, before the season aired (2013-01-01)"]
    sid = app.execute("SELECT id FROM catalog.media_item WHERE title = %s", (show,)).fetchone()["id"]
    ws = {w["season_number"]: w["id"] for w in app.execute(
        "SELECT s.season_number, c.id FROM library.consumption c JOIN catalog.season s ON s.item_id = c.season_id"
        " WHERE c.item_id = %s", (sid,)).fetchall()}
    early = {r["id"] for r in datafix.watched_before_aired(app)}
    assert ws[3] in early and ws[1] not in early
    film = movie(app)
    before = watch(app, film, "owner", datetime.date(2014, 1, 1))        # released 2015-06-01
    assert before in {r["id"] for r in datafix.watched_before_aired(app)}
    out = datafix.check(app, **quiet)
    assert ws[3] in out["watchedBeforeAired"] and before in out["watchedBeforeAired"]


# ------------------------------------------------------------------- ISBNs

def isbn13(stem):
    digits = [int(c) for c in stem]
    check = (10 - sum(d * (3 if i % 2 else 1) for i, d in enumerate(digits)) % 10) % 10
    return stem + str(check)


def test_isbn_group_and_several_isbns_are_listed(app):
    stem = "{:06d}".format(int(uuid.uuid4().hex[:5], 16) % 10**6)
    with tx(app):
        _, it_ed = new_book(app, uniq("Made-up novel"), "ita")
        _, en_ed = new_book(app, uniq("Made-up essay"), "eng")
        _, la_ed = new_book(app, uniq("Made-up classic"), "lat")
        for ed, isbn in ((it_ed, isbn13("978030" + stem)), (it_ed, isbn13("978880" + stem)),
                         (en_ed, isbn13("978031" + stem)), (la_ed, isbn13("978881" + stem))):
            app.execute("INSERT INTO catalog.external_id (provider, value, edition_id) VALUES ('isbn13', %s, %s)", (isbn, ed))
    assert datafix.isbn_group("9788804000000") == ("ita",) and datafix.isbn_group("9791200000000") == ("ita",)
    assert datafix.isbn_group("9786000000000") is None
    mis = {r["id"]: r for r in datafix.isbn_language_mismatches(app)}
    assert it_ed in mis and mis[it_ed]["group"] == "eng" and en_ed not in mis and la_ed not in mis
    out = datafix.check(app, **quiet)
    assert it_ed in out["isbnLanguage"] and it_ed in out["severalIsbns"] and en_ed not in out["severalIsbns"]


# ------------------------------------------------------------ extra editions

def book_with_cwa(conn, extra=1):
    """A book whose primary edition is CWA's, with `extra` second editions the Yamtrack import added."""
    with tx(conn, source="yamtrack", client="importer"):
        item, primary = new_book(conn, uniq("Made-up memoir"))
        add_entry(conn, item)
        n = str(int(uuid.uuid4().hex[:7], 16))
        conn.execute("INSERT INTO catalog.external_id (provider, value, edition_id, source) VALUES ('cwa_book', %s, %s, 'cwa')",
                     (n, primary))
        eds = []
        for k in range(extra):
            ed = conn.execute("INSERT INTO catalog.edition (work_id, title, is_primary) VALUES (%s, %s, false) RETURNING id",
                              (item, uniq("Altra edizione"))).fetchone()["id"]
            conn.execute("INSERT INTO catalog.external_id (provider, value, edition_id) VALUES ('yamtrack_item', %s, %s)",
                         (n + str(k), ed))
            conn.execute("INSERT INTO catalog.external_id (provider, value, edition_id) VALUES ('openlibrary_edition', %s, %s)",
                         ("OL{}{}M".format(n, k), ed))
            eds.append(ed)
    return item, primary, eds


def test_extra_editions_listed_kept_when_used_and_deleted_as_the_owners(app):
    item, primary, (free, read) = book_with_cwa(app, extra=2)
    with tx(app):
        app.execute("INSERT INTO library.consumption (item_id, edition_id, state, ended_on, ended_precision, source)"
                    " VALUES (%s, %s, 'completed', '2019-01-01', 'year', 'owner')", (item, read))
    _, _, (other,) = book_with_cwa(app)
    with tx(app):                                                    # a book without a CWA edition: not touched
        _, solo = new_book(app, uniq("Made-up poems"))
    rows = {r["id"]: r for r in datafix.extra_editions(app)}
    assert rows[free]["why_not"] == [] and rows[read]["why_not"] == ["a reading names it"] and other in rows
    assert primary not in rows and solo not in rows
    assert set(datafix.drop_extra_editions(app, **quiet)) >= {free, other}      # dry run
    done = datafix.drop_extra_editions(app, ids=[free, read, primary], apply=True, **quiet)
    assert done == [free]
    gone = app.execute("SELECT deleted_at IS NOT NULL AS gone FROM catalog.edition WHERE id = %s", (free,)).fetchone()
    assert gone["gone"] and not app.execute("SELECT 1 AS x FROM catalog.external_id WHERE edition_id = %s", (free,)).fetchone()
    for ed in (read, other, primary):
        assert app.execute("SELECT deleted_at IS NULL AS live FROM catalog.edition WHERE id = %s", (ed,)).fetchone()["live"]
    au = app.execute("SELECT source, client FROM audit.change WHERE table_name = 'catalog.edition' AND op = 'U'"
                     " AND row_key = jsonb_build_object('id', %s::bigint)", (free,)).fetchone()
    assert au["source"] == "owner" and au["client"] == datafix.EDITIONS_CLIENT
    pid = app.execute("SELECT public_id::text AS p FROM catalog.media_item WHERE id = %s", (item,)).fetchone()["p"]
    assert len(queries.detail(app, pid)["otherEditions"]) == 1


def fake_snapshot(tmp_path, cwa):
    """Yamtrack moved a made-up book's entry from item 10 to item 11 (D25); CWA record 500 is item 11's copy."""
    def item(i, title):
        return {"id": i, "title": title, "media_type": "book", "source": "manual", "media_id": str(uuid.UUID(int=i)),
                "image": ""}
    book = {"id": 10, "item_id": 11, "status": "Completed", "score": None, "notes": "", "created_at": "2026-01-02 10:00:00",
            "start_date": None, "end_date": "2025-12-31 00:00:00", "progress": None, "progressed_at": None}
    rec = {"id": 500, "title": "Made-up title", "languages": ["ita"], "custom": {}, "tags": [], "pubdate": None,
           "publishers": [], "comments": None, "uuid": None, "identifiers": {}, "authors": [{"name": "Ada Inventa",
           "sort": "Inventa, Ada"}], "path": "Ada Inventa/Made-up title (500)", "has_cover": False, "data": [],
           "timestamp": "2026-01-01 09:00:00", "checksums": []}
    return sources.Snapshot(
        root=str(tmp_path), yt_items={10: item(10, "Made-up title, old"), 11: item(11, "Made-up title")},
        yt_books={10: book}, yt_history=[], yt_user_count=1, cwa={500: rec} if cwa else {}, cwa_app_counts={},
        links={"500": {"media": {"source": "manual", "media_id": str(uuid.UUID(int=11))}}} if cwa else {},
        apple_applied={}, apple_keep=[], apple_cache={}, search_cache={}, cwa_migration={}, sync_state={},
        owner_covers={}, files={})


@pytest.mark.parametrize("cwa,editions", [(True, 1), (False, 2)])
def test_plan_adds_a_replaced_yamtrack_edition_only_without_a_cwa_one(tmp_path, cwa, editions):
    p = plan.build(fake_snapshot(tmp_path, cwa))
    (w,) = p["works"]
    assert len(w["editions"]) == editions
    (sup,) = p["report"].items["superseded"]
    assert sup["item"] == 10 and sup["edition"] == ("not added: the book has a CWA edition" if cwa else "added")


# ---------------------------------------------------- CWA rows, leftovers

def cwa_book(conn, locked=False, path=None):
    """A book imported with a CWA file row (and its KOReader id), as the import leaves it; with `path`, the row
    describes that file (its checksums), else a made-up one."""
    with tx(conn, source="cwa", client="importer"):
        item, ed = new_book(conn, uniq("Made-up atlas"))
        add_entry(conn, item)
        sha = files.sha256_file(path) if path else uuid.uuid4().hex * 2
        md5 = files.kosync_partial_md5(str(path)) if path else uuid.uuid4().hex
        fid = conn.execute("INSERT INTO catalog.edition_file (edition_id, format, storage, rel_path, size_bytes, sha256,"
                           " kosync_md5) VALUES (%s, 'epub', 'cwa', %s, 10, %s, %s) RETURNING id",
                           (ed, "Someone/Book ({})/book.epub".format(sha[:6]), sha, md5)).fetchone()["id"]
    if locked:
        with tx(conn):
            conn.execute("UPDATE catalog.media_item SET locked = true WHERE id = %s", (item,))
    pid = conn.execute("SELECT public_id::text AS p FROM catalog.media_item WHERE id = %s", (item,)).fetchone()["p"]
    return item, ed, pid, fid, md5


def epub(tmp_path):
    import zipfile
    path = tmp_path / (uuid.uuid4().hex + ".epub")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        z.writestr("META-INF/container.xml", "<container/>")
        z.writestr("a.html", uuid.uuid4().hex * 50)
    return path


def test_an_uploaded_file_retires_the_cwa_row_and_keeps_its_reading_position(app, tmp_path):
    from medialib.feeds import kosync
    item, ed, pid, fid, md5 = cwa_book(app, locked=True)
    path = epub(tmp_path)
    writes.attach_file(app, OWNER, pid, str(path), files.sha256_file(path), str(tmp_path))
    live_files = app.execute("SELECT storage FROM catalog.edition_file WHERE edition_id = %s AND deleted_at IS NULL",
                             (ed,)).fetchall()
    assert [f["storage"] for f in live_files] == ["store"]
    assert [f["storage"] for f in queries.detail(app, pid)["files"]] == ["store"]
    assert kosync.book_for(app, md5)["item_id"] == item               # the CWA copy's position still finds the book


def test_uploading_the_very_file_cwa_had_stores_it_and_retires_the_cwa_row(app, tmp_path):
    from medialib.feeds import kosync
    path = epub(tmp_path)
    copy = tmp_path / "copy.epub"
    copy.write_bytes(path.read_bytes())
    item, ed, pid, fid, md5 = cwa_book(app, locked=True, path=path)
    sha = files.sha256_file(path)
    writes.attach_file(app, OWNER, pid, str(path), sha, str(tmp_path))
    live = app.execute("SELECT storage, sha256 FROM catalog.edition_file WHERE edition_id = %s AND deleted_at IS NULL",
                       (ed,)).fetchall()
    assert [(f["storage"], f["sha256"]) for f in live] == [("store", sha)]
    assert app.execute("SELECT deleted_at IS NOT NULL AS gone FROM catalog.edition_file WHERE id = %s", (fid,)).fetchone()["gone"]
    assert kosync.book_for(app, md5)["item_id"] == item
    _, _, other, _, _ = cwa_book(app)                                  # the same file on another book is still refused
    with pytest.raises(writes.BadRequest, match="already in the library"):
        writes.attach_file(app, OWNER, other, str(copy), sha, str(tmp_path))


def test_adopt_files_sets_aside_cwa_rows_an_upload_replaced(cfg, app, tmp_path):
    from medialib import adopt
    item, ed, pid, fid, md5 = cwa_book(app, locked=True)
    _, ed2, _, fid2, _ = cwa_book(app, locked=True)                     # no upload: left alone
    with tx(app, client="test"):                                       # an upload from before the rule
        app.execute("INSERT INTO catalog.edition_file (edition_id, format, storage, rel_path, size_bytes, sha256)"
                    " VALUES (%s, 'epub', 'store', %s, 10, %s)", (ed, "files/aa/{}.epub".format(fid), uuid.uuid4().hex * 2))
    lines = []
    adopt.main(cfg, None, apply=False, log=lines.append)
    assert any("would set aside" in x for x in lines)
    assert app.execute("SELECT deleted_at IS NULL AS live FROM catalog.edition_file WHERE id = %s", (fid,)).fetchone()["live"]
    adopt.main(cfg, None, apply=True, log=lambda *_: None)
    state = {r["id"]: r["live"] for r in app.execute(
        "SELECT id, deleted_at IS NULL AS live FROM catalog.edition_file WHERE id = ANY(%s)", ([fid, fid2],)).fetchall()}
    assert state == {fid: False, fid2: True}
    au = app.execute("SELECT source, client FROM audit.change WHERE table_name = 'catalog.edition_file' AND op = 'U'"
                     " AND row_key = jsonb_build_object('id', %s::bigint)", (fid,)).fetchone()
    assert au["source"] == "owner" and au["client"] == "adopt-files"


def person(conn, name, days_old):
    with tx(conn, client="test"):
        pid = conn.execute("INSERT INTO catalog.person (name) VALUES (%s) RETURNING id", (name,)).fetchone()["id"]
        conn.execute("UPDATE catalog.person SET created_at = now() - make_interval(days => %s) WHERE id = %s",
                     (days_old, pid))
    return pid


def test_purge_trash_deletes_people_nobody_credits_and_places_on_old_deleted_collections(app, tmp_path):
    old = person(app, uniq("Nobody Credits"), 40)
    fresh = person(app, uniq("Just Added"), 1)
    credited = person(app, uniq("Still Credited"), 40)
    uncredited_now = person(app, uniq("Just Uncredited"), 40)
    with tx(app):
        item, _ = new_book(app, uniq("Made-up anthology"))
        add_entry(app, item)
        for pos, p in enumerate((credited, uncredited_now), 1):
            app.execute("INSERT INTO catalog.contribution (person_id, role, item_id, position, source)"
                        " VALUES (%s, 'author', %s, %s, 'owner')", (p, item, pos))
    with tx(app):                                                    # an edit removed a credit today: Undo can still need it
        app.execute("DELETE FROM catalog.contribution WHERE person_id = %s", (uncredited_now,))
    pub = app.execute("SELECT public_id::text AS p FROM catalog.media_item WHERE id = %s", (item,)).fetchone()["p"]
    gone_shelf = writes.create_shelf(app, OWNER, {"name": uniq("Old list")})
    new_shelf = writes.create_shelf(app, OWNER, {"name": uniq("New list")})
    for s in (gone_shelf, new_shelf):
        writes.shelf_items(app, OWNER, s, {"add": [pub]})
        writes.delete_shelf(app, OWNER, s)
    with tx(app):
        app.execute("UPDATE library.shelf SET deleted_at = now() - interval '31 days' WHERE public_id = %s", (gone_shelf,))

    def places(s):
        return app.execute("SELECT count(*) AS n FROM library.shelf_item si JOIN library.shelf x ON x.id = si.shelf_id"
                           " WHERE x.public_id = %s", (s,)).fetchone()["n"]

    def people():
        return {r["id"] for r in app.execute("SELECT id FROM catalog.person WHERE id = ANY(%s)",
                                              ([old, fresh, credited, uncredited_now],)).fetchall()}
    lines = []
    writes.purge_trash(app, str(tmp_path), days=30, apply=False, log=lines.append)
    assert any("no one credits" in x for x in lines) and people() == {old, fresh, credited, uncredited_now}
    writes.purge_trash(app, str(tmp_path), days=30, apply=True, log=lambda *_: None)
    assert people() == {fresh, credited, uncredited_now}
    assert places(gone_shelf) == 0 and places(new_shelf) == 1
    au = app.execute("SELECT source, client FROM audit.change WHERE table_name = 'catalog.person' AND op = 'D'"
                     " AND row_key = jsonb_build_object('id', %s::bigint)", (old,)).fetchone()
    assert au["source"] == "owner" and au["client"] == "trash"


def test_purge_trash_with_no_wait_empties_the_trash_and_keeps_people_a_day(app, tmp_path):
    old = person(app, uniq("Nobody Credits"), 2)
    fresh = person(app, uniq("Just Added"), 0)
    item, _, pid, _, _ = cwa_book(app)
    writes.trash_item(app, OWNER, pid)
    writes.purge_trash(app, str(tmp_path), days=0, apply=True, **quiet)
    assert not app.execute("SELECT 1 AS x FROM catalog.media_item WHERE id = %s", (item,)).fetchone()
    left = {r["id"] for r in app.execute("SELECT id FROM catalog.person WHERE id = ANY(%s)", ([old, fresh],)).fetchall()}
    assert left == {fresh}


def test_purge_trash_refuses_a_negative_wait_before_deleting_anything(app, tmp_path):
    from medialib import __main__ as cli
    item, _, pid, _, _ = cwa_book(app)
    writes.trash_item(app, OWNER, pid)
    with pytest.raises(ValueError):
        writes.purge_trash(app, str(tmp_path), days=-1, apply=True, **quiet)
    assert app.execute("SELECT 1 AS x FROM catalog.media_item WHERE id = %s", (item,)).fetchone()
    with pytest.raises(SystemExit) as e:
        cli.main(["purge-trash", "--days", "-1", "--apply"])
    assert e.value.code == 2


def test_app_role_cannot_delete_people_directly(app):
    import psycopg
    p = person(app, uniq("Kept Person"), 40)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with tx(app):
            app.execute("DELETE FROM catalog.person WHERE id = %s", (p,))


# ------------------------------------------------------- the Sync page

def test_sync_page_shows_notes_of_purged_items_and_unknown_documents(app, tmp_path):
    item, ed, pid, fid, md5 = cwa_book(app)
    note = uuid.uuid4().hex
    app.execute("INSERT INTO sync.joplin_note (note_id, updated_time, title, kind, state, item_id)"
                " VALUES (%s, '1', %s, 'book', 'synced', %s)", (note, uniq("Made-up review"), item))
    stray = uuid.uuid4().hex
    for doc in (md5, stray):
        app.execute("INSERT INTO sync.kosync_position (document, progress, percentage, device) VALUES (%s, '', 0.1, 'x')",
                    (doc,))
    docs = {d["document"]: d for d in queries.reading_apps(app)["documents"]}
    assert docs[md5]["unknownFile"] is False and docs[stray]["unknownFile"] is True
    writes.trash_item(app, OWNER, pid)
    writes.purge_now(app, OWNER, pid, str(tmp_path))
    deleted = {d["title"]: d for d in queries.reading_apps(app)["joplin"]["deleted"]}
    title = app.execute("SELECT title FROM sync.joplin_note WHERE note_id = %s", (note,)).fetchone()["title"]
    assert "deleted for good" in deleted[title]["problem"] and deleted[title]["kind"] == "book"


# ------------------------------------------------------------ retired files

def stored_book(conn, media_dir):
    """A book with two stored builds: an older one retired (its KOReader id an alias, as a nightly build leaves
    it) and the live one; both files on disk."""
    import os
    with tx(conn, client="test"):
        item, ed = new_book(conn, uniq("Made-up read-along"))
        add_entry(conn, item)
    out = []
    for _ in range(2):
        sha, md5 = uuid.uuid4().hex * 2, uuid.uuid4().hex
        rel = "files/{}/{}.epub".format(sha[:2], sha)
        os.makedirs(os.path.join(media_dir, os.path.dirname(rel)), exist_ok=True)
        with open(os.path.join(media_dir, rel), "wb") as fh:
            fh.write(b"x" * 10)
        with tx(conn, client="test"):
            fid = conn.execute("INSERT INTO catalog.edition_file (edition_id, format, storage, rel_path, size_bytes,"
                               " sha256, kosync_md5) VALUES (%s, 'epub', 'store', %s, 10, %s, %s) RETURNING id",
                               (ed, rel, sha, md5)).fetchone()["id"]
        out.append({"id": fid, "rel": rel, "md5": md5})
    old, new = out
    with tx(conn, client="test"):
        conn.execute("UPDATE catalog.edition_file SET deleted_at = now() WHERE id = %s", (old["id"],))
        conn.execute("INSERT INTO catalog.document_alias (document, edition_id, edition_file_id, source)"
                     " VALUES (%s, %s, %s, 'owner')", (old["md5"], ed, old["id"]))
    return item, ed, old, new


def file_row(conn, fid):
    return conn.execute("SELECT id FROM catalog.edition_file WHERE id = %s", (fid,)).fetchone()


def test_retired_files_listed_then_deleted_as_the_owners_keeping_the_reading_id(app, tmp_path):
    import os
    from medialib.feeds import kosync
    item, ed, old, new = stored_book(app, str(tmp_path))
    assert datafix.retired_files(app, days=30, edition=ed) == []          # retired today: the wait keeps it
    assert [r["id"] for r in datafix.retired_files(app, days=0, edition=ed)] == [old["id"]]
    assert datafix.drop_retired_files(app, str(tmp_path), days=0, edition=ed, **quiet) == [old["id"]]   # dry run
    assert file_row(app, old["id"]) and os.path.exists(tmp_path / old["rel"])
    done = datafix.drop_retired_files(app, str(tmp_path), ids=[old["id"], new["id"]], days=0, edition=ed,
                                      apply=True, **quiet)
    assert done == [old["id"]]                                            # the live file does not fit the rule
    assert file_row(app, old["id"]) is None and not os.path.exists(tmp_path / old["rel"])
    assert file_row(app, new["id"]) and os.path.exists(tmp_path / new["rel"])
    alias = app.execute("SELECT edition_id, edition_file_id FROM catalog.document_alias WHERE document = %s",
                        (old["md5"],)).fetchone()
    assert alias["edition_id"] == ed and alias["edition_file_id"] is None
    assert kosync.book_for(app, old["md5"])["item_id"] == item            # the old build's position finds the book
    au = app.execute("SELECT source, client FROM audit.change WHERE table_name = 'catalog.edition_file' AND op = 'D'"
                     " AND row_key = jsonb_build_object('id', %s::bigint)", (old["id"],)).fetchone()
    assert au["source"] == "owner" and au["client"] == datafix.RETIRED_CLIENT
    assert datafix.drop_retired_files(app, str(tmp_path), days=0, edition=ed, apply=True, **quiet) == []


def test_a_retired_file_without_an_alias_leaves_its_reading_id_as_one(app, tmp_path):
    item, ed, old, new = stored_book(app, str(tmp_path))
    with tx(app, client="test"):
        app.execute("DELETE FROM catalog.document_alias WHERE document = %s", (old["md5"],))
    datafix.drop_retired_files(app, str(tmp_path), days=0, edition=ed, apply=True, **quiet)
    alias = app.execute("SELECT edition_id, edition_file_id, source FROM catalog.document_alias WHERE document = %s",
                        (old["md5"],)).fetchone()
    assert alias == {"edition_id": ed, "edition_file_id": None, "source": "owner"}


def test_a_retired_file_whose_bytes_a_live_row_uses_stays_on_disk(app, tmp_path):
    import os
    item, ed, old, new = stored_book(app, str(tmp_path))
    with tx(app, client="test"):                                          # the live row points at the same path
        app.execute("UPDATE catalog.edition_file SET rel_path = %s WHERE id = %s", (old["rel"], new["id"]))
    datafix.drop_retired_files(app, str(tmp_path), days=0, edition=ed, apply=True, **quiet)
    assert file_row(app, old["id"]) is None and os.path.exists(tmp_path / old["rel"])


def test_the_database_refuses_to_purge_a_live_file_or_a_hard_delete_by_the_app(app, tmp_path):
    from test_schema import sqlstate
    item, ed, old, new = stored_book(app, str(tmp_path))
    with sqlstate("ML002", "not a retired file"):
        with tx(app, client="test"):
            app.execute("SELECT path FROM catalog.purge_retired_file(%s)", (new["id"],))
    with sqlstate("42501"):
        with tx(app, client="test"):
            app.execute("DELETE FROM catalog.edition_file WHERE id = %s", (old["id"],))
    assert file_row(app, new["id"]) and file_row(app, old["id"])


def test_retired_files_refuses_a_negative_wait(app):
    with pytest.raises(ValueError):
        datafix.retired_files(app, days=-1)
