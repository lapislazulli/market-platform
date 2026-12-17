-- read-only role for the data lake extract. It can read orders, inventory and payments, never the auth schema.
-- A new monthly partition needs its own GRANT SELECT.
\getenv lake_pw LAKE_DB_PASSWORD

SELECT format('CREATE ROLE lake_reader LOGIN PASSWORD %L', :'lake_pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lake_reader')
\gexec

GRANT USAGE ON SCHEMA orders, inventory, payments TO lake_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA orders, inventory, payments TO lake_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA orders GRANT SELECT ON TABLES TO lake_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA inventory GRANT SELECT ON TABLES TO lake_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA payments GRANT SELECT ON TABLES TO lake_reader;
