"""Dates, the status a date or a season gives, and Undo (D93): no reading or watch after today; a date read wins over
To read / Reading in Edit mode; no more episodes than a season has; a series Watched or Abandoned by its seasons;
Undo of a section's and a reading's delete; an Undo refused when what it puts back changed since; the trash's
routes. Made-up items only."""
import datetime
import json
import uuid

import pytest

from conftest import add_entry, new_book, tx
from medialib import db, screen


def uniq(t):
    return "{} {}".format(t, uuid.uuid4().hex[:6])


@pytest.fixture(scope="module")
def web(cfg, tmp_path_factory):
    import test_web
    gen = test_web.site.__wrapped__(cfg, tmp_path_factory)
    s = next(gen)
    yield s
    next(gen, None)


@pytest.fixture
def c(web):
    from test_web import Client
    return Client(web).unlock()


def pid_of(conn, item):
    return str(conn.execute("SELECT public_id FROM catalog.media_item WHERE id = %s", (item,)).fetchone()["public_id"])


def item_of(conn, pid):
    return conn.execute("SELECT id FROM catalog.media_item WHERE public_id = %s", (pid,)).fetchone()["id"]


def book(app, status="planned"):
    with tx(app, source="yamtrack"):
        item, _ = new_book(app, uniq("Made-up book"))
        add_entry(app, item, status)
    return pid_of(app, item)


def series(app, aired, episodes=6, status="planned"):
    """A made-up series with seasons 1..n first aired on `aired` (None: not known yet), in the library."""
    with tx(app, source="tmdb"):
        item = app.execute("INSERT INTO catalog.media_item (kind, title) VALUES ('series', %s) RETURNING id",
                           (uniq("Made-up series"),)).fetchone()["id"]
        app.execute("INSERT INTO catalog.series (item_id) VALUES (%s)", (item,))
        for n, d in enumerate(aired, 1):
            screen.season_row(app, item, {"number": n, "air_date": d, "episodes": episodes})
        db.set_source(app, "owner")
        add_entry(app, item, status)
    return pid_of(app, item)


def detail(c, pid):
    s, d = c.call("GET", "api/items/" + pid)
    assert s == 200, d
    return d


def finished(d):
    return sorted((r["ended"] for r in d["readings"] if r["state"] == "completed"), key=str)


def last_reason(app, table, key):
    return app.execute("SELECT reason FROM audit.change WHERE table_name = %s AND row_key = %s::jsonb ORDER BY id DESC LIMIT 1",
                       (table, json.dumps(key))).fetchone()["reason"]


# ------------------------------------------------------------------ no dates after today

def test_no_reading_or_watch_after_today(c, app):
    pid = book(app)
    today = datetime.date.today()
    later, tomorrow = (today + datetime.timedelta(days=3)).isoformat(), (today + datetime.timedelta(days=1)).isoformat()
    s, e = c.call("POST", "api/items/" + pid + "/readings", {"state": "completed", "ended": later})
    assert s == 400 and e["error"] == "finished cannot be in the future"
    s, e = c.call("POST", "api/items/" + pid + "/readings", {"state": "in_progress", "started": later})
    assert s == 400 and e["error"] == "started cannot be in the future"
    for date in (later, str(today.year + 1), "{}-{:02d}".format(today.year + 1, today.month)):
        s, e = c.call("POST", "api/items/" + pid + "/status", {"status": "completed", "date": date})
        assert s == 400 and e["error"] == "date cannot be in the future", date
    assert detail(c, pid)["readings"] == []
    s, d = c.call("POST", "api/items/" + pid + "/readings", {"state": "completed", "ended": tomorrow})   # a day to spare
    assert s == 200 and d["status"] == "completed"
    rid = d["readings"][0]["id"]
    s, e = c.call("PATCH", "api/readings/" + rid, {"ended": later})
    assert s == 400 and "future" in e["error"]
    assert c.call("PATCH", "api/readings/" + rid, {"ended": str(today.year)})[0] == 200          # this year: its start
    s, r = c.call("POST", "api/items/batch", {"rows": [{"id": pid, "ended": later}]})
    assert s == 200 and r["done"] == 0 and "future" in r["errors"][0]["error"]
    s, r = c.call("POST", "api/bulk", {"items": [pid], "action": "edit", "fields": {"ended": later}})
    assert s == 200 and r["done"] == 0 and "future" in r["errors"][0]["error"]
    assert finished(detail(c, pid)) == [str(today.year) + "-01-01"]


