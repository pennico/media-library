-- 0038 people nobody credits (D36, D95). library.purge_item deletes an item's contributions but never the
-- people they named, so a person whose last book, film or series went for good stayed for ever. The daily
-- purge-trash now deletes them too, after the trash's own wait: a person is uncredited when no contribution
-- names them, none naming them was removed in the last p_days days (so an Undo can still bring it back), and
-- the row is older than that. The app role has no hard DELETE on catalog.person, so the delete runs with
-- definer rights, as library.purge_item does; the caller's write_tx names the source and client for the audit.

SELECT set_config('ml.source', 'system', true), set_config('ml.client', 'migration 0038', true);

CREATE FUNCTION catalog.uncredited_people(p_days integer) RETURNS TABLE (id bigint)
    LANGUAGE sql STABLE
    SET search_path = pg_catalog, pg_temp
AS $$
    SELECT p.id FROM catalog.person p
     WHERE p.created_at < now() - make_interval(days => p_days)
       AND NOT EXISTS (SELECT 1 FROM catalog.contribution c WHERE c.person_id = p.id)
       AND NOT EXISTS (SELECT 1 FROM audit.change a
                        WHERE a.at > now() - make_interval(days => p_days)
                          AND a.table_name = 'catalog.contribution'
                          AND (coalesce(a.old_row, a.new_values) ->> 'person_id')::bigint = p.id)
     ORDER BY p.id
$$;
REVOKE ALL ON FUNCTION catalog.uncredited_people(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION catalog.uncredited_people(integer) TO ml_app;

-- Deletes them (their external ids go with them, ON DELETE CASCADE); returns the ids deleted.
CREATE FUNCTION catalog.purge_people(p_days integer) RETURNS TABLE (id bigint)
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    IF p_days IS NULL OR p_days < 1 THEN
        RAISE EXCEPTION 'purge_people needs a wait of at least one day' USING ERRCODE = 'ML002';
    END IF;
    RETURN QUERY
        WITH gone AS (
            DELETE FROM catalog.person p
             WHERE p.id IN (SELECT u.id FROM catalog.uncredited_people(p_days) u)
               -- checked again under the row lock: a contribution added meanwhile keeps the person
               AND NOT EXISTS (SELECT 1 FROM catalog.contribution c WHERE c.person_id = p.id)
            RETURNING p.id)
        SELECT g.id FROM gone g ORDER BY g.id;
END;
$$;
REVOKE ALL ON FUNCTION catalog.purge_people(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION catalog.purge_people(integer) TO ml_app;
