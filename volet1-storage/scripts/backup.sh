#!/usr/bin/env bash
# dumps postgres (pg_dump) and mongodb (mongodump) into backups/<timestamp>/   ->  make backup
set -euo pipefail
cd "$(dirname "$0")/../.."
set -a; . ./.env; set +a

DIR="backups/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$DIR"

echo "postgres..."
docker exec market-postgres pg_dump -U "$POSTGRES_SUPERUSER" -d "$POSTGRES_DB" -Fc > "$DIR/postgres.dump"

echo "mongodb..."
docker exec market-mongodb mongodump -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" \
  --authenticationDatabase admin --db "$MONGO_DB" --archive --gzip --quiet > "$DIR/mongo.archive.gz"

ls -lh "$DIR" | tail -n +2
echo "$DIR" > backups/LATEST
echo "backup done: $DIR"
