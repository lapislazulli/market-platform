#!/bin/sh
# read replica: on first start, copies the primary with pg_basebackup, then follows it (hot standby, read-only)
set -e
if [ ! -s "$PGDATA/PG_VERSION" ]; then
  until pg_isready -h postgres -p 5432 >/dev/null 2>&1; do sleep 1; done
  echo "copying the primary..."
  PGPASSWORD="$REPLICATOR_PASSWORD" pg_basebackup -h postgres -U replicator -D "$PGDATA" -X stream -R -P
  chmod 700 "$PGDATA"
fi
exec postgres -c hot_standby=on
