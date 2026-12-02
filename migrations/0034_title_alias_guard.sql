-- 0034 titles in other languages and document aliases follow the owner rule in the database too (D12, D54):
-- like the other link tables with a source column (0004), a row the owner added is changed or removed only by
-- the owner, only the owner adds rows as the owner, and a locked item's titles (or a locked book's document ids)
-- are the owner's to change. Until now only the app's code kept to this.

SELECT set_config('ml.source', 'system', true), set_config('ml.client', 'migration 0034', true);

CREATE OR REPLACE FUNCTION catalog.row_locked(tbl text, r jsonb) RETURNS boolean
    LANGUAGE sql STABLE
RETURN CASE tbl
    WHEN 'media_item' THEN coalesce((r ->> 'locked')::boolean, false)
    WHEN 'edition' THEN catalog.item_locked((r ->> 'work_id')::bigint)
    WHEN 'edition_file' THEN catalog.edition_locked((r ->> 'edition_id')::bigint)
    WHEN 'cover' THEN coalesce(catalog.edition_locked((r ->> 'edition_id')::bigint), false)
                      OR catalog.item_locked((r ->> 'item_id')::bigint)
    WHEN 'contribution' THEN catalog.item_locked((r ->> 'item_id')::bigint)
                             OR catalog.edition_locked((r ->> 'edition_id')::bigint)
    WHEN 'external_id' THEN catalog.item_locked((r ->> 'item_id')::bigint)
                            OR catalog.edition_locked((r ->> 'edition_id')::bigint)
    WHEN 'item_tag' THEN catalog.item_locked((r ->> 'item_id')::bigint)
    WHEN 'group_member' THEN catalog.item_locked((r ->> 'item_id')::bigint)
    WHEN 'item_title' THEN catalog.item_locked((r ->> 'item_id')::bigint)
    WHEN 'document_alias' THEN catalog.edition_locked((r ->> 'edition_id')::bigint)
    ELSE false
END;

CREATE TRIGGER b10_source BEFORE INSERT OR UPDATE OR DELETE ON catalog.item_title
    FOR EACH ROW EXECUTE FUNCTION catalog.source_guard();
CREATE TRIGGER b10_source BEFORE INSERT OR UPDATE OR DELETE ON catalog.document_alias
    FOR EACH ROW EXECUTE FUNCTION catalog.source_guard();
