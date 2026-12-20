"""Data checks, and corrections the owner approved (D95).

    python -m medialib check                                   # lists to look at; changes nothing
    python -m medialib undated-watches [--ids N,N] [--apply]   # an undated watch beside a dated one
    python -m medialib extra-editions [--ids N,N] [--apply]    # second editions the Yamtrack import made
    python -m medialib retired-files [--days 30] [--edition N] [--ids N,N] [--apply]   # replaced stored files (D106)

Each correction prints what it would change (ids only), and writes only with --apply: one audited write
transaction as the owner's (source 'owner', client 'datafix:<command>'), soft deletes the console's history
shows. --ids limits a run to rows the owner has seen in a dry run; an id that no longer fits the rule is
named and left alone.
"""
from . import db

UNDATED_CLIENT = "datafix:undated-watches"
EDITIONS_CLIENT = "datafix:extra-editions"


def parse_ids(value):
    """'1,2 3' -> [1, 2, 3]; None -> None."""
    if value is None:
        return None
    out = []
    for part in str(value).replace(",", " ").split():
        if not part.isdigit():
            raise ValueError("not an id: " + part)
        out.append(int(part))
    return out


def _limit(rows, ids, log, what):
    """Rows of the rule, limited to `ids` when given; ids outside the rule are named."""
    if ids is None:
        return rows
    have = {r["id"] for r in rows}
    for i in ids:
        if i not in have:
            log("skip  {} {}: does not fit the rule (or already done)".format(what, i))
    return [r for r in rows if r["id"] in set(ids)]


# ---------------------------------------------------------- undated watches

UNDATED_SQL = """
SELECT u.id, u.item_id, u.source, min(d.id) AS dated_id
  FROM library.consumption u
  JOIN library.consumption d ON d.item_id = u.item_id AND d.id <> u.id AND d.deleted_at IS NULL
   AND d.season_id IS NOT DISTINCT FROM u.season_id AND d.state = 'completed' AND d.ended_on IS NOT NULL
   AND d.source <> u.source
 WHERE u.state = 'completed' AND u.started_on IS NULL AND u.ended_on IS NULL AND u.deleted_at IS NULL
 GROUP BY u.id, u.item_id, u.source
 ORDER BY u.item_id, u.id"""


def undated_watches(conn):
    """Undated finished watches (or readings) of an item, or one season of it, that also has a dated finished
    one from another source: probably the same viewing counted twice."""
    return conn.execute(UNDATED_SQL).fetchall()


def drop_undated_watches(conn, ids=None, apply=False, log=print):
    from .web import writes
    rows = _limit(undated_watches(conn), ids, log, "watch")
    for r in rows:
        log("{} watch {} (item {}, source {}): dated watch {}".format(
            "set aside" if apply else "would set aside", r["id"], r["item_id"], r["source"], r["dated_id"]))
    if apply and rows:
        with db.write_tx(conn, "owner", UNDATED_CLIENT, reason="an undated watch beside a dated one"):
            # the rule again inside the transaction: only rows that still fit it
            still = {r["id"] for r in conn.execute(UNDATED_SQL).fetchall()}
            done = [r for r in rows if r["id"] in still]
            conn.execute("UPDATE library.consumption SET deleted_at = now() WHERE id = ANY(%s)", ([r["id"] for r in done],))
            for item in sorted({r["item_id"] for r in done}):
                writes.sync_status(conn, item)
        rows = done
    log("{} undated watch{} {}".format(len(rows), "" if len(rows) == 1 else "es",
                                       "set aside" if apply else "to set aside (dry run: add --apply)"))
    return [r["id"] for r in rows]


# ------------------------------------------------------- extra editions

# ids an import gives an edition; any other id (CWA's, Apple's, the owner's) means the edition is more than that
IMPORT_IDS = ("yamtrack_item", "yamtrack_manual", "openlibrary_edition", "isbn13")

