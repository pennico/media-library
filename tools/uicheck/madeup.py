#!/usr/bin/env python3
"""A made-up library for the browser checks: a fresh database with no real data in it.

Books on the main shelves (several authors, statuses, languages, two book series, re-reads and two reads in one
year), movies (a TMDB-style film collection and one of the owner's), TV series with seasons and season watches
(one with seasons left), a section of the owner's, the Archive, two collections, and covers drawn here with
Pillow (a coloured rectangle with the title on it). Every name is invented. The items go in through the
console's own write functions (medialib.web.writes), so the database's rules and the audit hold as they do for
the owner's edits.

    .venv/bin/python tools/uicheck/madeup.py --create NAME --media DIR    # keep one (e.g. for --template NAME)
    .venv/bin/python tools/uicheck/madeup.py --drop NAME

run.py --made-up builds one of its own for a run and drops it afterwards (README.md).
"""
import argparse
import io
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
LOGIN = "madeup"

# title, author, language, pages, first published, status, readings, rating, genres, cover
# readings: [(started, finished)] finished ones (a date as YYYY, YYYY-MM or YYYY-MM-DD); status in_progress / paused /
# dropped also gets an open or abandoned reading of its own (below)
BOOKS = [
    ("Lanterns over Brindlemoor", "Olaf Placeholder", "eng", 412, 2011, "completed", [("2019-02-01", "2019-03-02")], 8, ["Fantasy"], True),
    ("The Brindlemoor Ferryman", "Olaf Placeholder", "eng", 388, 2013, "completed", [("2020-05-11", "2020-06-20")], 7, ["Fantasy"], True),
    ("Winter at Brindlemoor", "Olaf Placeholder", "eng", 455, 2016, "in_progress", [], None, ["Fantasy"], True),
    ("Il cartografo di Querrin", "Marta Inventa", "ita", 301, 2008, "completed", [("2023-01-04", "2023-01-29")], 9, ["Historical fiction"], True),
    ("Le sorelle di Querrin", "Marta Inventa", "ita", 276, 2010, "completed", [("2023-03-02", "2023-04-15")], 8, ["Historical fiction"], True),
    ("L'ultimo inverno di Querrin", "Marta Inventa", "ita", 333, 2014, "planned", [], None, ["Historical fiction"], True),
    ("Tamsk Station", "Tomas Madeup", "eng", 198, 1999, "completed", [("2024-01-02", "2024-01-15"), ("2024-11-20", "2024-12-01")], 10, ["Science fiction"], True),
    ("The Ostvale Clockmaker", "Wren Notreal", "eng", 264, 2017, "completed", [("2025-01-20", "2025-02-10")], 7, ["Mystery"], True),
    ("A Lamp for Ostvale", "Wren Notreal", "eng", 320, 2019, "completed", [("2025-10-15", "2025-11-03")], 8, ["Mystery"], True),
    ("Ostvale in Rain", "Wren Notreal", "eng", 290, 2021, "completed", [("2025-06-01", "2025-06-30")], 6, ["Mystery"], False),
    ("Havnen ved Eskmire", "Signe Opdigtet", "dan", 244, 2012, "completed", [("2022-07-01", "2022-07-19")], 7, ["Literary fiction"], True),
    ("Vinterlys over Eskmire", "Signe Opdigtet", "dan", 180, 2015, "planned", [], None, ["Literary fiction"], True),
    ("Die Brücke von Velmora", "Petra Ersatz", "deu", 356, 2005, "completed", [("2021", "2021")], 6, ["Thriller"], True),
    ("Velmora Nights", "Petra Ersatz", "eng", 402, 2009, "dropped", [], None, ["Thriller"], True),
    ("La casa de Corvashire", "Ines Fabricada", "spa", 222, 2018, "completed", [("2022-06", "2022-06")], 8, ["Literary fiction"], True),
    ("Corvashire Letters", "Ines Fabricada", "eng", 160, 2020, "planned", [], None, ["Literary fiction"], True),
    ("The Lunderby Almanac", "Hugo Dummyworth", "eng", 512, 1994, "completed", [("2018-09-01", "2018-11-30")], 9, ["Non-fiction"], True),
    ("Notes from Lunderby", "Hugo Dummyworth", "eng", 144, 2002, "paused", [], None, ["Non-fiction"], True),
    ("Lunderby after Dark", "Hugo Dummyworth", "eng", 233, 2006, "planned", [], None, ["Horror"], False),
    ("Saltvane Arithmetic", "Lior Sampleton", "eng", 288, 2022, "completed", [("2026-01-10", "2026-02-02")], 7, ["Science fiction"], True),
    ("The Quiet Orbit of Tamsk", "Tomas Madeup", "eng", 341, 2004, "completed", [("2017-04-01", "2017-05-01")], 8, ["Science fiction"], True),
    ("Tamsk Under Glass", "Tomas Madeup", "eng", 377, 2007, "planned", [], None, ["Science fiction"], True),
    ("Nine Doors in Eskmire", "Nadia Pretendova", "eng", 260, 2023, "in_progress", [], None, ["Fantasy"], True),
    ("Pepper and Querrin Salt", "Basil Fakename", "eng", 120, 2016, "completed", [("2024-03-03", "2024-03-09")], 5, ["Cookery"], True),
    ("A Short History of Velmora", "Clara Mockingworth", "eng", 610, 1998, "dropped", [], None, ["Non-fiction"], True),
    ("The Velmora Glassblowers", "Clara Mockingworth", "eng", 298, 2001, "completed", [("2016-08-01", "2016-08-28")], 7, ["Historical fiction"], True),
    ("Ostvale Kitchen Garden", "Basil Fakename", "eng", 96, 2020, "planned", [], None, ["Cookery"], False),
    ("The Eskmire Tide Tables", "Nadia Pretendova", "eng", 312, 2025, "planned", [], None, ["Fantasy"], True),
    ("Il silenzio di Ostvale", "Marta Inventa", "ita", 210, 2019, "completed", [("2025-03-01", "2025-03-22")], 8, ["Literary fiction"], True),
    ("Brindlemoor Field Notes", "Olaf Placeholder", "eng", 150, 2020, "planned", [], None, ["Non-fiction"], True),
    ("The Saltvane Engine", "Lior Sampleton", "eng", 420, 2024, "in_progress", [], None, ["Science fiction"], True),
    ("Corvashire Rooftops", "Wren Notreal", "eng", 275, 2023, "planned", [], None, ["Mystery"], True),
    ("Fem dage i Tamsk", "Signe Opdigtet", "dan", 205, 2018, "completed", [("2023-09-05", "2023-09-30")], 6, ["Literary fiction"], True),
    ("The Lunderby Orchard", "Clara Mockingworth", "eng", 333, 2011, "completed", [("2021-04-02", "2021-04-28")], 9, ["Literary fiction"], True),
    ("Maps of the Querrin Coast", "Hugo Dummyworth", "eng", 188, 2013, "planned", [], None, ["Non-fiction"], True),
    ("Ein Sommer in Lunderby", "Petra Ersatz", "deu", 265, 2012, "completed", [("2020-08-01", "2020-08-15")], 7, ["Literary fiction"], True),
    ("The Fifth Lantern of Querrin", "Nadia Pretendova", "eng", 299, 2021, "completed", [("2025-07-04", "2025-07-30")], 8, ["Fantasy"], True),
    ("Eskmire Ghost Stories", "Basil Fakename", "eng", 176, 2009, "planned", [], None, ["Horror"], True),
    ("Under the Velmora Bridge", "Ines Fabricada", "eng", 248, 2017, "completed", [("2019-12-01", "2019-12-20")], 7, ["Thriller"], True),
    ("The Clockwork Ferry of Tamsk", "Tomas Madeup", "eng", 302, 2014, "planned", [], None, ["Science fiction"], True),
    ("Rain over Corvashire Hill", "Lior Sampleton", "eng", 230, 2019, "completed", [("2022-02-10", "2022-03-01")], 6, ["Mystery"], True),
    ("Il porto di Eskmire", "Marta Inventa", "ita", 289, 2022, "planned", [], None, ["Literary fiction"], True),
    ("Tamsk for Beginners", "Clara Mockingworth", "eng", 130, 2015, "completed", [("2018-01-05", "2018-01-12")], 4, ["Non-fiction"], True),
    ("The Ostvale Choir", "Signe Opdigtet", "eng", 315, 2010, "planned", [], None, ["Literary fiction"], True),
    ("Brindlemoor Recipes", "Basil Fakename", "eng", 98, 2003, "completed", [("2015-11-01", "2015-11-03")], 6, ["Cookery"], True),
    ("A Velmora Winter's Tale", "Wren Notreal", "eng", 344, 2000, "dropped", [], None, ["Mystery"], True),
    ("The Querrin Lighthouse Keeper", "Nadia Pretendova", "eng", 271, 2006, "completed", [("2024-05-01", "2024-05-26")], 9, ["Fantasy"], True),
    ("Saltvane Summer", "Ines Fabricada", "eng", 199, 2025, "planned", [], None, ["Literary fiction"], True),
]
# book series (D76): name, [titles] (they go in by their first published date)
BOOK_SERIES = [
    ("The Brindlemoor Cycle", ["Lanterns over Brindlemoor", "The Brindlemoor Ferryman", "Winter at Brindlemoor"]),
    ("Cronache di Querrin", ["Il cartografo di Querrin", "Le sorelle di Querrin", "L'ultimo inverno di Querrin"]),
]
SECTION = ("Holiday reading", ["Saltvane Summer", "The Eskmire Tide Tables", "Corvashire Letters"])
ARCHIVED = ["Brindlemoor Recipes", "Tamsk for Beginners"]
BOOK_COLLECTION = ("Favourites", ["Tamsk Station", "The Lunderby Almanac", "Il cartografo di Querrin", "The Lunderby Orchard",
                                  "The Querrin Lighthouse Keeper"])

