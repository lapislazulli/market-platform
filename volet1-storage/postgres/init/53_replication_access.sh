#!/bin/sh
# lets the read replica connect for streaming replication (runs once, at the first start of the database)
set -e
grep -q "replication replicator" "$PGDATA/pg_hba.conf" || echo "host replication replicator all scram-sha-256" >> "$PGDATA/pg_hba.conf"