EDITIONS_SQL = """
SELECT e.id, e.work_id,
       EXISTS (SELECT 1 FROM library.consumption c WHERE c.edition_id = e.id AND c.deleted_at IS NULL) AS reads,
       EXISTS (SELECT 1 FROM catalog.edition_file f WHERE f.edition_id = e.id AND f.deleted_at IS NULL) AS files,
       EXISTS (SELECT 1 FROM catalog.document_alias a WHERE a.edition_id = e.id) AS aliases,
       EXISTS (SELECT 1 FROM catalog.cover v WHERE v.edition_id = e.id AND v.deleted_at IS NULL
                  AND (v.source = 'owner' OR v.is_chosen)) AS covers,
       EXISTS (SELECT 1 FROM catalog.contribution t WHERE t.edition_id = e.id) AS people,
       EXISTS (SELECT 1 FROM catalog.external_id x WHERE x.edition_id = e.id
                  AND (x.source = 'owner' OR x.provider <> ALL(%(import_ids)s))) AS ids
  FROM catalog.edition e
 WHERE e.deleted_at IS NULL AND NOT e.is_primary
   AND e.provenance #>> '{_row,src}' = 'yamtrack'
   AND EXISTS (SELECT 1 FROM catalog.edition p JOIN catalog.external_id x ON x.edition_id = p.id
                WHERE p.work_id = e.work_id AND p.is_primary AND p.deleted_at IS NULL
                  AND x.provider IN ('cwa_book', 'calibre_uuid'))
 ORDER BY e.id"""

WHY = {"reads": "a reading names it", "files": "it has a file", "aliases": "a reading app's document names it",
       "covers": "it has your cover or the chosen one", "people": "it credits people", "ids": "it has ids beyond the import's"}


def extra_editions(conn):
    """Second editions the Yamtrack import made beside a book's CWA edition, with what still points at them."""
    out = []
    for r in conn.execute(EDITIONS_SQL, {"import_ids": list(IMPORT_IDS)}).fetchall():
        out.append({"id": r["id"], "work_id": r["work_id"], "why_not": [WHY[k] for k in WHY if r[k]]})
    return out


def drop_extra_editions(conn, ids=None, apply=False, log=print):
    rows = _limit(extra_editions(conn), ids, log, "edition")
    for r in rows:
        if r["why_not"]:
            log("keep  edition {} (work {}): {}".format(r["id"], r["work_id"], ", ".join(r["why_not"])))
    rows = [r for r in rows if not r["why_not"]]
    for r in rows:
        log("{} edition {} (work {})".format("delete" if apply else "would delete", r["id"], r["work_id"]))
    if apply and rows:
        with db.write_tx(conn, "owner", EDITIONS_CLIENT, reason="an edition the import added that you never had"):
            still = {r["id"] for r in extra_editions(conn) if not r["why_not"]}
            eds = [r["id"] for r in rows if r["id"] in still]
            conn.execute("UPDATE catalog.cover SET deleted_at = now() WHERE edition_id = ANY(%s) AND deleted_at IS NULL", (eds,))
            # its ISBN must not lead a later add or lookup to this book (the audit keeps the ids)
            conn.execute("DELETE FROM catalog.external_id WHERE edition_id = ANY(%s)", (eds,))
            conn.execute("UPDATE catalog.edition SET deleted_at = now() WHERE id = ANY(%s)", (eds,))
        rows = [r for r in rows if r["id"] in still]
    log("{} edition{} {}".format(len(rows), "" if len(rows) == 1 else "s",
                                 "deleted" if apply else "to delete (dry run: add --apply)"))
    return [r["id"] for r in rows]


# ------------------------------------------------------- retired files

RETIRED_CLIENT = "datafix:retired-files"

RETIRED_SQL = """
SELECT f.id, f.edition_id, f.size_bytes, f.deleted_at
  FROM catalog.edition_file f
 WHERE f.deleted_at IS NOT NULL AND f.storage = 'store'
   AND f.deleted_at < now() - make_interval(days => %(days)s)
   AND (%(edition)s::bigint IS NULL OR f.edition_id = %(edition)s::bigint)
 ORDER BY f.edition_id, f.id"""


