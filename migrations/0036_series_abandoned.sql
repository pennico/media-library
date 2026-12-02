-- 0036 a series' status from its seasons (D93, after D45): a series with finished watches is Abandoned when a
-- season that had aired by its last watch was never watched, although none of its watches is a dropped one. The
-- commit-time check of status and readings (0003, DESIGN.md §4.3) lets such a series be Abandoned with a finished
-- watch; the app sets it (medialib/seasons.py). Everything else is checked as before. No rows change here.

SELECT set_config('ml.source', 'system', true), set_config('ml.client', 'migration 0036', true);

CREATE OR REPLACE FUNCTION library.check_entry(p_item bigint) RETURNS void
    LANGUAGE plpgsql
AS $$
DECLARE
    e library.entry;
    open_states text[];
    n_completed int;
    n_dropped int;
BEGIN
    SELECT * INTO e FROM library.entry WHERE item_id = p_item;
    IF NOT FOUND OR e.deleted_at IS NOT NULL THEN
        RETURN;
    END IF;
    SELECT coalesce(array_agg(state::text) FILTER (WHERE state IN ('in_progress', 'paused')), '{}'),
           count(*) FILTER (WHERE state = 'completed'),
           count(*) FILTER (WHERE state = 'dropped')
      INTO open_states, n_completed, n_dropped
      FROM library.consumption
     WHERE item_id = p_item AND deleted_at IS NULL;
    IF e.status IN ('in_progress', 'paused') THEN
        IF open_states <> ARRAY[e.status::text] THEN
            RAISE EXCEPTION 'item %: status % needs exactly one open reading in state %, found %',
                p_item, e.status, e.status, open_states USING ERRCODE = 'integrity_constraint_violation';
        END IF;
    ELSIF open_states <> '{}' THEN
        RAISE EXCEPTION 'item %: status % but a reading is still open (%)', p_item, e.status, open_states
            USING ERRCODE = 'integrity_constraint_violation';
    ELSIF e.status = 'completed' AND n_completed = 0 THEN
        RAISE EXCEPTION 'item %: status completed needs a completed reading', p_item
            USING ERRCODE = 'integrity_constraint_violation';
    ELSIF e.status = 'dropped' AND n_dropped = 0
          AND NOT (n_completed > 0 AND (SELECT kind = 'series' FROM catalog.media_item WHERE id = p_item)) THEN
        RAISE EXCEPTION 'item %: status dropped needs a dropped reading', p_item
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
END;
$$;
