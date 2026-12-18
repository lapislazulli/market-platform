#!/usr/bin/env bash
# One command, from a fresh clone to a running platform with real data:   make all
#   .env -> containers -> seed -> kafka topic -> streaming + replica -> real data -> data lake -> checks
# External sources (Open Food Facts, address API) can be slow: those steps warn instead of stopping everything.
set -uo pipefail
cd "$(dirname "$0")/.."
step() { printf "\n\033[1m== %s\033[0m\n" "$*"; }
warn() { printf "\033[33m   ! %s\033[0m\n" "$*"; }
healthy() { [ "$(docker inspect -f '{{.State.Health.Status}}' "$1" 2>/dev/null)" = healthy ]; }
wait_healthy() {
  for c in "$@"; do
    for _ in $(seq 1 90); do healthy "$c" && break; sleep 2; done
    healthy "$c" && echo "   $c ok" || { echo "   $c did not become healthy:"; docker logs --tail 15 "$c"; exit 1; }
  done
}
t0=$(date +%s)

step "1/8 configuration"
command -v docker >/dev/null || { echo "docker is required"; exit 1; }
docker info >/dev/null 2>&1 || { echo "docker is not running: start Docker Desktop"; exit 1; }
command -v python3 >/dev/null || { echo "python3 is required (for the data loaders)"; exit 1; }
if [ ! -f .env ]; then cp .env.example .env; echo "   .env created from .env.example (change the passwords for anything else than a demo)"; else echo "   .env found"; fi
set -a; . ./.env; set +a

step "2/8 containers (build and start)"
docker compose up -d --build || exit 1
wait_healthy market-postgres market-mongodb market-minio market-auth market-stock market-payment market-catalog market-orders market-dashboard market-tracking

step "3/8 demo data (postgres + mongodb, safe to run twice)"
docker exec -i market-postgres psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_SUPERUSER" -d "$POSTGRES_DB" < volet1-storage/postgres/scripts/seed.sql || exit 1
docker exec -i market-mongodb mongosh -u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin "$MONGO_DB" --quiet \
  < volet1-storage/mongodb/scripts/seed.js | grep "\[seed\]" || exit 1

step "4/8 kafka topics, spark streaming job, postgres replica"
for _ in $(seq 1 30); do docker exec market-kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list >/dev/null 2>&1 && break; sleep 2; done
for t in orders.events clicks.events stock.events deliveries.events; do
  docker exec market-kafka /opt/kafka/bin/kafka-topics.sh --create --if-not-exists --topic "$t" --bootstrap-server localhost:9092 \
    --partitions 3 --replication-factor 1 >/dev/null && echo "   topic $t (3 partitions)"
done
docker compose --profile streaming --profile ha up -d --build streaming postgres-replica || exit 1
wait_healthy market-postgres-replica

step "5/8 real data: stores (address API) and products (Open Food Facts)"
for _ in $(seq 1 30); do curl -s -o /dev/null -w '%{http_code}' http://localhost:8000/health | grep -q 200 && break; sleep 2; done
python3 loaders/load_stores.py || warn "store loading failed, re-run: python3 loaders/load_stores.py"
python3 loaders/load_openfoodfacts.py 35 || warn "product loading incomplete, re-run: python3 loaders/load_openfoodfacts.py"
python3 loaders/cache_images.py || warn "photos not copied (image server unavailable), re-run later: python3 loaders/cache_images.py"

step "6/8 real orders (Instacart sample)"
if [ -f data/instacart_sample/orders.csv ]; then echo "   sample already there"
elif [ -f "${INSTACART_DIR:-$HOME/Downloads/archive-2}/orders.csv" ]; then python3 loaders/instacart_sample.py || warn "instacart sample failed"
else warn "Instacart CSVs not found (download them from Kaggle into ~/Downloads/archive-2 or set INSTACART_DIR): replay and lake are skipped"; fi

step "7/8 data lake (raw -> staging -> curated -> consumption)"
if [ -f data/instacart_sample/orders.csv ]; then
  docker compose --profile lake run --build --rm -T lake python pipeline.py all 2>  docker compose --profile lake run --rm -T lake python pipeline.py all 2>&11 | tr '\r' '\n' | grep -E "^== |rows|integration|catalogued|^done|Error|Traceback" | tail -40
else warn "skipped (needs the Instacart sample)"; fi

step "8/8 checks"
status() { printf "   %-34s %s\n" "$1" "$2"; }
status "gateway"                "$(curl -s -o /dev/null -w '%{http_code}' http://localhost:8000/health)"
status "orders without a token" "$(curl -s -o /dev/null -w '%{http_code}' http://localhost:8000/v1/orders) (expect 401)"
status "public catalog"         "$(curl -s -X POST http://localhost:8000/v1/graphql -H 'Content-Type: application/json' -d '{"query":"{ products(limit: 500) { productId } }"}' | python3 -c 'import sys,json; print(len(json.load(sys.stdin)["data"]["products"]), "products")')"
status "stores"                 "$(docker exec market-postgres psql -U "$POSTGRES_SUPERUSER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM inventory.warehouses WHERE kind='store'")"
status "stock lots"             "$(docker exec market-postgres psql -U "$POSTGRES_SUPERUSER" -d "$POSTGRES_DB" -tAc 'SELECT count(*) FROM inventory.stock_lots')"
status "replica in sync"        "$(docker exec market-postgres psql -U "$POSTGRES_SUPERUSER" -d "$POSTGRES_DB" -tAc "SELECT state FROM pg_stat_replication" | head -1)"
status "streaming job"          "$(docker inspect -f '{{.State.Status}}' market-streaming)"
echo
echo "   ready in $(( ($(date +%s) - t0) / 60 )) min $(( ($(date +%s) - t0) % 60 )) s"
echo "   app http://localhost:8000/app/   grafana http://localhost:3000   jaeger http://localhost:16686   minio http://localhost:9001"
echo "   accounts: admin@ / catalog@ / analyst@ / logistics@ / customer@market.test, password = DEMO_PASSWORD in .env"
echo "   next: make replay (a day of real orders through kafka and spark), see docs/DEMO.md"
