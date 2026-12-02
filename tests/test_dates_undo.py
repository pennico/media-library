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
    # Edit all… the same
    other = book(app)
    s, r = c.call("POST", "api/bulk", {"items": [other], "action": "edit", "fields": {"ended": "2021-06-07", "status": "planned"}})
    assert s == 200 and r["done"] == 1
    d = detail(c, other)
    assert d["status"] == "completed" and finished(d) == ["2021-06-07"]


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