# title, director, year, runtime, language, genres, status, watched (date, platform), rating, TMDB-style collection
MOVIES = [
    ("The Velmora Job", "Fenna Fauxley", 2012, 118, "eng", ["Crime"], "completed", ("2020-03-14", "netflix"), 7, "Velmora Heist"),
    ("The Velmora Job Returns", "Fenna Fauxley", 2015, 124, "eng", ["Crime"], "completed", ("2021-07-02", "netflix"), 6, "Velmora Heist"),
    ("The Velmora Job: Last Call", "Fenna Fauxley", 2019, 131, "eng", ["Crime"], "planned", None, None, "Velmora Heist"),
    ("Lunderby Nights", "Gus Simulacro", 2008, 97, "eng", ["Drama"], "completed", ("2019-11-30", "cinema"), 8, None),
    ("More Lunderby Nights", "Gus Simulacro", 2011, 101, "eng", ["Drama"], "completed", ("2022-01-08", "disc"), 7, None),
    ("Il treno per Querrin", "Rina Finzione", 2016, 109, "ita", ["Drama"], "completed", ("2023-05-20", "prime_video"), 9, None),
    ("The Eskmire Visitors", "Joon Nobody", 2020, 112, "eng", ["Horror"], "planned", None, None, None),
    ("The Tamsk Signal", "Joon Nobody", 2018, 126, "eng", ["Science Fiction"], "completed", ("2024-02-14", "netflix"), 8, None),
    ("Corvashire Blue", "Ottilie Shamwell", 2005, 93, "eng", ["Romance"], "completed", ("2018-06-01", "tv"), 6, None),
    ("Rooftops of Ostvale", "Ottilie Shamwell", 2014, 104, "eng", ["Comedy"], "planned", None, None, None),
    ("Saltvane over Eskmire", "Kasper Opfundet", 2021, 115, "dan", ["Drama"], "completed", ("2025-09-12", "dr"), 7, None),
    ("The Brindlemoor Waltz", "Gus Simulacro", 1997, 140, "eng", ["Music"], "completed", ("2017-12-24", "tv"), 9, None),
    ("Glass Harbour of Querrin", "Rina Finzione", 2023, 99, "ita", ["Mystery"], "planned", None, None, None),
    ("Night Ferry to Tamsk", "Joon Nobody", 2022, 108, "eng", ["Thriller"], "dropped", ("2025-03-03", "netflix"), None, None),
    ("The Ostvale Choir", "Kasper Opfundet", 2010, 102, "dan", ["Music"], "planned", None, None, None),
    ("A Lantern for Velmora", "Fenna Fauxley", 2024, 117, "eng", ["Adventure"], "completed", ("2025-12-20", "cinema"), 8, None),
    ("Querrin Coast", "Ottilie Shamwell", 2001, 88, "eng", ["Documentary"], "completed", ("2016-04-10", "youtube"), 5, None),
    ("The Eskmire Visitors Return", "Joon Nobody", 2023, 105, "eng", ["Horror"], "planned", None, None, None),
]
FILM_COLLECTION = ("Lunderby Nights", ["Lunderby Nights", "More Lunderby Nights"])    # the owner's own, as an import makes
MOVIE_COLLECTION = ("Weekend films", ["The Tamsk Signal", "Saltvane over Eskmire", "Corvashire Blue"])

