"""The app role's rights and the owner rule on item titles and document aliases (D94): each migration is applied
to a scratch database that already holds rows from before it (migtest), so what it does to existing data is tested
too."""
import pytest
from psycopg import errors

import migtest
from conftest import new_book, tx
from medialib import audit_head, db

DOC_A, DOC_B, DOC_C = "a" * 32, "b" * 32, "c" * 32


def _priv(conn, sql):
    return conn.execute("SELECT " + sql + " AS ok").fetchone()["ok"]


def test_audit_head_and_no_backdated_history(cfg):
    with migtest.scratch(cfg, upto=32) as s:
        with db.connect(s.cfg) as app:
            with tx(app, source="yamtrack", client="test"):
                item, _ = new_book(app, "Made-up history book")
                app.execute("SELECT audit.record_external('library.entry', jsonb_build_object('item_id', %s::bigint),"
                            " '{\"rating\": 4}', '{\"rating\": 6}', '2020-02-02 10:00:00+00')", (item,))
            assert _priv(app, "has_function_privilege('audit.record_external(text, jsonb, jsonb, jsonb, timestamptz)',"
                              " 'EXECUTE')"), "before 0033 the app could back-date history"
            rows = app.execute("SELECT count(*) AS n, max(id) AS m FROM audit.change").fetchone()
        assert s.migrate(33) == [33]
        with db.connect(s.cfg) as app:
            with pytest.raises(errors.InsufficientPrivilege):
                with tx(app, source="yamtrack", client="test"):
                    app.execute("SELECT audit.record_external('library.entry', jsonb_build_object('item_id', %s::bigint),"
                                " '{}', '{\"rating\": 9}', '2020-01-01 00:00:00+00')", (item,))
            # the head of the chain as the earlier migrations and writes left it
            head = audit_head.read(app)
            last = app.execute("SELECT encode(hash, 'hex') AS h FROM audit.change WHERE id = %s", (rows["m"],)).fetchone()
            assert head == {"id": rows["m"], "hash": last["h"], "count": rows["n"]}
            assert audit_head.valid(head)
            assert audit_head.read(app, rows["m"] - 1)["id"] == rows["m"] - 1
            assert audit_head.read(app, rows["m"] - 1)["count"] == rows["n"] - 1
            assert audit_head.read(app, 0) == {"id": None, "hash": None, "count": 0}
            assert not _priv(app, "has_function_privilege('ml_readonly', 'audit.head(bigint)', 'EXECUTE')")


def test_platform_position_only(cfg):
    with migtest.scratch(cfg, upto=34) as s:
        with db.connect(s.cfg) as app:
            assert _priv(app, "has_column_privilege('library.platform', 'label', 'UPDATE')"), "the gap before 0035"
        assert s.migrate(35) == [35]
        with db.connect(s.cfg) as app:
            assert not _priv(app, "has_column_privilege('library.platform', 'label', 'UPDATE')")
            assert not _priv(app, "has_column_privilege('library.platform', 'code', 'UPDATE')")
            with pytest.raises(errors.InsufficientPrivilege):
                with tx(app):
                    app.execute("UPDATE library.platform SET label = 'Renamed' WHERE code = 'other'")
            with tx(app):          # what the console does (D51): add a place, Other stays last
                top = app.execute("SELECT max(position) AS p FROM library.platform").fetchone()["p"]
                app.execute("INSERT INTO library.platform (code, label, position) VALUES ('made_up', 'Made-up place', %s)",
                            (top,))
                app.execute("UPDATE library.platform SET position = %s WHERE code = 'other'", (top + 1,))
            assert [r["code"] for r in app.execute("SELECT code FROM library.platform ORDER BY position DESC LIMIT 2")] \
                == ["other", "made_up"]


def _movie(app, title, locked=False):
    item = app.execute("INSERT INTO catalog.media_item (kind, title, title_language, locked) VALUES ('movie', %s, 'eng', %s)"
                       " RETURNING id", (title, locked)).fetchone()["id"]
    app.execute("INSERT INTO catalog.movie (item_id) VALUES (%s)", (item,))
    return item