# ------------------------------------------------------------------ date read wins (Edit mode, Edit all)

def test_a_date_read_wins_over_to_read_and_reading(c, app):
    planned = [book(app) for _ in range(3)]
    reading = [book(app) for _ in range(2)]
    for pid in reading:
        assert c.call("POST", "api/items/" + pid + "/status", {"status": "in_progress", "date": "2023-01-01"})[0] == 200
    abandoned, read = book(app), book(app)
    assert c.call("POST", "api/items/" + abandoned + "/status", {"status": "dropped", "date": "2022-05"})[0] == 200
    assert c.call("POST", "api/items/" + read + "/status", {"status": "completed", "date": "2020-01-02"})[0] == 200
    rows = [{"id": planned[0], "ended": "2023-04-05", "status": "completed"},
            {"id": planned[1], "ended": "2023-04-05"},
            {"id": planned[2], "ended": "2023-04-05", "status": "planned"},        # shown as To read: the date wins
            {"id": reading[0], "ended": "2023-02-03"},
            {"id": reading[1], "ended": "2023-02-03", "status": "completed"},
            {"id": abandoned, "ended": "2023-02-03"},                               # no status: Abandoned stays
            {"id": read, "ended": "2023", "status": "planned"}]
    s, r = c.call("POST", "api/items/batch", {"rows": rows})
    assert s == 200 and r["done"] == len(rows), r["errors"]
    for pid in planned:
        d = detail(c, pid)
        assert d["status"] == "completed" and finished(d) == ["2023-04-05"] and len(d["readings"]) == 1, pid
    for pid in reading:                     # the open reading finishes on that date: no second one
        d = detail(c, pid)
        assert d["status"] == "completed" and len(d["readings"]) == 1, d["readings"]
        assert (d["readings"][0]["started"], d["readings"][0]["ended"]) == ("2023-01-01", "2023-02-03")
    d = detail(c, abandoned)
    assert d["status"] == "dropped" and finished(d) == ["2023-02-03"]
    d = detail(c, read)
    assert d["status"] == "completed" and finished(d) == ["2023-01-01"] and len(d["readings"]) == 1
    # a date before the open reading started is of an earlier reading: the open one goes on (Read finishes it today)
    later = [book(app) for _ in range(2)]
    for pid in later:
        assert c.call("POST", "api/items/" + pid + "/status", {"status": "in_progress", "date": "2023-01-01"})[0] == 200
    s, r = c.call("POST", "api/items/batch", {"rows": [{"id": later[0], "ended": "2022-05-06"},
                                                         {"id": later[1], "ended": "2022-05-06", "status": "completed"}]})
    assert s == 200 and r["done"] == 2, r["errors"]
    d = detail(c, later[0])
    assert d["status"] == "in_progress" and finished(d) == ["2022-05-06"] and len(d["readings"]) == 2
    d = detail(c, later[1])
    assert d["status"] == "completed" and finished(d) == ["2022-05-06", datetime.date.today().isoformat()]
    # Edit all… the same
    other = book(app)
    s, r = c.call("POST", "api/bulk", {"items": [other], "action": "edit", "fields": {"ended": "2021-06-07", "status": "planned"}})
    assert s == 200 and r["done"] == 1
    d = detail(c, other)
    assert d["status"] == "completed" and finished(d) == ["2021-06-07"]