# title, creator, first aired, language, genres, status, [(season, episodes, aired)], watches: [(season, episodes, state,
# finished, platform)]
SERIES = [
    ("The Querrin Files", "Mila Fakeson", 2015, "eng", ["Crime"], "Ended", [(1, 8, "2015-03-01"), (2, 8, "2016-03-01"), (3, 10, "2020-03-01")],
     [(1, 8, "completed", "2019-04-01", "netflix"), (2, 8, "completed", "2019-05-10", "netflix")]),     # seasons left
    ("Ostvale General", "Teo Notional", 2019, "eng", ["Drama"], "Returning Series", [(1, 10, "2019-09-01"), (2, 10, "2021-09-01")],
     [(1, 10, "completed", "2022-02-01", "hbo_max"), (2, 4, "in_progress", None, "hbo_max")]),
    ("Velmora Bay", "Mila Fakeson", 2012, "eng", ["Drama"], "Ended", [(1, 6, "2012-01-10"), (2, 6, "2013-01-10")],
     [(1, 6, "completed", "2017-08-01", "prime_video"), (2, 6, "completed", "2017-09-01", "prime_video")]),
    ("Tamsk Outpost", "Arvid Hypothet", 2021, "eng", ["Science Fiction"], "Ended", [(1, 8, "2021-05-05")],
     [(1, 3, "dropped", "2023-01-15", "disney_plus")]),
    ("Brindlemoor Bakers", "Teo Notional", 2017, "eng", ["Reality"], "Ended", [(1, 12, "2017-02-02"), (2, 12, "2018-02-02")], []),
    ("Eskmire Havn", "Kasper Opfundet", 2020, "dan", ["Crime"], "Ended", [(1, 6, "2020-10-01"), (2, 6, "2022-10-01")],
     [(1, 6, "completed", "2024-11-11", "dr")]),
]

