-- role used by the read replica to stream changes from the primary
\getenv repl_pw REPLICATOR_PASSWORD

SELECT format('CREATE ROLE replicator WITH REPLICATION LOGIN PASSWORD %L', :'repl_pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'replicator')
\gexec
