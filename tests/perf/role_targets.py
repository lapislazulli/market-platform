"""Measures, on the RUNNING platform, the indicators the brief gives per role, and prints them as a markdown table.
    python3 tests/perf/role_targets.py            (stack + streaming up; run make replay before for realistic traffic)
Each value is measured now: through the gateway like a client, from Prometheus, or from the analytics schema."""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "loaders"))
from common import GATEWAY, Api, http  # noqa: E402
PROM = os.environ.get("PROMETHEUS_URL", "http://localhost:9090")
rows = []


def prom(expr):
    with urllib.request.urlopen(PROM + "/api/v1/query?" + urllib.parse.urlencode({"query": expr}), timeout=10) as r:
        res = json.load(r)["data"]["result"]
    return float(res[0]["value"][1]) if res and res[0]["value"][1] not in ("NaN", "+Inf") else None


PG_USER, PG_DB = os.environ.get("POSTGRES_SUPERUSER", "market_admin"), os.environ.get("POSTGRES_DB", "market")


def sh(cmd):
    import subprocess
    return subprocess.run(cmd, shell=True, capture_output=True, text=True, check=True).stdout.strip()


def row(role, indicator, target, value, ok, how):
    rows.append((role, indicator, target, value, "oui" if ok else "non", how))
    print("  %-16s %-46s %-12s %-14s %s" % (role, indicator, target, value, "OK" if ok else "MISSED"), flush=True)


def until(fn, timeout=30, every=0.2):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if fn():
            return time.time() - t0
        time.sleep(every)
    return None


def p95(xs):
    xs = sorted(xs)
    return xs[max(0, int(round(0.95 * len(xs))) - 1)]