COLOURS = [(46, 64, 87), (122, 48, 56), (52, 101, 84), (140, 104, 38), (78, 62, 120), (30, 110, 130), (150, 70, 40),
           (90, 90, 90), (60, 120, 60), (120, 40, 110)]


def _font(size):
    from PIL import ImageFont
    try:
        return ImageFont.load_default(size=size)       # Pillow >= 10.1 with FreeType
    except (TypeError, OSError):
        return ImageFont.load_default()


def cover(title, n, width=500, height=750):
    """A made-up cover: a plain coloured rectangle with the title drawn on it (JPEG bytes)."""
    from PIL import Image, ImageDraw
    bg = COLOURS[n % len(COLOURS)]
    im = Image.new("RGB", (width, height), bg)
    d = ImageDraw.Draw(im)
    d.rectangle([24, 24, width - 25, height - 25], outline=(235, 230, 215), width=4)
    font, words, lines, cur = _font(44), title.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=font) > width - 100 and cur:
            lines.append(cur)
            cur = w
        else:
            cur = t
    lines.append(cur)
    y = height // 3
    for ln in lines:
        d.text(((width - d.textlength(ln, font=font)) / 2, y), ln, fill=(245, 240, 225), font=font)
        y += 58
    out = io.BytesIO()
    im.save(out, "JPEG", quality=82)
    return out.getvalue()


def dev_env():
    """The dev cluster's settings (tools/devdb.py env) in os.environ, unless a server is named there (CI)."""
    if os.environ.get("MEDIALIB_DB_HOST"):
        return
    out = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "devdb.py"), "env"], check=True,
                         capture_output=True, text=True).stdout
    for line in out.splitlines():
        if line.startswith("export ") and "=" in line:
            k, _, v = line[7:].partition("=")
            os.environ.setdefault(k, v)


