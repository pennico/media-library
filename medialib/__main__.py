"""medialib command line.

    python -m medialib bootstrap                 # superuser, once per cluster
    python -m medialib migrate [--check]
    python -m medialib import SNAPSHOT_DIR [--apply] [--offline] [--out DIR]
    python -m medialib import-watch FILE.json [--apply] [--offline] [--out DIR]
    python -m medialib serve [--host 0.0.0.0] [--port 8099]
    python -m medialib joplin (--dir DIR | --tar FILE|-) [--apply] [--offline]
    python -m medialib joplin-lists (--notes FILE|- | --tar FILE|- | --dir DIR | --client-error FILE|-) [--apply] [--offline]
    python -m medialib adopt-files [SNAPSHOT_DIR] [--apply]
    python -m medialib categorize [--apply] [--offline] [--out DIR]
    python -m medialib purge-trash [--days 30] [--apply]
    python -m medialib test-data [--remove]
    python -m medialib check                     # data lists to look at (ids only); changes nothing
    python -m medialib undated-watches [--ids N,N] [--apply]   # an undated watch beside a dated one (D95)
    python -m medialib extra-editions [--ids N,N] [--apply]    # second editions the Yamtrack import made (D95)
    python -m medialib retired-files [--days 30] [--edition N] [--ids N,N] [--apply]   # stored files a newer one replaced (D106)
    python -m medialib titles [--apply]          # movies' and series' titles in other languages, from TMDB
    python -m medialib audit-head [--check FILE] # the audit chain's head as JSON (D94), or compare one kept earlier
"""
import argparse
import sys

from . import bootstrap, config, migrate


def days_arg(value):
    n = int(value)
    if n < 0:
        raise argparse.ArgumentTypeError("days cannot be negative")
    return n


def app_name(cmd):
    return "medialib-console" if cmd == "serve" else "medialib-" + cmd


