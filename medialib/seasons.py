"""A series' status from its season watches (D93, after D45).

A series whose watches are all finished is Watched, unless a regular season (number > 0) that had already aired
when its last watch ended was never watched: that season was skipped, and the series is Abandoned. Seasons that
aired after the last watch are new ones and leave it Watched (the console's "Seasons left" chip shows them). A
watch of the whole series (no season) covers every season that had aired by its end (all of them when undated).
A series the owner abandoned with a watch that says so (a dropped watch) stays Abandoned.

The console's reading edits (``web/writes.sync_status``) and the watch import follow the rule; ``fix`` brings the
rows saved before it in line (``python -m medialib series-status [--apply]``).
"""
from . import db

WORD = {"completed": "Watched", "dropped": "Abandoned"}


def is_series(conn, item):
    row = conn.execute("SELECT kind FROM catalog.media_item WHERE id = %s", (item,)).fetchone()
    return bool(row) and row["kind"] == "series"


def skipped(conn, item):
    """The numbers of the regular seasons that had aired by the series' last finished watch and have no watch."""
    rows = conn.execute("SELECT state, season_id, ended_on FROM library.consumption WHERE item_id = %s"
                        " AND deleted_at IS NULL", (item,)).fetchall()
    ends = [r["ended_on"] for r in rows if r["state"] in ("completed", "dropped") and r["ended_on"]]
    if not ends:
        return []                            # no date to tell an aired season from a new one
    whole = [r for r in rows if r["season_id"] is None and r["state"] == "completed"]
    if any(r["ended_on"] is None for r in whole):
        return []                            # the whole series watched, undated: every season
    covered = max((r["ended_on"] for r in whole), default=None)
    seen = [r["season_id"] for r in rows if r["season_id"]]
    return [r["season_number"] for r in conn.execute(
        """SELECT s.season_number FROM catalog.season s
             JOIN catalog.media_item m ON m.id = s.item_id AND m.deleted_at IS NULL
            WHERE s.series_id = %s AND s.season_number > 0 AND s.air_date <= %s AND s.item_id <> ALL(%s::bigint[])
              AND (%s::date IS NULL OR s.air_date > %s::date)
            ORDER BY s.season_number""", (item, max(ends), seen, covered, covered)).fetchall()]


def status(conn, item, current):
    """The status the rule gives a series that has `current` and no watch in progress (anything else: `current`)."""
    if current not in ("completed", "dropped") or not is_series(conn, item):
        return current
    states = {r["state"] for r in conn.execute("SELECT state FROM library.consumption WHERE item_id = %s"
                                                 " AND deleted_at IS NULL", (item,)).fetchall()}
    if "completed" not in states or states & {"in_progress", "paused"}:
        return current
    if current == "dropped" and "dropped" in states:
        return current                       # abandoned by the owner: a watch says so
    return "dropped" if skipped(conn, item) else "completed"


def fix(conn, apply=False, log=print):
    """The series whose saved status the rule changes: listed (a dry run), or changed with --apply, as the owner's
    edit through the audited write path. -> the number of series."""
    rows = conn.execute("""SELECT e.item_id, i.public_id::text AS pid, i.title, e.status
                             FROM library.entry e JOIN catalog.media_item i ON i.id = e.item_id
                            WHERE i.kind = 'series' AND i.deleted_at IS NULL AND e.deleted_at IS NULL
                              AND e.status IN ('completed', 'dropped')
                            ORDER BY i.sort_title, i.id""").fetchall()
    todo = []
    for r in rows:
        want = status(conn, r["item_id"], r["status"])
        if want != r["status"]:
            todo.append((r, want))
    for r, want in todo:
        left = skipped(conn, r["item_id"])
        log("{} {}: {} -> {}{}{}".format(
            "changed" if apply else "would change", r["pid"], WORD[r["status"]], WORD[want],
            " (season{} {} aired before the last watch, never watched)".format("s" if len(left) > 1 else "",
                                                                               ", ".join(map(str, left))) if left else "",
            "  " + r["title"]))
    if apply and todo:
        with db.write_tx(conn, "owner", "series-status", reason="series status from its seasons (D93)"):
            for r, want in todo:
                if status(conn, r["item_id"], r["status"]) == want:        # still so, inside the transaction
                    conn.execute("UPDATE library.entry SET status = %s, status_changed_at = now()"
                                 " WHERE item_id = %s AND status = %s", (want, r["item_id"], r["status"]))
    log("{} series {}".format(len(todo), "changed" if apply else "would change (dry run: nothing written; --apply writes)"))
    return len(todo)
