-- 0035 places to watch: the app adds a place and moves Other to the end (D51), so it inserts and changes
-- position only. 0017 granted UPDATE (position), but the table-wide UPDATE from 0008's default privileges
-- was still there, so the app could also rename a place. Only the column grant stays.

SELECT set_config('ml.source', 'system', true), set_config('ml.client', 'migration 0035', true);

REVOKE UPDATE ON library.platform FROM ml_app;      -- also drops the column grants
GRANT UPDATE (position) ON library.platform TO ml_app;
