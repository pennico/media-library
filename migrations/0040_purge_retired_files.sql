-- 0040 retired files deleted for good (D106). A stored file a newer one replaced (a nightly build of a growing
-- read-along, an upload over CWA's copy) stays a retired row (deleted_at set) with its bytes in the store, so
-- every such build kept its full size for ever. `medialib retired-files` deletes them, one row at a time through
-- this function: the app role has no hard DELETE on catalog.edition_file, so it runs with definer rights, as
-- library.purge_item does; the caller's write_tx names the source and client for the audit. It refuses a file
-- that is not retired. The file's KOReader id keeps naming the book: a document alias that named the file only
-- loses the file id, and an id no alias or other file holds becomes an alias (the caller's source), so a reading
-- app that still sends the old id finds the book. It returns the stored path when no other row uses it, for the
-- caller to delete from disk.

SELECT set_config('ml.source', 'system', true), set_config('ml.client', 'migration 0040', true);

CREATE FUNCTION catalog.purge_retired_file(p_file bigint) RETURNS TABLE (path text)
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    f record;
BEGIN
    SELECT id, edition_id, storage, rel_path, kosync_md5 INTO f FROM catalog.edition_file
     WHERE id = p_file AND deleted_at IS NOT NULL;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'file % is not a retired file', p_file USING ERRCODE = 'ML002';
    END IF;
    UPDATE catalog.document_alias SET edition_file_id = NULL WHERE edition_file_id = p_file;
    IF f.kosync_md5 IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM catalog.document_alias a WHERE a.document = f.kosync_md5)
       AND NOT EXISTS (SELECT 1 FROM catalog.edition_file o WHERE o.kosync_md5 = f.kosync_md5 AND o.id <> p_file) THEN
        INSERT INTO catalog.document_alias (document, edition_id, edition_file_id, source)
        VALUES (f.kosync_md5, f.edition_id, NULL, current_setting('ml.source'));
    END IF;
    DELETE FROM catalog.edition_file WHERE id = p_file;
    IF f.storage = 'store' AND NOT EXISTS (SELECT 1 FROM catalog.edition_file o
                                            WHERE o.storage = 'store' AND o.rel_path = f.rel_path) THEN
        RETURN QUERY SELECT f.rel_path::text;
    END IF;
END;
$$;
REVOKE ALL ON FUNCTION catalog.purge_retired_file(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION catalog.purge_retired_file(bigint) TO ml_app;