def test_a_date_read_on_one_to_read_again_is_a_new_reading(c, app):
    """Read once, then To read again: a date read is of a new reading on that date (the earlier one stays), Read
    with or without the status sent, and no reading dated today."""
    again = [book(app) for _ in range(3)]
    for pid in again:
        assert c.call("POST", "api/items/" + pid + "/status", {"status": "completed", "date": "2020-01-02"})[0] == 200
        assert c.call("POST", "api/items/" + pid + "/status", {"status": "planned"})[0] == 200
    s, r = c.call("POST", "api/items/batch", {"rows": [{"id": again[0], "ended": "2023-04-05", "status": "completed"},
                                                         {"id": again[1], "ended": "2023-04-05"}]})
    assert s == 200 and r["done"] == 2, r["errors"]
    s, r = c.call("POST", "api/bulk", {"items": [again[2]], "action": "edit", "fields": {"ended": "2023-04-05"}})
    assert s == 200 and r["done"] == 1, r
    for pid in again:
        d = detail(c, pid)
        assert d["status"] == "completed" and finished(d) == ["2020-01-02", "2023-04-05"], d["readings"]
        assert len(d["readings"]) == 2


# ------------------------------------------------------------------ episodes

def test_no_more_episodes_than_the_season_has(c, app):
    pid = series(app, ["2020-01-01"], episodes=6)
    s, e = c.call("POST", "api/items/" + pid + "/readings", {"state": "completed", "season": 1, "episodes": 60, "ended": "2021"})
    assert s == 400 and e["error"] == "season 1 has only 6 episodes"
    s, d = c.call("POST", "api/items/" + pid + "/readings", {"state": "completed", "season": 1, "episodes": 6, "ended": "2021"})
    assert s == 200
    rid = d["readings"][0]["id"]
    s, e = c.call("PATCH", "api/readings/" + rid, {"episodes": 7})
    assert s == 400 and "only 6" in e["error"]
    assert c.call("PATCH", "api/readings/" + rid, {"episodes": 5})[0] == 200
    s, d = c.call("POST", "api/items/" + pid + "/readings", {"state": "completed", "season": 2, "episodes": 60, "ended": "2022"})
    assert s == 200                         # season 2's count is not known


# ------------------------------------------------------------------ a series' status from its seasons

def test_a_series_is_watched_or_abandoned_by_its_seasons(c, app):
    pid = series(app, ["2015-01-01", "2016-01-01", "2024-03-01", None])
    s, d = c.call("POST", "api/items/" + pid + "/readings", {"state": "completed", "season": 1, "ended": "2023-05"})
    assert s == 200 and d["status"] == "dropped"           # season 2 had aired and was skipped
    s, d = c.call("POST", "api/items/" + pid + "/readings", {"state": "completed", "season": 2, "ended": "2023-06-01"})
    assert s == 200 and d["status"] == "completed"         # season 3 aired after the last watch: a new one
    s2 = next(r["id"] for r in d["readings"] if r["season"] == 2)
    assert c.call("DELETE", "api/readings/" + s2)[0] == 200
    assert detail(c, pid)["status"] == "dropped"
    item = next(i for i in c.call("GET", "api/library")[1]["items"] if i["id"] == pid)
    assert item["seasonsAired"] == 3 and item["seasonWatches"]["done"] == 1   # season 4 has no air date yet
    # a watch of the whole series covers the seasons aired by its end
    whole = series(app, ["2015-01-01", "2016-01-01"])
    s, d = c.call("POST", "api/items/" + whole + "/readings", {"state": "completed", "ended": "2023"})
    assert s == 200 and d["status"] == "completed"
    # one the owner abandoned (a dropped watch) stays Abandoned
    gave_up = series(app, ["2015-01-01", "2016-01-01"])
    assert c.call("POST", "api/items/" + gave_up + "/status", {"status": "dropped", "date": "2023"})[0] == 200
    s, d = c.call("POST", "api/items/" + gave_up + "/readings", {"state": "completed", "season": 2, "ended": "2023-02"})
    assert s == 200 and d["status"] == "dropped"
    # Watched set by hand stays (a watch of the whole series, today)
    s, d = c.call("POST", "api/items/" + pid + "/status", {"status": "completed"})
    assert s == 200 and d["status"] == "completed"
    undated = series(app, [None, None])
    lib = c.call("GET", "api/library")[1]["items"]
    assert next(i for i in lib if i["id"] == undated)["seasonsAired"] is None      # not known: the page counts seasons
    assert all(i["seasonsAired"] is None for i in lib if i["kind"] == "book")


