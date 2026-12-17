-- one login role per service, passwords come from the container env (.env)
\getenv orders_pw     ORDERS_DB_PASSWORD
\getenv inventory_pw  INVENTORY_DB_PASSWORD
\getenv payments_pw   PAYMENTS_DB_PASSWORD
\getenv auth_pw       AUTH_DB_PASSWORD

SELECT format('CREATE ROLE orders_svc    LOGIN PASSWORD %L', :'orders_pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'orders_svc')
\gexec
SELECT format('CREATE ROLE inventory_svc LOGIN PASSWORD %L', :'inventory_pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'inventory_svc')
\gexec
SELECT format('CREATE ROLE payments_svc  LOGIN PASSWORD %L', :'payments_pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'payments_svc')
\gexec
SELECT format('CREATE ROLE auth_svc      LOGIN PASSWORD %L', :'auth_pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'auth_svc')
\gexec

-- services only work inside their own schema
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