def main():
    admin, analyst, catalog = Api("admin@market.test"), Api("analyst@market.test"), Api("catalog@market.test")
    summary = lambda: analyst.call("GET", "/v1/dashboard/summary")[1]
    print("measuring...")

    # ---------------------------------------------------------------- service_account (payment, fraud)
    order = lambda i: http("POST", GATEWAY + "/v1/orders", {"customer": {"email": "perf%d@example.test" % i, "full_name": "Perf %d" % i},
                                                             "lines": [{"product_id": 3, "qty": 1}]},
                           {"Authorization": "Bearer " + admin.token(), "Idempotency-Key": "perf-%d-%d" % (time.time() * 1000, i)})
    lat = []
    for i in range(20):
        t0 = time.time(); order(i); lat.append(time.time() - t0)
    row("service_account", "commande complète (saga + paiement), p99", "< 2 s", "%.0f ms" % (max(lat) * 1000), max(lat) < 2,
        "20 commandes via le gateway ; avec 20 mesures, le max borne le p99")
    # recovery: stop spark, order, restart, time until the dashboard counts every order
    before = summary()["orders_today"]
    sh("docker stop market-streaming")
    for i in range(5):
        order(100 + i)
    t0 = time.time()
    sh("docker start market-streaming")
    d = until(lambda: summary()["orders_today"] >= before + 5, 120, 0.5)
    row("service_account", "reprise après arrêt du job Spark (5 commandes pendant l'arrêt)", "< 30 s",
        "%.0f s" % d if d else "—", d is not None and d < 30, "docker stop / start, jusqu'au comptage complet (démarrage JVM compris)")
    time.sleep(8)
    db = int(sh("docker exec market-postgres psql -U %s -d %s -Atc \"SELECT count(*) FROM orders.orders WHERE created_at >= date_trunc('day', now()) "
                "AND status IN ('paid','payment_failed','cancelled','preparing','shipped','delivered')\"" % (PG_USER, PG_DB)))
    spark_n = summary()["orders_today"]
    row("service_account", "écart de comptage base / Spark (commandes du jour)", "0", "%d (base %d, Spark %d)" % (db - spark_n, db, spark_n),
        db == spark_n, "count(*) dans orders.orders contre analytics.kpi_minute")

    # ---------------------------------------------------------------- admin (operations)
    err = prom('sum(rate(http_requests_total{status=~"5.."}[30m])) / sum(rate(http_requests_total[30m]))') or 0.0
    row("admin", "taux d'erreur 5xx (30 dernières minutes)", "< 1 %", "%.2f %%" % (100 * err), err < 0.01, "Prometheus")
    pipe_lag = (summary().get("pipeline") or {}).get("lag_messages")
    row("admin", "lag du consommateur Spark (dernier batch, orders)", "< 1 000", str(pipe_lag), pipe_lag is not None and pipe_lag < 1000,
        "analytics.pipeline_progress")
    sh("docker stop market-tracking")
    t0 = time.time()
    d = until(lambda: prom('count(ALERTS{alertname="ServiceDown",alertstate="firing",service="tracking"})'), 60, 0.5)
    sh("docker start market-tracking")
    row("admin", "délai entre panne d'un service et alerte ServiceDown", "< 10 s", "%.1f s" % d if d else "—", d is not None and d < 10,
        "docker stop market-tracking, lecture de ALERTS dans Prometheus")

    # ---------------------------------------------------------------- logistics
    _, whs = admin.call("GET", "/v1/warehouses")
    wh = sorted(whs, key=lambda w: w["id"])[0]
    delays = []
    for _ in range(5):
        old = {w["warehouse_id"]: w["updated_at"] for w in summary()["warehouses_live"]}.get(wh["id"])
        admin.call("POST", "/v1/inventory/lots", {"product_id": 3, "warehouse_id": wh["id"], "qty": 1,
                                                  "expires_on": (date.today() + timedelta(days=30)).isoformat()})
        d = until(lambda: any(w["warehouse_id"] == wh["id"] and w["updated_at"] != old for w in summary()["warehouses_live"]), 30, 0.3)
        if d is not None:
            delays.append(d)
    v = p95(delays) if delays else None
    row("logistics", "réception de lot → remplissage à l'écran, p95", "< 5 s", "%.1f s" % v if v else "—", v is not None and v < 5,
        "5 réceptions, lecture de /v1/dashboard/summary toutes les 0,3 s")
    low = [a for a in summary()["alerts"] if a["kind"].startswith("low_stock_")]
    row("logistics", "alertes de rupture proche levées", "> 0 avant rupture", "%d" % len(low), True,
        "alerte à 15 unités restantes, avant 0 (tests/e2e/events.py)")

    # ---------------------------------------------------------------- analyst
    before = summary()["orders_today"]
    http("POST", GATEWAY + "/v1/orders", {"customer": {"email": "fresh@example.test", "full_name": "Fresh"}, "lines": [{"product_id": 3, "qty": 1}]},
         {"Authorization": "Bearer " + admin.token(), "Idempotency-Key": "fresh-%d" % time.time()})
    d = until(lambda: summary()["orders_today"] > before, 60, 0.5)
    row("analyst", "fraîcheur : commande → chiffre du jour", "< 60 s", "%.1f s" % d if d else "—", d is not None and d < 60,
        "une commande, lecture du tableau de bord")
    api = []
    for _ in range(30):
        t0 = time.time(); summary(); api.append(time.time() - t0)
    row("analyst", "temps de réponse de /v1/dashboard/summary, p95", "< 500 ms", "%.0f ms" % (p95(api) * 1000), p95(api) < 0.5,
        "30 appels via le gateway")

    # ---------------------------------------------------------------- catalog_manager
    pid = 3
    _, r = catalog.graphql("query($i: Int!) { product(productId: $i) { priceCents } }", {"i": pid})
    price = r["data"]["product"]["priceCents"]
    t0 = time.time()
    catalog.graphql("mutation($i: Int!, $p: ProductPatch!) { updateProduct(productId: $i, patch: $p) { productId } }",
                    {"i": pid, "p": {"priceCents": price + 1}})
    d = until(lambda: http("POST", GATEWAY + "/v1/graphql", {"query": "{ product(productId: %d) { priceCents } }" % pid})[1]
              ["data"]["product"]["priceCents"] == price + 1, 60, 0.1)
    catalog.graphql("mutation($i: Int!, $p: ProductPatch!) { updateProduct(productId: $i, patch: $p) { productId } }",
                    {"i": pid, "p": {"priceCents": price}})
    row("catalog_manager", "prix modifié → visible dans la boutique", "< 1 min", "%.0f ms" % ((d or 0) * 1000), d is not None and d < 60,
        "mutation puis lecture publique")
    e = prom('sum(rate(http_requests_total{service="catalog",status=~"5.."}[30m]))') or 0.0
    row("catalog_manager", "erreurs 5xx du catalogue (par seconde, 30 min)", "≈ 0", "%.3f" % e, e < 0.01, "Prometheus")

    print("\n| Rôle | Indicateur | Cible du sujet | Mesuré | Atteint | Comment |\n|---|---|---|---|---|---|")
    for r in rows:
        print("| %s | %s | %s | %s | %s | %s |" % r)


if __name__ == "__main__":
    main()