def retired_files(conn, days=30, edition=None):
    """Stored files a newer file replaced (a nightly build of a growing read-along, an upload over CWA's copy),
    retired for longer than `days`: their rows and bytes stay until deleted for good (D106)."""
    if days < 0:
        raise ValueError("days cannot be negative")
    return conn.execute(RETIRED_SQL, {"days": days, "edition": edition}).fetchall()


def drop_retired_files(conn, media_dir, ids=None, days=30, edition=None, apply=False, log=print):
    """Delete retired stored files for good: the row through catalog.purge_retired_file (0040; the KOReader id
    stays an alias of the book), then the bytes no other row uses."""
    from .web import writes
    rows = _limit(retired_files(conn, days, edition), ids, log, "file")
    for r in rows:
        log("{} file {} (edition {}, {:.1f} MB, retired {:%Y-%m-%d})".format(
            "delete" if apply else "would delete", r["id"], r["edition_id"], r["size_bytes"] / 1e6, r["deleted_at"]))
    if apply and rows:
        paths = []
        with db.write_tx(conn, "owner", RETIRED_CLIENT, reason="a retired file deleted for good"):
            still = {r["id"] for r in retired_files(conn, days, edition)}
            rows = [r for r in rows if r["id"] in still]
            for r in rows:
                paths += [p["path"] for p in conn.execute("SELECT path FROM catalog.purge_retired_file(%s)",
                                                          (r["id"],)).fetchall()]
        writes.remove_media(media_dir, paths)
    log("{} retired file{} ({:.1f} MB) {}".format(len(rows), "" if len(rows) == 1 else "s",
                                                  sum(r["size_bytes"] for r in rows) / 1e6,
                                                  "deleted" if apply else "to delete (dry run: add --apply)"))
    return [r["id"] for r in rows]

# ------------------------------------------------------------------ check

AIRED_SQL = """
SELECT c.id, c.item_id, 'season ' || s.season_number AS what, s.air_date AS aired, c.ended_on
  FROM library.consumption c JOIN catalog.season s ON s.item_id = c.season_id
 WHERE c.deleted_at IS NULL AND c.ended_on IS NOT NULL AND s.air_date IS NOT NULL
   AND catalog.period_end(c.ended_on, c.ended_precision::text) < s.air_date
UNION ALL
SELECT c.id, c.item_id, 'film', m.release_date, c.ended_on
  FROM library.consumption c JOIN catalog.movie m ON m.item_id = c.item_id
 WHERE c.deleted_at IS NULL AND c.ended_on IS NOT NULL AND m.release_date IS NOT NULL
   AND catalog.period_end(c.ended_on, c.ended_precision::text) < m.release_date
UNION ALL
SELECT c.id, c.item_id, 'series', s.first_air_date, c.ended_on
  FROM library.consumption c JOIN catalog.series s ON s.item_id = c.item_id
 WHERE c.deleted_at IS NULL AND c.ended_on IS NOT NULL AND s.first_air_date IS NOT NULL AND c.season_id IS NULL
   AND catalog.period_end(c.ended_on, c.ended_precision::text) < s.first_air_date
 ORDER BY 1"""


def watched_before_aired(conn):
    """Watches that end before the season, film or series aired: a wrong date (or the wrong season)."""
    return conn.execute(AIRED_SQL).fetchall()