def test_titles_and_aliases_keep_the_owner_rule(cfg):
    with migtest.scratch(cfg, upto=33) as s:
        with db.connect(s.cfg) as app:
            with tx(app, source="owner"):
                film = _movie(app, "A made-up film")
                shut = _movie(app, "A locked made-up film", locked=True)
                book, ed = new_book(app, "A made-up book")
                lbook, led = new_book(app, "A locked made-up book", locked=True)
                app.execute("INSERT INTO catalog.item_title (item_id, language, title, source) VALUES"
                            " (%s, 'ita', 'Un film inventato', 'owner'), (%s, 'dan', 'En opdigtet film', 'tmdb'),"
                            " (%s, 'ita', 'Chiuso', 'tmdb')", (film, film, shut))
                app.execute("INSERT INTO catalog.document_alias (document, edition_id, source) VALUES"
                            " (%s, %s, 'owner'), (%s, %s, 'cwa')", (DOC_A, ed, DOC_B, led))
            # before 0034 a non-owner source could take the owner's title (only the app's code said no)
            with tx(app, source="tmdb"):
                app.execute("UPDATE catalog.item_title SET title = 'Overwritten' WHERE item_id = %s AND language = 'ita'",
                            (film,))
            with tx(app, source="owner"):
                app.execute("UPDATE catalog.item_title SET title = 'Un film inventato', source = 'owner'"
                            " WHERE item_id = %s AND language = 'ita'", (film,))
        assert s.migrate(34) == [34]
        with db.connect(s.cfg) as app:
            # the rows from before are all still there, as they were
            got = {(r["item_id"], r["language"]): (r["title"], r["source"])
                   for r in app.execute("SELECT item_id, language, title, source FROM catalog.item_title")}
            assert got == {(film, "ita"): ("Un film inventato", "owner"), (film, "dan"): ("En opdigtet film", "tmdb"),
                           (shut, "ita"): ("Chiuso", "tmdb")}
            assert app.execute("SELECT count(*) AS n FROM catalog.document_alias").fetchone()["n"] == 2

            def refused(sql, args, source="tmdb", match=None):
                with pytest.raises(Exception) as e:
                    with tx(app, source=source):
                        app.execute(sql, args)
                assert getattr(e.value, "sqlstate", None) == "ML002", e.value
                if match:
                    assert match in str(e.value)

            # TMDB may not overwrite, relabel or delete the owner's title, nor add one as the owner
            refused("UPDATE catalog.item_title SET title = 'Overwritten', source = 'tmdb' WHERE item_id = %s"
                    " AND language = 'ita'", (film,), match="added by the owner")
            refused("DELETE FROM catalog.item_title WHERE item_id = %s AND language = 'ita'", (film,))
            refused("INSERT INTO catalog.item_title (item_id, language, title, source) VALUES (%s, 'eng', 'X', 'owner')",
                    (film,), match="only the owner")
            # nor touch a locked item's titles at all
            refused("UPDATE catalog.item_title SET title = 'Changed' WHERE item_id = %s", (shut,), match="locked")
            refused("INSERT INTO catalog.item_title (item_id, language, title, source) VALUES (%s, 'dan', 'Y', 'tmdb')",
                    (shut,), match="locked")
            # its own rows on an open item it may change
            with tx(app, source="tmdb"):
                app.execute("UPDATE catalog.item_title SET title = 'En anden film' WHERE item_id = %s AND language = 'dan'",
                            (film,))
                app.execute("INSERT INTO catalog.item_title (item_id, language, title) VALUES (%s, 'eng', 'A film')", (film,))
            assert app.execute("SELECT source FROM catalog.item_title WHERE item_id = %s AND language = 'eng'",
                               (film,)).fetchone()["source"] == "tmdb", "a new row takes the transaction's source"
            # document aliases: the owner's link stays the owner's, a locked book's ids are the owner's
            refused("DELETE FROM catalog.document_alias WHERE document = %s", (DOC_A,), source="cwa")
            refused("INSERT INTO catalog.document_alias (document, edition_id, source) VALUES (%s, %s, 'cwa')",
                    (DOC_C, led), source="cwa", match="locked")
            with tx(app, source="cwa"):
                app.execute("INSERT INTO catalog.document_alias (document, edition_id, source) VALUES (%s, %s, 'cwa')",
                            (DOC_C, ed))
            # the owner may do all of it
            with tx(app, source="owner"):
                app.execute("UPDATE catalog.item_title SET title = 'Riaperto' WHERE item_id = %s", (shut,))
                app.execute("DELETE FROM catalog.item_title WHERE item_id = %s AND language = 'ita'", (film,))
                app.execute("DELETE FROM catalog.document_alias WHERE document IN (%s, %s)", (DOC_A, DOC_B))
