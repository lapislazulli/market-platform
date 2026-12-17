#!/usr/bin/env bash
# Runs 2 extra copies of the orders service behind the gateway, shows the load being shared,
# then kills one copy while requests keep coming.     ->  make scale-demo
set -uo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
NET=$(docker inspect market-orders -f '{{range $k,$v := .NetworkSettings.Networks}}{{$k}}{{end}}')
IMG=$(docker inspect market-orders -f '{{.Config.Image}}')
ENVARGS=$(docker inspect market-orders -f '{{range .Config.Env}}-e {{.}} {{end}}' | sed 's/-e PATH=[^ ]* //; s/-e PYTHON[A-Z_]*=[^ ]* //; s/-e LANG=[^ ]* //; s/-e GPG_KEY=[^ ]* //')

cleanup() { docker rm -f market-orders-2 market-orders-3 >/dev/null 2>&1; }
cleanup
for n in 2 3; do eval docker run -d --name market-orders-$n --network "$NET" --network-alias orders $ENVARGS "$IMG" >/dev/null; done
for i in $(seq 1 30); do
  ok=0; for c in market-orders market-orders-2 market-orders-3; do docker exec $c python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=2)" >/dev/null 2>&1 && ok=$((ok+1)); done
  [ "$ok" = 3 ] && break; sleep 2
done
echo "instances healthy: $ok/3  (all answer to the name 'orders': $(docker exec market-gateway getent hosts orders | wc -l | tr -d ' ') addresses)"
sleep 11   # nginx re-resolves the name every 10 s

TOKEN=$(make -s token EMAIL=analyst@market.test)
count() { docker exec "$1" python -c "
import urllib.request,re
t=urllib.request.urlopen('http://localhost:8000/metrics').read().decode()
print(int(sum(float(l.rsplit(' ',1)[1]) for l in t.splitlines() if l.startswith('http_requests_total') and 'path=\"/v1/orders\"' in l)))"; }
b1=$(count market-orders); b2=$(count market-orders-2); b3=$(count market-orders-3)
fail=0; for i in $(seq 1 150); do c=$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $TOKEN" "http://localhost:8000/v1/orders?limit=5"); [ "$c" = 200 ] || fail=$((fail+1)); sleep 0.06; done
echo "150 requests through the gateway: $fail failed"
echo "requests handled per instance: orders=$(( $(count market-orders) - b1 ))  orders-2=$(( $(count market-orders-2) - b2 ))  orders-3=$(( $(count market-orders-3) - b3 ))"

echo "--- killing orders-2 while requests continue ---"
fail=0; ok=0
( sleep 2; docker stop market-orders-2 >/dev/null ) &
for i in $(seq 1 200); do c=$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $TOKEN" "http://localhost:8000/v1/orders?limit=5"); [ "$c" = 200 ] && ok=$((ok+1)) || fail=$((fail+1)); sleep 0.06; done
wait
echo "200 requests during the failure: $ok ok, $fail failed"
cleanup
echo "extra instances removed"