def _tmdb(kind, n, title, maker, year, lang, genres, status=None, seasons=(), coll=None):
    """TMDB-style details of a made-up film or series (ids far above TMDB's own; poster made here)."""
    d = {"id": 990000000 + n, "original_language": {"eng": "en", "ita": "it", "dan": "da"}[lang],
         "overview": "A made-up {} for trying the console.".format("film" if kind == "movie" else "series"),
         "genres": [{"name": g} for g in genres], "poster_path": "/madeup-{}-{}.jpg".format(kind, n),
         "production_countries": [], "origin_country": []}
    if kind == "movie":
        d.update(title=title, release_date="{}-06-01".format(year), credits={"crew": [{"job": "Director", "name": maker}], "cast": []})
        if coll:
            d["belongs_to_collection"] = {"id": 990100000 + len(coll), "name": coll + " Collection"}
    else:
        d.update(name=title, first_air_date="{}-01-15".format(year), created_by=[{"name": maker}], credits={"cast": []},
                 status=status, number_of_seasons=len(seasons), number_of_episodes=sum(s[1] for s in seasons),
                 episode_run_time=[45], last_air_date=seasons[-1][2] if seasons else None,
                 seasons=[{"season_number": s, "episode_count": e, "air_date": a, "name": "Season {}".format(s)} for s, e, a in seasons])
    return d


def fill(conn, media_dir, log=print):
    """The made-up library into an empty, migrated database (the app role's connection)."""
    sys.path.insert(0, ROOT)
    from medialib.covers import CoverStore
    from medialib.fill import tmdb as T
    from medialib.web import writes
    store = CoverStore(media_dir, offline=True, log=lambda *_: None)
    ids, n = {}, 0
    for k, (title, author, lang, pages, year, status, reads, rating, genres, has_cover) in enumerate(BOOKS):
        pid = writes.add_manual(conn, LOGIN, {"title": title, "authors": author, "language": lang, "pages": pages,
                                              "published": str(year), "status": "planned"})["id"]
        ids[("book", title)] = pid
        writes.edit_item(conn, LOGIN, pid, {"item": {"firstPublished": str(year)}, "genres": genres,
                                            "entry": {"added": "2025-{:02d}-{:02d}".format(1 + k % 11, 1 + k % 27)}})
        for started, ended in reads:
            writes.add_reading(conn, LOGIN, pid, {"state": "completed", "started": started, "ended": ended})
        if status in ("in_progress", "paused", "dropped"):
            writes.set_status(conn, LOGIN, pid, {"status": "in_progress", "date": "2026-0{}-0{}".format(1 + k % 8, 1 + k % 9)})
            if status != "in_progress":
                writes.set_status(conn, LOGIN, pid, {"status": status, "date": "2026-09-1{}".format(k % 9)})
        if rating is not None:
            writes.edit_item(conn, LOGIN, pid, {"entry": {"rating": rating}})
        if has_cover:
            writes.upload_cover(conn, LOGIN, pid, cover(title, k), store, note="made up")
        n += 1
    for name, titles in BOOK_SERIES:
        writes.create_group(conn, LOGIN, {"kind": "book", "name": name, "items": [ids[("book", t)] for t in titles]})
    sid = writes.create_section(conn, LOGIN, {"name": SECTION[0]})
    writes.set_section(conn, LOGIN, [ids[("book", t)] for t in SECTION[1]], sid)
    writes.set_section(conn, LOGIN, [ids[("book", t)] for t in ARCHIVED], writes.builtin_section(conn, "archive"))
    shelf = writes.create_shelf(conn, LOGIN, {"name": BOOK_COLLECTION[0], "mediaKind": "book"})
    writes.shelf_items(conn, LOGIN, shelf, {"add": [ids[("book", t)] for t in BOOK_COLLECTION[1]]})
    for k, (title, director, year, runtime, lang, genres, status, watched, rating, coll) in enumerate(MOVIES):
        d = _tmdb("movie", k + 1, title, director, year, lang, genres, coll=coll)
        poster = T.image_url(d["poster_path"])
        info = store.put(cover(title, k + 3))
        pid = writes.add_screen(conn, LOGIN, "movie", d, {poster: info}, client="console:" + LOGIN)["id"]
        ids[("movie", title)] = pid
        writes.edit_item(conn, LOGIN, pid, {"item": {"runtime": runtime}})
        if watched and status == "dropped":                  # a watch given up: its status says so
            writes.set_status(conn, LOGIN, pid, {"status": "dropped", "date": watched[0]})
        elif watched:
            writes.add_reading(conn, LOGIN, pid, {"state": status, "started": watched[0], "ended": watched[0], "platform": watched[1]})
        if rating is not None:
            writes.edit_item(conn, LOGIN, pid, {"entry": {"rating": rating}})
        n += 1
    writes.create_group(conn, LOGIN, {"kind": "movie", "name": FILM_COLLECTION[0], "items": [ids[("movie", t)] for t in FILM_COLLECTION[1]]})
    shelf = writes.create_shelf(conn, LOGIN, {"name": MOVIE_COLLECTION[0], "mediaKind": "movie"})
    writes.shelf_items(conn, LOGIN, shelf, {"add": [ids[("movie", t)] for t in MOVIE_COLLECTION[1]]})
    for k, (title, creator, year, lang, genres, status, seasons, watches) in enumerate(SERIES):
        d = _tmdb("series", k + 1, title, creator, year, lang, genres, status=status, seasons=seasons)
        poster = T.image_url(d["poster_path"])
        info = store.put(cover(title, k + 6))
        pid = writes.add_screen(conn, LOGIN, "series", d, {poster: info}, client="console:" + LOGIN)["id"]
        for season, episodes, state, ended, platform in watches:
            w = {"state": state, "season": season, "episodes": episodes, "platform": platform}
            if ended:
                w.update(started=ended, ended=ended)
            else:
                w["started"] = "2026-10-01"
            writes.add_reading(conn, LOGIN, pid, w)
            if state == "dropped":
                writes.set_status(conn, LOGIN, pid, {"status": "dropped", "date": ended})
        n += 1
    # the shelves as the owner keeps them, which the checks must not assume otherwise: Books by Date read (newest
    # first), Movies in the list layout
    for kind, prefs in (("book", {"sortKey": "finished", "sortDesc": True}), ("movie", {"layout": "list"})):
        sid = conn.execute("SELECT public_id::text AS id FROM library.shelf WHERE kind = 'all' AND media_kind = %s"
                           " AND deleted_at IS NULL", (kind,)).fetchone()["id"]
        writes.edit_shelf(conn, LOGIN, sid, prefs)
    log("made up {} items ({} books, {} movies, {} series)".format(n, len(BOOKS), len(MOVIES), len(SERIES)))
    return n