class NoStore:
    def fetch(self, url):
        from medialib.covers import CoverError
        raise CoverError("no network in tests")


def test_the_watch_import_follows_the_season_rule(cfg, app, tmp_path):
    from medialib.importer import watch
    title, tmdb_id = uniq("Made-up drama"), 990_000 + uuid.uuid4().int % 9999
    details = {"id": tmdb_id, "name": title, "original_name": title, "original_language": "en",
               "first_air_date": "2011-01-01", "number_of_seasons": 3, "number_of_episodes": 30, "genres": [],
               "poster_path": None, "external_ids": {}, "seasons": [
                   {"season_number": n, "name": "Season {}".format(n), "episode_count": 10, "air_date": "201{}-01-01".format(n)}
                   for n in (1, 2, 3)]}
    path = tmp_path / "watch.json"
    path.write_text(json.dumps({"format": "medialib-watch", "version": 1, "items": [
        {"kind": "series", "tmdb": details, "status": "completed",
         "watches": [{"season": 1, "state": "completed", "ended": "2023-06-20", "episodes": 10, "source": "owner"}]}]}))

    def run():
        return watch.run(cfg, str(path), apply=True, out_dir=str(tmp_path), log=lambda *_: None, conn=app, store=NoStore())
    assert not run()["failed"]
    item = app.execute("SELECT id FROM catalog.media_item WHERE title = %s", (title,)).fetchone()["id"]
    assert app.execute("SELECT status FROM library.entry WHERE item_id = %s", (item,)).fetchone()["status"] == "dropped"
    again = run()
    assert not again["results"][0]["changes"]


def test_series_status_command_lists_then_changes(cfg, app, capsys):
    """The rows saved before the rule: a dry run lists them, --apply changes them through the audited write path."""
    from medialib import __main__ as cli, seasons
    with tx(app, source="tmdb"):
        item = app.execute("INSERT INTO catalog.media_item (kind, title) VALUES ('series', %s) RETURNING id",
                           (uniq("Made-up saga"),)).fetchone()["id"]
        app.execute("INSERT INTO catalog.series (item_id) VALUES (%s)", (item,))
        for n, d in ((1, "2015-01-01"), (2, "2016-01-01"), (3, "2030-01-01")):
            screen.season_row(app, item, {"number": n, "air_date": d})
        db.set_source(app, "owner")
        add_entry(app, item, "completed")
        app.execute("INSERT INTO library.consumption (item_id, season_id, state, ended_on, ended_precision, source)"
                    " VALUES (%s, %s, 'completed', '2023-01-01', 'day', 'owner')", (item, screen.season_id(app, item, 1)))
    pid = pid_of(app, item)
    assert cli.main(["--db", cfg.db_name, "series-status"]) == 0
    out = capsys.readouterr().out
    line = next(x for x in out.splitlines() if pid in x)
    assert line.startswith("would change") and "Watched -> Abandoned" in line and "season 2 " in line
    assert "dry run" in out
    assert app.execute("SELECT status FROM library.entry WHERE item_id = %s", (item,)).fetchone()["status"] == "completed"
    lines = []
    assert seasons.fix(app, apply=True, log=lines.append) >= 1
    assert any(pid in x and x.startswith("changed") for x in lines)
    e = app.execute("SELECT status, provenance FROM library.entry WHERE item_id = %s", (item,)).fetchone()
    assert e["status"] == "dropped" and e["provenance"]["status"]["src"] == "owner"
    a = app.execute("SELECT client, reason FROM audit.change WHERE table_name = 'library.entry' AND row_key = %s::jsonb"
                    " ORDER BY id DESC LIMIT 1", (json.dumps({"item_id": item}),)).fetchone()
    assert a["client"] == "series-status" and "D93" in a["reason"]
    lines = []
    seasons.fix(app, log=lines.append)
    assert not any(pid in x for x in lines)


