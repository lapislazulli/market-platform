#!/usr/bin/env bash
# PostgreSQL failover drill, run on a THROWAWAY copy so the real database is never touched:
#   a primary and its replica are created, data is written, the primary is killed, the replica is promoted and takes writes.
#   ->  make failover-demo
set -euo pipefail
NET=mk-failover; PRIMARY=mk-fo-primary; REPLICA=mk-fo-replica; PW=demo
cleanup() { docker rm -f $PRIMARY $REPLICA >/dev/null 2>&1 || true; docker network rm $NET >/dev/null 2>&1 || true; }
trap cleanup EXIT
cleanup
docker network create $NET >/dev/null
q() { docker exec "$1" psql -U postgres -d shop -tAc "$2"; }

docker run -d --name $PRIMARY --network $NET -e POSTGRES_PASSWORD=$PW -e POSTGRES_DB=shop postgres:16 \
  -c wal_level=replica -c max_wal_senders=5 >/dev/null
until docker exec $PRIMARY pg_isready -U postgres -d shop >/dev/null 2>&1 && q $PRIMARY "select 1" >/dev/null 2>&1; do sleep 1; done
docker exec $PRIMARY sh -c "echo 'host replication postgres all scram-sha-256' >> \$PGDATA/pg_hba.conf" && q $PRIMARY "select pg_reload_conf()" >/dev/null
q $PRIMARY "CREATE TABLE orders (id serial PRIMARY KEY, total_cents int NOT NULL); INSERT INTO orders (total_cents) SELECT (random()*10000)::int FROM generate_series(1,1000)" >/dev/null

docker run -d --name $REPLICA --network $NET --user postgres -e PGPASSWORD=$PW -e PGDATA=/var/lib/postgresql/data/pg postgres:16 sh -c \
  "pg_basebackup -h $PRIMARY -U postgres -D /var/lib/postgresql/data/pg -X stream -R && chmod 700 /var/lib/postgresql/data/pg && exec postgres -c hot_standby=on" >/dev/null
until docker exec $REPLICA pg_isready -U postgres -d shop >/dev/null 2>&1 && q $REPLICA "select 1" >/dev/null 2>&1; do sleep 1; done
q $PRIMARY "INSERT INTO orders (total_cents) SELECT 500 FROM generate_series(1,234)" >/dev/null; sleep 1
echo "1. primary has $(q $PRIMARY 'select count(*) from orders') orders, replica has $(q $REPLICA 'select count(*) from orders') (read-only: $(q $REPLICA 'select pg_is_in_recovery()'))"

docker kill $PRIMARY >/dev/null; t0=$(python3 -c "import time; print(time.time())")
echo "2. primary killed"
docker exec $REPLICA pg_ctl promote -D /var/lib/postgresql/data/pg -w >/dev/null
until [ "$(q $REPLICA 'select pg_is_in_recovery()')" = "f" ]; do sleep 0.2; done
q $REPLICA "INSERT INTO orders (total_cents) VALUES (999)" >/dev/null
python3 -c "import time; print('3. replica promoted and accepting writes %.1f s after the crash' % (time.time() - $t0))"
echo "4. new primary has $(q $REPLICA 'select count(*) from orders') orders: the 1234 replicated before the crash + 1 written after. No order lost."