# ISBN registration groups (978-/979- prefixes) and the languages their books are usually in. A signal, not proof:
# an English-group ISBN on an Italian book can be right. Groups not listed say nothing.
ISBN_GROUPS = {
    "9780": ("eng",), "9781": ("eng",), "9798": ("eng",),
    "9782": ("fra",), "97910": ("fra",),
    "9783": ("deu",), "9784": ("jpn",), "9785": ("rus",), "9787": ("zho",),
    "97880": ("ces",), "97882": ("nor", "nob"), "97883": ("pol",), "97884": ("spa", "cat"), "97885": ("por",),
    "97887": ("dan",), "97888": ("ita",), "97912": ("ita",), "97889": ("kor",), "97911": ("kor",),
    "97890": ("nld",), "97894": ("nld",), "97891": ("swe",),
    "978950": ("spa",), "978956": ("spa",), "978958": ("spa",), "978968": ("spa",), "978970": ("spa",),
    "978987": ("spa",), "978607": ("spa",),
    "978951": ("fin", "swe"), "978952": ("fin", "swe"), "978960": ("ell",), "978618": ("ell",),
    "978963": ("hun",), "978965": ("heb",), "978972": ("por",), "978989": ("por",), "978975": ("tur",),
    "978605": ("tur",), "9789935": ("isl",), "9789979": ("isl",),
}
# classical languages are published in every group
ANY_GROUP = ("grc", "lat")


def isbn_group(isbn):
    """The registration group's languages for an ISBN-13 (longest known prefix), or None."""
    for n in range(7, 3, -1):
        langs = ISBN_GROUPS.get(isbn[:n])
        if langs:
            return langs
    return None


def isbn_language_mismatches(conn):
    """Primary editions with an ISBN-13 whose registration group is not the edition's language."""
    rows = conn.execute("""SELECT e.id, e.language, x.value FROM catalog.edition e
                             JOIN catalog.external_id x ON x.edition_id = e.id AND x.provider = 'isbn13'
                            WHERE e.is_primary AND e.deleted_at IS NULL AND e.language IS NOT NULL
                            ORDER BY e.id, x.value""").fetchall()
    out = []
    for r in rows:
        langs = isbn_group(r["value"])
        hit = {"id": r["id"], "language": r["language"], "group": "/".join(langs or ())}
        if langs and r["language"] not in langs and r["language"] not in ANY_GROUP and hit not in out:
            out.append(hit)
    return out


def several_isbns(conn):
    return conn.execute("""SELECT x.edition_id AS id, count(*) AS n FROM catalog.external_id x
                             JOIN catalog.edition e ON e.id = x.edition_id AND e.deleted_at IS NULL
                            WHERE x.provider = 'isbn13' GROUP BY x.edition_id HAVING count(*) > 1
                            ORDER BY x.edition_id""").fetchall()


def check(conn, log=print):
    """The lists, ids only (open the item or edition in the console to decide). -> {list: [ids]}"""
    out = {}
    aired = watched_before_aired(conn)
    log("watches that end before it aired: {}".format(len(aired)))
    for r in aired:
        log("  watch {} (item {}): ended {:%Y-%m-%d}, {} aired {:%Y-%m-%d}".format(r["id"], r["item_id"], r["ended_on"],
                                                                                r["what"], r["aired"]))
    out["watchedBeforeAired"] = [r["id"] for r in aired]
    undated = undated_watches(conn)
    log("undated watches beside a dated one (medialib undated-watches): {}".format(len(undated)))
    if undated:
        log("  " + " ".join(str(r["id"]) for r in undated))
    out["undatedWatches"] = [r["id"] for r in undated]
    eds = [r for r in extra_editions(conn) if not r["why_not"]]
    log("second editions from the Yamtrack import beside a CWA edition (medialib extra-editions): {}".format(len(eds)))
    if eds:
        log("  " + " ".join(str(r["id"]) for r in eds))
    out["extraEditions"] = [r["id"] for r in eds]
    mis = isbn_language_mismatches(conn)
    log("primary editions whose ISBN group is not their language (a signal, not proof): {}".format(len(mis)))
    for r in mis:
        log("  edition {}: ISBN group {}, language {}".format(r["id"], r["group"], r["language"]))
    out["isbnLanguage"] = sorted({r["id"] for r in mis})
    many = several_isbns(conn)
    log("editions with several ISBNs: {}".format(len(many)))
    for r in many:
        log("  edition {}: {} ISBNs".format(r["id"], r["n"]))
    out["severalIsbns"] = [r["id"] for r in many]
    return out