# ------------------------------------------------------------------ Undo of deletes

def test_delete_section_has_an_undo(c, app):
    a, b, t = book(app), book(app), book(app)
    sid = c.call("POST", "api/sections", {"name": uniq("Made-up shelf")})[1]["id"]
    assert c.call("POST", "api/bulk", {"items": [a, b, t], "action": "section", "section": sid})[1]["done"] == 3
    assert c.call("POST", "api/items/" + t + "/trash")[0] == 200
    s, r = c.call("DELETE", "api/sections/" + sid)
    assert s == 200 and set(r["items"]) == {a, b, t} and r["deletedAt"]
    lib = c.call("GET", "api/library")[1]
    assert sid not in [x["id"] for x in lib["sections"]] and {i["section"] for i in lib["items"] if i["id"] in (a, b)} == {None}
    s, e = c.call("POST", "api/sections/" + sid + "/restore", {"items": r["items"], "expect": r["deletedAt"]})
    assert s == 200, e
    lib = c.call("GET", "api/library")[1]
    assert sid in [x["id"] for x in lib["sections"]] and {i["section"] for i in lib["items"] if i["id"] in (a, b)} == {sid}
    assert c.call("POST", "api/items/" + t + "/restore")[0] == 200            # the one in the trash went back too
    assert next(i for i in c.call("GET", "api/library")[1]["items"] if i["id"] == t)["section"] == sid
    sec = app.execute("SELECT id FROM library.section WHERE public_id = %s", (sid,)).fetchone()["id"]
    assert last_reason(app, "library.section", {"id": sec}) == "undo"
    assert c.call("POST", "api/sections/" + sid + "/restore", {"items": []})[0] == 404        # it is not deleted
    # changed since: moved into another section, or deleted again later
    first = r
    s, r = c.call("DELETE", "api/sections/" + sid)
    other = c.call("POST", "api/sections", {"name": uniq("Made-up other")})[1]["id"]
    assert c.call("POST", "api/bulk", {"items": [a], "action": "section", "section": other})[1]["done"] == 1
    s, e = c.call("POST", "api/sections/" + sid + "/restore", {"items": r["items"], "expect": r["deletedAt"]})
    assert s == 409 and e["error"] == "Changed elsewhere, not undone"
    s, e = c.call("POST", "api/sections/" + sid + "/restore", {"items": [b], "expect": first["deletedAt"]})
    assert s == 409
    assert sid not in [x["id"] for x in c.call("GET", "api/library")[1]["sections"]]


