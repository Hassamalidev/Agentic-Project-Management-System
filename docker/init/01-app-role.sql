-- Runs once, on first initialisation of the Postgres data volume.
--
-- Why a second role exists
-- -----------------------
-- POSTGRES_USER ("pm") is a SUPERUSER, and superusers bypass row-level security
-- unconditionally - FORCE ROW LEVEL SECURITY binds the table *owner*, not a
-- superuser. Running the application as "pm" would therefore make every RLS
-- policy decorative while looking perfectly healthy.
--
-- So: "pm" owns the schema and runs migrations; "pm_app" is what the API
-- connects as. NOBYPASSRLS is stated explicitly rather than relied on as a
-- default, because this is the property the whole isolation layer rests on.
--
-- The equivalent on Neon is in docs/004-deployment.md.

CREATE ROLE pm_app WITH LOGIN PASSWORD 'pm_app' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;

GRANT USAGE ON SCHEMA public TO pm_app;

-- Existing objects (none yet at init time, but harmless and keeps this script
-- correct if it is ever re-run against a populated database).
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO pm_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO pm_app;

-- Anything Alembic creates later is granted automatically, so adding a table in
-- Phase 2 does not require remembering to come back here.
ALTER DEFAULT PRIVILEGES FOR ROLE pm IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO pm_app;
ALTER DEFAULT PRIVILEGES FOR ROLE pm IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO pm_app;
