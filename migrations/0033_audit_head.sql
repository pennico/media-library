-- 0033 the audit chain's head (D94). The chain (0005) shows a row changed in the middle while the rows after it
-- are left alone; it cannot show rows taken off its end, an emptied table, or every hash after an edit computed
-- again. audit.head() names the newest row (its id and hash) and how many rows lead up to it, so the head can be
-- kept outside the database and compared later: the console's health check keeps the last head it saw, the
-- backups keep one with each dump. The same id must still be there with the same hash and the same number of
-- rows up to it, or the chain was cut or rewritten.
-- ml_app may no longer write history with a past time (audit.record_external): only the retired import of
-- another app's history used it, and a run of it needs a one-off grant.

SELECT set_config('ml.source', 'system', true), set_config('ml.client', 'migration 0033', true);

-- p_upto: the head as it stood at that id (the newest row with id <= p_upto); null: the head now.
-- An empty chain: id and hash null, row_count 0.
CREATE FUNCTION audit.head(p_upto bigint DEFAULT NULL, OUT id bigint, OUT hash bytea, OUT row_count bigint)
    LANGUAGE plpgsql STABLE
    SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    SELECT c.id, c.hash INTO head.id, head.hash FROM audit.change c
     WHERE p_upto IS NULL OR c.id <= p_upto ORDER BY c.id DESC LIMIT 1;
    SELECT count(*) INTO head.row_count FROM audit.change c WHERE c.id <= coalesce(head.id, 0);
END;
$$;
REVOKE ALL ON FUNCTION audit.head(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION audit.head(bigint) TO ml_app;

REVOKE EXECUTE ON FUNCTION audit.record_external(text, jsonb, jsonb, jsonb, timestamptz) FROM ml_app;