def test_a_deleted_reading_comes_back(c, app):
    pid = book(app)
    s, d = c.call("POST", "api/items/" + pid + "/readings", {"state": "completed", "ended": "2022-03-04", "note": "kept"})
    rid = d["readings"][0]["id"]
    s, r = c.call("DELETE", "api/readings/" + rid)
    assert s == 200 and r["deletedAt"] and detail(c, pid)["status"] == "planned"
    s, d = c.call("POST", "api/readings/" + rid + "/restore", {"expect": r["deletedAt"]})
    assert s == 200 and d["status"] == "completed" and [x["id"] for x in d["readings"]] == [rid]
    assert d["readings"][0]["note"] == "kept"
    cid = app.execute("SELECT id FROM library.consumption WHERE public_id = %s", (rid,)).fetchone()["id"]
    assert last_reason(app, "library.consumption", {"id": cid}) == "undo"
    assert c.call("POST", "api/readings/" + rid + "/restore", {})[0] == 404                    # not deleted
    first = r
    c.call("DELETE", "api/readings/" + rid)
    s, e = c.call("POST", "api/readings/" + rid + "/restore", {"expect": first["deletedAt"]})
    assert s == 409 and e["error"] == "Changed elsewhere, not undone"
    # a To read status the owner chose stays: the delete did not make it
    keep = book(app)
    d = c.call("POST", "api/items/" + keep + "/readings", {"state": "completed", "ended": "2021"})[1]
    rid2 = d["readings"][0]["id"]
    c.call("POST", "api/items/" + keep + "/readings", {"state": "completed", "ended": "2022"})
    assert c.call("POST", "api/items/" + keep + "/status", {"status": "planned"})[0] == 200        # to read again
    r = c.call("DELETE", "api/readings/" + rid2)[1]
    s, d = c.call("POST", "api/readings/" + rid2 + "/restore", {"expect": r["deletedAt"]})
    assert s == 200 and d["status"] == "planned" and len(d["readings"]) == 2
    # a reading set aside by "to read" comes back with its progress
    aside = book(app)
    d = c.call("POST", "api/items/" + aside + "/status", {"status": "in_progress", "date": "2024-01-01"})[1]
    rid3 = d["readings"][0]["id"]
    with tx(app):
        app.execute("UPDATE library.consumption SET progress_pct = 42 WHERE public_id = %s", (rid3,))
    assert c.call("POST", "api/items/" + aside + "/status", {"status": "planned"})[0] == 200
    s, d = c.call("POST", "api/readings/" + rid3 + "/restore", {})
    assert s == 200 and d["status"] == "in_progress" and float(d["readings"][0]["progress"]) == 42


def test_an_undone_reading_delete_puts_back_abandoned_or_read(c, app):
    """The Undo puts back the status the delete changed: Read made Abandoned by it (an abandoned reading left) is Read
    again, and Abandoned made To read is Abandoned again."""
    pid = book(app)
    c.call("POST", "api/items/" + pid + "/readings", {"state": "dropped", "ended": "2019"})
    s, d = c.call("POST", "api/items/" + pid + "/readings", {"state": "completed", "ended": "2021"})
    assert s == 200 and d["status"] == "completed"
    rid = next(x["id"] for x in d["readings"] if x["state"] == "completed")
    s, r = c.call("DELETE", "api/readings/" + rid)
    assert s == 200 and detail(c, pid)["status"] == "dropped"
    s, d = c.call("POST", "api/readings/" + rid + "/restore", {"expect": r["deletedAt"]})
    assert s == 200 and d["status"] == "completed" and len(d["readings"]) == 2
    gave_up = book(app)
    s, d = c.call("POST", "api/items/" + gave_up + "/status", {"status": "dropped", "date": "2022"})
    rid = d["readings"][0]["id"]
    s, r = c.call("DELETE", "api/readings/" + rid)
    assert s == 200 and detail(c, gave_up)["status"] == "planned"
    s, d = c.call("POST", "api/readings/" + rid + "/restore", {"expect": r["deletedAt"]})
    assert s == 200 and d["status"] == "dropped"