def main(argv=None):
    ap = argparse.ArgumentParser(prog="medialib", description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", help="database name (default MEDIALIB_DB_NAME or medialib)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("bootstrap", help="roles + database (superuser, idempotent)")
    m = sub.add_parser("migrate", help="apply pending migrations")
    m.add_argument("--check", action="store_true", help="list pending, apply nothing")
    i = sub.add_parser("import", help="import a Yamtrack/CWA snapshot (dry run unless --apply)")
    i.add_argument("snapshot")
    i.add_argument("--apply", action="store_true", help="commit (default: dry run, rolled back)")
    i.add_argument("--offline", action="store_true", help="no downloads; only cached/local covers")
    i.add_argument("--out", default="out", help="report directory")
    w = sub.add_parser("import-watch", help="import movies/series and their watches (dry run unless --apply)")
    w.add_argument("file", help="a medialib-watch JSON file (DESIGN.md §15.3)")
    w.add_argument("--apply", action="store_true", help="commit (default: dry run, rolled back)")
    w.add_argument("--offline", action="store_true", help="no poster downloads; only cached ones")
    w.add_argument("--out", default="out", help="report directory")
    s = sub.add_parser("serve", help="run the console (page + API)")
    s.add_argument("--host", default="0.0.0.0")
    s.add_argument("--port", type=int, default=8099)
    j = sub.add_parser("joplin", help="Joplin review notes -> the library (dry run unless --apply)")
    src = j.add_mutually_exclusive_group(required=True)
    src.add_argument("--dir", help="the Joplin sync folder (or a copy)")
    src.add_argument("--tar", help="a tar stream of the sync folder ('-' = stdin)")
    j.add_argument("--notebook", default="Reviews")
    j.add_argument("--apply", action="store_true", help="write (default: show what it would do)")
    j.add_argument("--offline", action="store_true", help="no Apple Books / Open Library search")
    jl = sub.add_parser("joplin-lists", help="Joplin To watch / To read notes -> the library (dry run unless --apply);"
                                          " prints the lines for the Joplin client to delete (JSON)")
    jsrc = jl.add_mutually_exclusive_group(required=True)
    jsrc.add_argument("--notes", help="the list notes as JSON from the Joplin client ('-' = stdin)")
    jsrc.add_argument("--dir", help="the Joplin sync folder (read-only; a dry run only)")
    jsrc.add_argument("--tar", help="a tar stream of the sync folder ('-' = stdin; a dry run only)")
    jsrc.add_argument("--client-error", help="record what the Joplin client said when it failed ('-' = stdin)")
    jl.add_argument("--notebook", default=None, help="only notes in this notebook (default: any)")
    jl.add_argument("--apply", action="store_true", help="add what the lines name (default: show what it would do)")
    jl.add_argument("--offline", action="store_true", help="the library only: no TMDB / Apple Books / Open Library")
    f = sub.add_parser("adopt-files", help="copy the imported CWA ebook files into the store (dry run unless --apply)")
    f.add_argument("snapshot", nargs="?", help="the snapshot (not needed to set aside CWA rows your uploads replaced)")
    f.add_argument("--apply", action="store_true")
    c = sub.add_parser("categorize", help="move every book onto the category tree (dry run unless --apply)")
    c.add_argument("--apply", action="store_true")
    c.add_argument("--offline", action="store_true", help="your labels only; no Google Books / Open Library subjects")
    c.add_argument("--out", default="out", help="report directory")
    t = sub.add_parser("purge-trash", help="delete for good what is in the trash for longer than --days (dry run unless --apply)")
    t.add_argument("--days", type=days_arg, default=30, help="0 empties the trash")
    t.add_argument("--apply", action="store_true")
    td = sub.add_parser("test-data", help="made-up books, movies and series in the Test section (or --remove them)")
    td.add_argument("--remove", action="store_true", help="delete every item in the Test section for good")
    sub.add_parser("check", help="lists of rows to look at, ids only: watches before the air date, ISBN groups"
                                 " that are not the edition's language, editions with several ISBNs, …")
    uw = sub.add_parser("undated-watches", help="set aside undated watches beside a dated one from another source"
                                               " (dry run unless --apply)")
    ee = sub.add_parser("extra-editions", help="delete the second editions the Yamtrack import made beside a CWA edition"
                                              " that nothing points at (dry run unless --apply)")
    for x in (uw, ee):
        x.add_argument("--ids", help="only these ids (comma-separated), as a dry run listed them")
        x.add_argument("--apply", action="store_true", help="write (default: list what would change)")
    rf = sub.add_parser("retired-files", help="delete for good the stored files a newer file replaced, retired for"
                                              " longer than --days (dry run unless --apply)")
    rf.add_argument("--days", type=days_arg, default=30, help="0: every retired file")
    rf.add_argument("--edition", type=int, help="only this edition's files")
    rf.add_argument("--ids", help="only these ids (comma-separated), as a dry run listed them")
    rf.add_argument("--apply", action="store_true", help="write (default: list what would change)")
    ti = sub.add_parser("titles", help="English, Italian and Danish titles of the movies and series, from TMDB"
                                       " (dry run unless --apply; needs the TMDB key)")
    ti.add_argument("--apply", action="store_true")
    ah = sub.add_parser("audit-head", help="print the audit chain's head as JSON {id, hash, count} (kept with each dump);"
                                           " --check FILE: is the head kept in FILE still there? (exit 1 if not)")
    ah.add_argument("--check", metavar="FILE", help="a head printed earlier ('-' = stdin)")
    a = ap.parse_args(argv)
    # application_name per command (medialib-console, medialib-purge-trash, ...): the database log names it
    cfg = config.from_env(app_name=app_name(a.cmd), **({"db_name": a.db} if a.db else {}))
    if a.cmd == "bootstrap":
        bootstrap.bootstrap(cfg)
    elif a.cmd == "migrate":
        pending = migrate.migrate(cfg, check_only=a.check)
        if a.check:
            return 1 if pending else 0
    elif a.cmd == "import":
        from .importer import run
        result = run.run(cfg, a.snapshot, apply=a.apply, offline=a.offline, out_dir=a.out)
        for c in result.get("checks", []):
            print("{} {} ({})".format("ok  " if c["ok"] else "FAIL", c["name"], c["detail"]))
        print("report:", result["report_path"])
        if result.get("failed"):
            return 2
        print("committed" if result.get("committed") else "dry run: nothing written")
    elif a.cmd == "import-watch":
        from .importer import watch
        result = watch.run(cfg, a.file, apply=a.apply, offline=a.offline, out_dir=a.out)
        if result.get("report_path"):
            print("report:", result["report_path"])
        return 2 if result.get("failed") else 0
    elif a.cmd == "joplin":
        from .feeds import joplin
        if a.tar == "-":
            return joplin.main(cfg, tar=sys.stdin.buffer, apply=a.apply, offline=a.offline, notebook=a.notebook)
        if a.tar:
            with open(a.tar, "rb") as fh:
                return joplin.main(cfg, tar=fh, apply=a.apply, offline=a.offline, notebook=a.notebook)
        return joplin.main(cfg, source_dir=a.dir, apply=a.apply, offline=a.offline, notebook=a.notebook)
    elif a.cmd == "joplin-lists":
        from .feeds import joplin_lists
        kw = dict(apply=a.apply, offline=a.offline, notebook=a.notebook)
        if a.client_error:
            if a.client_error == "-":
                return joplin_lists.main(cfg, client_error=sys.stdin)
            with open(a.client_error, encoding="utf-8") as fh:
                return joplin_lists.main(cfg, client_error=fh)
        if a.notes == "-":
            return joplin_lists.main(cfg, notes=sys.stdin, **kw)
        if a.notes:
            with open(a.notes, encoding="utf-8") as fh:
                return joplin_lists.main(cfg, notes=fh, **kw)
        if a.tar == "-":
            return joplin_lists.main(cfg, tar=sys.stdin.buffer, **kw)
        if a.tar:
            with open(a.tar, "rb") as fh:
                return joplin_lists.main(cfg, tar=fh, **kw)
        return joplin_lists.main(cfg, source_dir=a.dir, **kw)
    elif a.cmd == "adopt-files":
        from . import adopt
        return adopt.main(cfg, a.snapshot, apply=a.apply)
    elif a.cmd == "categorize":
        from . import categories, db
        subjects = None
        if not a.offline:
            from .fill import service
            subjects = categories.subjects_online(service.make(cfg.media_dir))
        with db.connect(cfg, db.ROLE_APP) as conn:
            categories.run(conn, subjects, apply=a.apply, out_dir=a.out)
    elif a.cmd == "audit-head":
        import json
        from . import audit_head, db
        kept = None
        if a.check:
            try:
                if a.check == "-":
                    kept = json.load(sys.stdin)
                else:
                    with open(a.check, encoding="utf-8") as fh:
                        kept = json.load(fh)
            except (OSError, ValueError):
                kept = None
            if not audit_head.valid(kept):
                print("not an audit head: " + a.check, file=sys.stderr)
                return 2
        with db.connect(cfg, db.ROLE_APP) as conn:
            if not kept:
                print(json.dumps(audit_head.read(conn)))
                return 0
            ok, detail = audit_head.compare(kept, audit_head.read(conn, kept["id"]))
        print(("ok: " if ok else "FAIL: ") + detail)
        return 0 if ok else 1
    elif a.cmd == "purge-trash":
        from . import db
        from .web import writes
        with db.connect(cfg, db.ROLE_APP) as conn:
            writes.purge_trash(conn, cfg.media_dir, days=a.days, apply=a.apply)
    elif a.cmd == "test-data":
        from . import db, testdata
        with db.connect(cfg, db.ROLE_APP) as conn:
            if a.remove:
                testdata.remove(conn, cfg.media_dir)
            else:
                testdata.add(conn)
    elif a.cmd in ("check", "undated-watches", "extra-editions"):
        from . import datafix, db
        with db.connect(cfg, db.ROLE_APP) as conn:
            if a.cmd == "check":
                datafix.check(conn)
                return 0
            fix = datafix.drop_undated_watches if a.cmd == "undated-watches" else datafix.drop_extra_editions
            try:
                ids = datafix.parse_ids(a.ids)
            except ValueError as e:
                print(e, file=sys.stderr)
                return 2
            fix(conn, ids=ids, apply=a.apply)
    elif a.cmd == "retired-files":
        from . import datafix, db
        try:
            ids = datafix.parse_ids(a.ids)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
        with db.connect(cfg, db.ROLE_APP) as conn:
            datafix.drop_retired_files(conn, cfg.media_dir, ids=ids, days=a.days, edition=a.edition, apply=a.apply)
    elif a.cmd == "titles":
        import os
        from . import db, titles
        from .fill import service, tmdb
        client = tmdb.Tmdb(service.http_fetcher(os.path.join(cfg.media_dir, "cache", "http")), tmdb.api_key())
        if not client.available:
            print("TMDB is off: no key in secrets/tmdb.key")
            return 2
        with db.connect(cfg, db.ROLE_APP) as conn:
            return 2 if titles.backfill(conn, client, apply=a.apply)["failed"] else 0
    elif a.cmd == "serve":
        from .web import server
        server.serve(cfg, host=a.host, port=a.port, **server.from_env(cfg))
    return 0


if __name__ == "__main__":
    sys.exit(main())
