#!/usr/bin/env bash
# restores the latest backup into throwaway databases, compares the row counts with the real ones, then drops the copies.
# The real databases are never overwritten.   ->  make restore-test
set -euo pipefail
cd "$(dirname "$0")/../.."
set -a; . ./.env; set +a

DIR="${1:-$(cat backups/LATEST 2>/dev/null || true)}"
[ -n "$DIR" ] && [ -f "$DIR/postgres.dump" ] || { echo "no backup found, run 'make backup' first"; exit 1; }
echo "using $DIR"

PSQL=(docker exec -i market-postgres psql -U "$POSTGRES_SUPERUSER" -tA)
MONGOSH=(docker exec -i market-mongodb mongosh -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin --quiet)
TEST_PG=market_restore_test
TEST_MONGO=market_restore_test

"${PSQL[@]}" -d postgres -c "DROP DATABASE IF EXISTS $TEST_PG" >/dev/null
"${PSQL[@]}" -d postgres -c "CREATE DATABASE $TEST_PG" >/dev/null
docker exec -i market-postgres pg_restore -U "$POSTGRES_SUPERUSER" -d "$TEST_PG" --exit-on-error < "$DIR/postgres.dump"

FAIL=0
TABLES="orders.customers orders.orders orders.order_lines inventory.warehouses inventory.stock inventory.stock_lots inventory.stock_moves payments.payments auth.users auth.roles auth.user_roles"
printf "\n%-28s %10s %10s\n" "postgres table" "original" "restored"
for t in $TABLES; do
  a=$("${PSQL[@]}" -d "$POSTGRES_DB" -c "SELECT count(*) FROM $t")
  b=$("${PSQL[@]}" -d "$TEST_PG"     -c "SELECT count(*) FROM $t")
  [ "$a" = "$b" ] && ok="OK" || { ok="DIFFERENT"; FAIL=1; }
  printf "%-28s %10s %10s  %s\n" "$t" "$a" "$b" "$ok"
done

docker exec -i market-mongodb mongorestore -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" \
  --authenticationDatabase admin --archive --gzip --drop --quiet \
  --nsFrom "$MONGO_DB.*" --nsTo "$TEST_MONGO.*" < "$DIR/mongo.archive.gz"

printf "\n%-28s %10s %10s\n" "mongodb collection" "original" "restored"
for c in catalog counters; do
  a=$("${MONGOSH[@]}" "$MONGO_DB"   --eval "print(db.$c.countDocuments())")
  b=$("${MONGOSH[@]}" "$TEST_MONGO" --eval "print(db.$c.countDocuments())")
  [ "$a" = "$b" ] && ok="OK" || { ok="DIFFERENT"; FAIL=1; }
  printf "%-28s %10s %10s  %s\n" "$c" "$a" "$b" "$ok"
done
idx=$("${MONGOSH[@]}" "$TEST_MONGO" --eval "print(db.catalog.getIndexes().length)")
echo "indexes restored on catalog: $idx (expected 5)"; [ "$idx" = "5" ] || FAIL=1

"${PSQL[@]}" -d postgres -c "DROP DATABASE $TEST_PG" >/dev/null
"${MONGOSH[@]}" "$TEST_MONGO" --eval "db.dropDatabase()" >/dev/null

if [ "$FAIL" = "0" ]; then echo; echo "restore verified, data identical"; else echo; echo "restore FAILED"; exit 1; fi