def test_a_drag_with_a_member_in_the_trash(c, app):
    """The page counts the members it shows; one in the trash keeps its place, and the drag's Undo goes through."""
    a, x, b, d = book(app), book(app), book(app), book(app)
    sid = c.call("POST", "api/shelves", {"name": uniq("Made-up collection")})[1]["id"]
    assert c.call("POST", "api/shelves/" + sid + "/items", {"add": [a, x, b, d]})[0] == 200
    assert c.call("POST", "api/items/" + x + "/trash")[0] == 200
    before = c.call("POST", "api/shelves/" + sid + "/items", {})[1]["items"]
    assert before == [a, b, d]
    s, r = c.call("POST", "api/shelves/" + sid + "/move", {"item": a, "to": 2})            # a dragged before d
    assert s == 200 and r["items"] == [b, a, d]
    shown = next(s_ for s_ in c.call("GET", "api/library")[1]["shelves"] if s_["id"] == sid)["items"]
    assert shown == [b, a, d]
    s, r = c.call("POST", "api/shelves/" + sid + "/move", {"item": d, "to": 1})
    assert s == 200 and r["items"] == [d, b, a]
    s, r = c.call("POST", "api/shelves/" + sid + "/order", {"items": before, "expect": [d, b, a]})
    assert s == 200 and r["items"] == before
    s, r = c.call("POST", "api/shelves/" + sid + "/move", {"item": d, "to": 1})
    assert s == 200 and r["items"] == [d, a, b]
    assert c.call("POST", "api/items/" + x + "/restore")[0] == 200
    assert c.call("POST", "api/shelves/" + sid + "/items", {})[1]["items"] == [d, a, b, x]    # its place kept


# ------------------------------------------------------------------ Undo refused when changed since

def test_an_undo_is_refused_when_what_it_puts_back_changed(c, app):
    a, b, x = book(app), book(app), book(app)
    sid = c.call("POST", "api/shelves", {"name": uniq("Made-up collection")})[1]["id"]
    s, r = c.call("POST", "api/shelves/" + sid + "/items", {"add": [a, b, x]})
    before = r["items"]
    after = c.call("POST", "api/shelves/" + sid + "/order", {"items": [b, a, x]})[1]["items"]
    s, r = c.call("POST", "api/shelves/" + sid + "/order", {"items": before, "expect": after})
    assert s == 200 and r["items"] == before
    shelf = app.execute("SELECT id FROM library.shelf WHERE public_id = %s", (sid,)).fetchone()["id"]
    assert last_reason(app, "library.shelf_item", {"shelf_id": shelf, "item_id": item_of(app, b)}) == "undo"
    after = c.call("POST", "api/shelves/" + sid + "/order", {"items": [b, a, x]})[1]["items"]
    assert c.call("POST", "api/shelves/" + sid + "/items", {"remove": [x]})[0] == 200          # another device
    s, e = c.call("POST", "api/shelves/" + sid + "/order", {"items": before, "expect": after})
    assert s == 409 and e["error"] == "Changed elsewhere, not undone"
    assert c.call("POST", "api/shelves/" + sid + "/items", {})[1]["items"] == [b, a]              # x stays out
    # a series' order
    s, g = c.call("POST", "api/groups", {"kind": "book", "name": uniq("Made-up cycle"), "items": [a, b]})
    assert s == 200, g
    before = g["items"]
    after = c.call("POST", "api/groups/" + g["id"] + "/order", {"items": before[::-1]})[1]["items"]
    assert c.call("POST", "api/groups/" + g["id"] + "/items", {"remove": [after[0]]})[0] == 200   # another device
    s, e = c.call("POST", "api/groups/" + g["id"] + "/order", {"items": before, "expect": after})
    assert s == 409 and e["error"] == "Changed elsewhere, not undone"
    assert c.call("POST", "api/groups/" + g["id"] + "/items", {})[1]["items"] == after[1:]
    s, r = c.call("POST", "api/groups/" + g["id"] + "/order", {"items": after[1:], "expect": after[1:]})
    assert s == 200
    # the trash's Undo: refused after a later trash of the same item
    s, r = c.call("POST", "api/items/" + x + "/trash")
    first = r["deletedAt"]
    assert c.call("POST", "api/items/" + x + "/restore", {"expect": first})[0] == 200
    assert last_reason(app, "catalog.media_item", {"id": item_of(app, x)}) == "undo"
    assert c.call("POST", "api/items/" + x + "/trash")[0] == 200
    s, e = c.call("POST", "api/items/" + x + "/restore", {"expect": first})
    assert s == 409 and e["error"] == "Changed elsewhere, not undone"
    s, r = c.call("POST", "api/bulk", {"items": [x], "action": "restore", "expect": {x: first}})
    assert s == 200 and r["done"] == 0 and r["errors"][0]["error"] == "Changed elsewhere, not undone"
    assert c.call("POST", "api/items/" + x + "/restore", {})[0] == 200                         # the Trash page's restore
    s, r = c.call("POST", "api/bulk", {"items": [x, a], "action": "trash"})
    assert s == 200 and set(r["trashed"]) == {x, a}
    s, r = c.call("POST", "api/bulk", {"items": [x, a], "action": "restore", "expect": r["trashed"]})
    assert s == 200 and r["done"] == 2
    hist = detail(c, x)["history"]
    assert any(h.get("reason") == "undo" for h in hist)


