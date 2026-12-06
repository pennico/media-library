-- 0039 an edition whose file is still being built (D101). A file attached a part at a time, for example a
-- nightly read-along build that holds only the chapters read so far and replaces the previous build, reaches
-- 99 % at the end of each part. The KOReader sync then must not take that end for the end of the book: while
-- `growing` is set, a position at the end moves the open reading's progress but never finishes it (DESIGN.md
-- §13.1). The flag is the owner's tool's to set (medialib.web.writes.set_growing), labelled and audited like the
-- edition's other columns. No rows change here.

SELECT set_config('ml.source', 'system', true), set_config('ml.client', 'migration 0039', true);

ALTER TABLE catalog.edition ADD COLUMN growing boolean NOT NULL DEFAULT false;
COMMENT ON COLUMN catalog.edition.growing IS
    'Its file is still being built (a part at a time): reaching the end of the file is not finishing the book';

-- the guard is made again with the new column tracked
DROP TRIGGER b10_provenance ON catalog.edition;
CREATE TRIGGER b10_provenance BEFORE INSERT OR UPDATE ON catalog.edition
    FOR EACH ROW EXECUTE FUNCTION catalog.provenance_guard(
        'title', 'subtitle', 'language', 'publisher', 'published_on', 'published_precision',
        'pages', 'format', 'description', 'is_primary', 'deleted_at', 'growing');