def create(name, media_dir, log=print):
    """A new database `name` (bootstrapped and migrated like production, on the dev cluster) with the made-up
    library, its covers in media_dir. Refuses a name that exists."""
    dev_env()
    sys.path.insert(0, ROOT)
    import psycopg
    from medialib import bootstrap, config, db, migrate
    cfg = config.from_env(db_name=name, media_dir=media_dir)
    with psycopg.connect(cfg.dsn(db.ROLE_SUPERUSER, "postgres"), autocommit=True) as su:
        if su.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone():
            raise SystemExit("database {} already exists: --drop it first, or pick another name".format(name))
    bootstrap.bootstrap(cfg, log=lambda *_: None)
    try:
        migrate.migrate(cfg, log=lambda *_: None)
        os.makedirs(media_dir, exist_ok=True)
        with db.connect(cfg, db.ROLE_APP) as conn:
            fill(conn, media_dir, log)
    except BaseException:
        bootstrap.drop_database(cfg, name)
        raise


def drop(name):
    dev_env()
    sys.path.insert(0, ROOT)
    from medialib import bootstrap, config
    bootstrap.drop_database(config.from_env(db_name=name), name)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--create", metavar="NAME", help="a new database with the made-up library")
    g.add_argument("--drop", metavar="NAME", help="drop that database (its covers folder stays: remove it by hand)")
    ap.add_argument("--media", metavar="DIR", help="with --create: where its covers go (a folder of its own, e.g. "
                    "out/madeup-media; never the real media/)")
    a = ap.parse_args()
    if a.drop:
        if not a.drop.startswith(("uicheck", "madeup")):
            ap.error("only a uicheck_* or madeup* database is dropped here")
        drop(a.drop)
        return 0
    if not a.media:
        ap.error("--create needs --media DIR")
    if os.path.realpath(a.media) == os.path.realpath(os.path.join(ROOT, "media")):
        ap.error("--media must not be the library's own media/ folder")
    create(a.create, os.path.abspath(a.media))
    print("database {} ready; run the checks on it with: run.py --template {} --media {}".format(a.create, a.create, os.path.abspath(a.media)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