# ------------------------------------------------------------------ the trash's routes, by request

def test_trash_routes(web, c, app):
    from test_web import Client
    x = book(app)
    assert Client(web).call("POST", "api/items/" + x + "/trash")[0] == 401                     # locked
    assert Client(web, login="someone@example.test").call("POST", "api/items/" + x + "/trash")[0] == 403
    assert c.call("POST", "api/items/" + x + "/purge")[0] == 404                                # not in the trash
    assert c.call("POST", "api/items/" + x + "/restore")[0] == 404
    s, r = c.call("POST", "api/items/" + x + "/trash")
    assert s == 200 and r["deletedAt"]
    s, t = c.call("GET", "api/trash")
    assert s == 200 and t["days"] == 30 and next(i for i in t["items"] if i["id"] == x)["deletedAt"]
    assert x not in [i["id"] for i in c.call("GET", "api/library")[1]["items"]]
    assert c.call("GET", "api/items/" + x)[0] == 404
    assert c.call("POST", "api/items/" + x + "/trash")[0] == 404                                # already there
    assert c.call("POST", "api/items/" + x + "/restore")[0] == 200
    assert x in [i["id"] for i in c.call("GET", "api/library")[1]["items"]]
    assert c.call("POST", "api/items/" + x + "/trash")[0] == 200
    assert c.call("POST", "api/items/" + x + "/purge")[0] == 200
    assert x not in [i["id"] for i in c.call("GET", "api/trash")[1]["items"]]
    assert c.call("POST", "api/items/" + x + "/restore")[0] == 404                              # gone for good
    assert app.execute("SELECT count(*) AS n FROM catalog.media_item WHERE public_id = %s", (x,)).fetchone()["n"] == 0


def test_only_a_series_is_abandoned_with_a_finished_watch_alone(app):
    """The commit-time check (0036): Abandoned needs a dropped reading, or, for a series, a finished watch."""
    import psycopg
    pid = series(app, ["2015-01-01"])
    item = item_of(app, pid)
    with tx(app):
        app.execute("INSERT INTO library.consumption (item_id, state, ended_on, ended_precision, source)"
                    " VALUES (%s, 'completed', '2020-01-01', 'day', 'owner')", (item,))
        app.execute("UPDATE library.entry SET status = 'dropped' WHERE item_id = %s", (item,))
    b = item_of(app, book(app))
    with pytest.raises(psycopg.errors.IntegrityConstraintViolation):
        with tx(app):
            app.execute("INSERT INTO library.consumption (item_id, state, ended_on, ended_precision, source)"
                        " VALUES (%s, 'completed', '2020-01-01', 'day', 'owner')", (b,))
            app.execute("UPDATE library.entry SET status = 'dropped' WHERE item_id = %s", (b,))
    unwatched = item_of(app, series(app, ["2015-01-01"]))
    with pytest.raises(psycopg.errors.IntegrityConstraintViolation):
        with tx(app):
            app.execute("UPDATE library.entry SET status = 'dropped' WHERE item_id = %s", (unwatched,))
