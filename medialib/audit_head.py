"""The audit chain's head, kept outside the database (D94).

audit.verify() (migrations/0005) finds a row changed in the middle while the rows after it are left alone. It
cannot find rows taken off the end, an emptied table, or a chain whose hashes were all computed again: the
database then holds a shorter or different chain that is just as intact. So the head is written down elsewhere:
the newest row's id and hash and how many rows lead up to it (audit.head(), migrations/0033). Later the same id must
still be there, with the same hash and the same number of rows up to it.

The console's health check keeps the last head it saw (in memory and in the state folder); the backups keep one
with each dump (`python -m medialib audit-head`), and the restore test compares it with the restored copies.
"""
import json
import os
import re
import tempfile

FILE = "audit-head.json"


def read(conn, upto=None):
    """{id, hash (hex), count}: the newest row (with id <= upto, when given) and the number of rows up to it.
    An empty chain: id and hash None, count 0."""
    r = conn.execute("SELECT id, encode(hash, 'hex') AS hash, row_count FROM audit.head(%s)", (upto,)).fetchone()
    return {"id": r["id"], "hash": r["hash"], "count": r["row_count"]}


def valid(head):
    return (isinstance(head, dict) and isinstance(head.get("id"), int) and not isinstance(head.get("id"), bool)
            and isinstance(head.get("count"), int) and not isinstance(head.get("count"), bool)
            and head["id"] > 0 and head["count"] > 0
            and isinstance(head.get("hash"), str) and re.fullmatch(r"[0-9a-f]{64}", head["hash"]) is not None)


def compare(saved, seen):
    """saved: a head written down earlier (None: none yet); seen: read(conn, saved["id"]) now. -> (ok, detail)"""
    if saved is None:
        return True, "no head kept yet"
    if seen["id"] != saved["id"]:
        return False, "row {} is gone: the chain ends at {} now".format(
            saved["id"], "no row" if seen["id"] is None else "row {}".format(seen["id"]))
    if seen["hash"] != saved["hash"]:
        return False, "row {} was rewritten (its hash changed)".format(saved["id"])
    if seen["count"] != saved["count"]:
        return False, "{} rows up to row {}, {} when it was kept".format(seen["count"], saved["id"], saved["count"])
    return True, "row {} as kept ({} rows up to it)".format(saved["id"], saved["count"])


def load(path):
    """The head kept in `path`, or None (no file, or not a head)."""
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            head = json.load(fh)
    except (OSError, ValueError):
        return None
    if not valid(head):
        return None
    return {"id": head["id"], "hash": head["hash"], "count": head["count"]}


def save(path, head):
    """Write the head to `path` (a temporary file, then renamed: never half a file)."""
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".audit-head-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"id": head["id"], "hash": head["hash"], "count": head["count"]}, fh)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
