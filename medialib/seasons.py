"""Series helpers.

A series' Watched or Abandoned is the owner's (D100, replacing D93 (3)): finishing season watches never turns a
series Abandoned because an aired season has no watch, and nothing changes a saved series status by itself. The
library still sends `seasonsAired` (web/queries.py) for the console's "Seasons left" chip, which only informs.
"""


def is_series(conn, item):
    row = conn.execute("SELECT kind FROM catalog.media_item WHERE id = %s", (item,)).fetchone()
    return bool(row) and row["kind"] == "series"
