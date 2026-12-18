#!/usr/bin/env bash
# Guided failure simulations for the Market platform. Each scenario prints a banner, what to watch, then runs.
#   ./scripts/demo_pannes.sh            -> all scenarios, pausing between them
#   ./scripts/demo_pannes.sh a c        -> only scenarios A and C
#   NOPAUSE=1 ./scripts/demo_pannes.sh  -> no pauses
# Scenarios: g security | c concurrency | a service crash | b scaling | d streaming crash | e db failover | f data lake
# Needs the stack up (make all). Scenario E needs the replica (make replica).
set -uo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
G=${G:-http://localhost:8000}

B=$'\033[1m'; C=$'\033[36m'; Y=$'\033[33m'; R=$'\033[31m'; Gr=$'\033[32m'; N=$'\033[0m'
banner() { printf "\n${B}${C}============================================================\n %s\n============================================================${N}\n" "$1"; }
watch()  { printf "${Y}Watch: %s${N}\n" "$1"; }
say()    { printf "${B}> %s${N}\n" "$1"; }
ok()     { printf "${Gr}%s${N}\n" "$1"; }
pause()  { [ -n "${NOPAUSE:-}" ] || { printf "${B}[Enter to continue]${N}"; read -r _; }; }

tok() { make -s token EMAIL="$1" 2>/dev/null; }
preflight() {
  curl -s -o /dev/null --max-time 5 "$G/health" || curl -s -o /dev/null --max-time 5 "$G/app/" \
    || { printf "${R}Gateway not reachable on %s. Run: make all${N}\n" "$G"; exit 1; }
  CUST=$(tok customer@market.test); ADMIN=$(tok admin@market.test); ANALYST=$(tok analyst@market.test)
  [ -n "$CUST" ] && [ -n "$ANALYST" ] || { printf "${R}Could not get tokens. Check DEMO_PASSWORD in .env.${N}\n"; exit 1; }
}
place_order() { # $1 = label ; prints HTTP code and time
  curl -s -o /dev/null -w "$1 -> HTTP %{http_code} in %{time_total}s\n" -X POST "$G/v1/orders" \
    -H "Authorization: Bearer $CUST" -H 'Content-Type: application/json' -H "Idempotency-Key: pannes-$1-$RANDOM$RANDOM" \
    -d '{"customer":{"email":"customer@market.test","full_name":"Demo Panne"},"lines":[{"product_id":1,"qty":1}]}'
}
pg() { docker exec market-postgres psql -U "$POSTGRES_SUPERUSER" -d "$POSTGRES_DB" "$@"; }

s_g() {
  banner "G. Security and isolation (no crash)"
  watch "401 without token, 403 for the wrong role, and a service role cannot read another service's schema"
  say "No token:";            curl -s -o /dev/null -w "GET /v1/orders -> HTTP %{http_code}\n" "$G/v1/orders"
  say "Analyst creates an order (forbidden):"
  curl -s -o /dev/null -w "POST /v1/orders as analyst -> HTTP %{http_code}\n" -X POST "$G/v1/orders" -H "Authorization: Bearer $ANALYST" \
    -H 'Content-Type: application/json' -H "Idempotency-Key: g-$RANDOM" -d '{"customer":{"email":"a@b.test","full_name":"T"},"lines":[{"product_id":1,"qty":1}]}'
  say "orders_svc reads the payments schema:"
  docker exec market-postgres psql -U orders_svc -d "$POSTGRES_DB" -c "SELECT * FROM payments.payments LIMIT 1;" 2>&1 | head -3
}

s_c() {
  banner "C. Concurrency: 80 buyers, 30 units"
  watch "30 paid, 50 refused cleanly, zero oversold (ACID, ADR-001)"
  python3 tests/e2e/concurrency.py
}

s_a() {
  banner "A. Stock service crashes: circuit breaker and graceful degradation"
  watch "Grafana: service DOWN, alert ServiceDown (2-5 s). Prometheus /alerts: CircuitBreakerOpen. Rejections get fast from the 4th order."
  say "Baseline, everything up:"; place_order baseline
  pause
  say "docker stop market-stock"; docker stop market-stock >/dev/null
  trap 'docker start market-stock >/dev/null 2>&1' EXIT   # never leave Stock stopped if the script is interrupted
  for i in 1 2 3 4 5 6; do place_order "down-$i"; done
  say "Reads stay available (CAP: availability for non-critical reads). 'available' is null:"
  curl -s -X POST "$G/v1/graphql" -H 'Content-Type: application/json' \
    -d '{"query":"{ products(limit:2){ name priceCents available } }"}'; echo
  say "Dashboard still answers:"; curl -s -H "Authorization: Bearer $ANALYST" "$G/v1/dashboard/summary" | head -c 300; echo
  pause
  say "docker start market-stock"; docker start market-stock >/dev/null; trap - EXIT
  say "Waiting for recovery..."
  for i in $(seq 1 30); do
    c=$(curl -s -o /dev/null -w '%{http_code}' -X POST "$G/v1/orders" -H "Authorization: Bearer $CUST" -H 'Content-Type: application/json' \
      -H "Idempotency-Key: rec-$RANDOM$RANDOM" -d '{"customer":{"email":"customer@market.test","full_name":"Demo Panne"},"lines":[{"product_id":1,"qty":1}]}')
    [ "$c" = 201 ] && { ok "Orders accepted again (HTTP 201) after ~$((i*2)) s"; break; }; sleep 2
  done
  say "Trace of an order across orders, catalog, stock, payment: http://localhost:16686 (service: orders)"
}

s_b() {
  banner "B. Horizontal scaling, then an instance is killed under load"
  watch "Requests split across 3 Orders copies; 0 failures when one is stopped"
  make scale-demo
}

s_d() {
  banner "D. Spark streaming job stops mid-flow, then catches up"
  watch "Grafana: pipeline lag grows then drops. Totals in analytics.kpi_minute must match orders.orders."
  if ! docker ps --format '{{.Names}}' | grep -q '^market-streaming$'; then
    printf "${R}market-streaming is not running. Run: make streaming${N}\n"; return
  fi
  say "Start the replay in a second terminal now:  make replay   (6 min, includes a payment failure spike)"
  pause
  say "docker stop market-streaming"; docker stop market-streaming >/dev/null
  trap 'docker start market-streaming >/dev/null 2>&1' EXIT
  say "Kafka keeps receiving events while Spark is down. Wait about 1 minute, then continue."
  pause
  say "docker start market-streaming"; docker start market-streaming >/dev/null; trap - EXIT
  say "Wait ~15 s for catch-up from the checkpoint..."; sleep 15
  say "Reconciliation:"
  pg -c "SELECT sum(orders) AS spark_orders, sum(revenue_cents) AS spark_revenue_cents FROM analytics.kpi_minute"
  pg -c "SELECT count(*) AS pg_orders, sum(total_cents) AS pg_revenue_cents FROM orders.orders WHERE status IN ('paid','preparing','shipped','delivered')"
  echo "Compare for the same period. If the replay is still running, rerun the two queries once it ends."
}

s_e() {
  banner "E. PostgreSQL primary dies, replica is promoted"
  watch "Promotion in ~0.3 s, no committed order lost. Limit to state: the failover is manual (no Patroni)."
  say "Real replica state (read-only copy):"
  docker exec market-postgres-replica psql -U "$POSTGRES_SUPERUSER" -d "$POSTGRES_DB" -tAc "select 'in_recovery='||pg_is_in_recovery()" 2>&1 | head -2 \
    || echo "(replica not started: make replica)"
  pause
  say "Drill on a throwaway primary and replica (the real database is not touched):"
  make failover-demo
}

s_f() {
  banner "F. Data lake: quarantine, time-travel rollback, compaction"
  watch "Bad rows quarantined, table 476 -> 74 -> 476 rows, 80 files -> 1"
  make lake-demo
}

run() { case "$1" in g) s_g;; c) s_c;; a) s_a;; b) s_b;; d) s_d;; e) s_e;; f) s_f;; *) echo "unknown scenario: $1"; return;; esac; }

preflight
if [ $# -gt 0 ]; then list=("$@"); else list=(g c a b d e f); fi
for s in "${list[@]}"; do
  run "$(printf '%s' "$s" | tr 'A-Z' 'a-z')"
  pause
done
banner "Done"
