"""Replays one day of real Instacart orders through the Orders API, with time compressed.

Instacart only gives hour of day and day of week, so a whole day is played in a few minutes. Its departments are mapped to
our food categories, and each Instacart product always maps to the same catalog product (reorders stay reorders).

    python3 loaders/replay_instacart.py [--minutes 4] [--every 20] [--dow 0] [--spike 0] [--dry-run]
      --minutes  how long the 24 simulated hours take          --every  keep 1 order in N (keeps stock from running dry)
      --spike N  after half of the day, send N orders that the payment service refuses (over 200 EUR)
      --abandon N  one visit in N fills a cart and leaves without ordering (site events only, Instacart has no such data)
Each order also sends its visit to /v1/events (page view, product views, add to cart, checkout) for the clicks.events topic.
"""
import argparse
import csv
import os
import sys
import time
from collections import Counter, defaultdict

from common import Api, GATEWAY, http

DIR = os.path.join(os.path.dirname(__file__), "..", "data", "instacart_sample")
CATEGORY = {"dairy eggs": "Produits laitiers", "bakery": "Boulangerie", "meat seafood": "Charcuterie", "deli": "Plats préparés",
            "frozen": "Surgelés", "beverages": "Boissons", "produce": "Fruits et légumes"}


def load_catalog(api):
    status, res = api.graphql("{ products(limit: 500) { productId category attributes } }")
    by_cat = defaultdict(list)
    for p in res["data"]["products"]:
        if (p["attributes"] or {}).get("source") == "openfoodfacts":
            by_cat[p["category"]].append(p["productId"])
    return {c: sorted(ids) for c, ids in by_cat.items()}


def build_day(dow, every, catalog):
    dept = {r["product_id"]: r["department"] for r in csv.DictReader(open(os.path.join(DIR, "products.csv"), encoding="utf-8"))}
    orders = {}
    for r in csv.DictReader(open(os.path.join(DIR, "orders.csv"))):
        if int(r["order_dow"]) == dow and int(r["order_id"]) % every == 0:
            orders[r["order_id"]] = {"user": r["user_id"], "hour": int(r["order_hour_of_day"]), "lines": Counter()}
    for r in csv.DictReader(open(os.path.join(DIR, "order_lines.csv"))):
        o = orders.get(r["order_id"])
        cat = CATEGORY.get(dept.get(r["product_id"]))
        if o is not None and cat and catalog.get(cat):
            ids = catalog[cat]
            o["lines"][ids[int(r["product_id"]) % len(ids)]] += 1      # same instacart product -> same catalog product
    day = [(oid, o) for oid, o in orders.items() if o["lines"]]
    day.sort(key=lambda x: (x[1]["hour"], int(x[0])))
    return day


def place(api, key, email, name, lines):
    return http("POST", GATEWAY + "/v1/orders", {"customer": {"email": email, "full_name": name}, "lines": lines},
                {"Authorization": "Bearer " + api.token(), "Idempotency-Key": key})


def visit(session, lines, checkout):
    evs = [{"type": "page_view", "session_id": session, "page": "shop"}]
    for l in lines:
        evs += [{"type": "product_view", "session_id": session, "product_id": l["product_id"]},
                {"type": "add_to_cart", "session_id": session, "product_id": l["product_id"], "qty": l["qty"]}]
    if checkout:
        evs.append({"type": "checkout", "session_id": session})
    http("POST", GATEWAY + "/v1/events", {"events": evs[:50]})
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=4)
    ap.add_argument("--every", type=int, default=20)
    ap.add_argument("--dow", type=int, default=0)
    ap.add_argument("--spike", type=int, default=0)
    ap.add_argument("--abandon", type=int, default=4)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    api = Api()
    catalog = load_catalog(api)
    if not catalog:
        raise SystemExit("no real products in the catalog: run loaders/load_openfoodfacts.py first")
    day = build_day(a.dow, a.every, catalog)
    by_hour = Counter(o["hour"] for _, o in day)
    print("%d orders for day-of-week %d (1 in %d), categories: %s" % (len(day), a.dow, a.every, ", ".join(sorted(catalog))))
    print("orders per simulated hour:", " ".join("%02d:%d" % (h, by_hour[h]) for h in range(24)))
    if a.dry_run:
        return

    run = str(int(time.time()))
    start, total = time.time(), a.minutes * 60
    spike_at, spiked, results = len(day) // 2, False, Counter()
    for i, (oid, o) in enumerate(day):
        target = start + total * (o["hour"] + (i % 50) / 50.0) / 24          # spread the orders of one hour over its slot
        time.sleep(max(0, target - time.time()))
        lines = [{"product_id": pid, "qty": min(n, 3)} for pid, n in list(o["lines"].items())[:8]]
        status, body = place(api, "replay-%s-%s" % (run, oid), "client%s@instacart.test" % o["user"], "Client %s" % o["user"], lines)
        results[body.get("status") if status == 201 else "http_%s" % status] += 1
        visit("r%s-%s" % (run, oid), lines, status == 201)
        if a.abandon and i % a.abandon == 0:
            visit("a%s-%s" % (run, oid), lines[:3], False)
            results["abandoned_visit"] += 1
        if a.spike and not spiked and i >= spike_at:
            spiked = True
            print("  >>> spike: %d orders the payment service will refuse" % a.spike, flush=True)
            for k in range(a.spike):
                st, b = place(api, "spike-%s-%d" % (run, k), "spike%d@instacart.test" % k, "Spike %d" % k, [{"product_id": 1, "qty": 3}])
                results[b.get("status") if st == 201 else "http_%s" % st] += 1
                time.sleep(0.4)
        if (i + 1) % 50 == 0:
            print("  %4d/%d  %s" % (i + 1, len(day), dict(results)), flush=True)
    print("done in %.0fs: %s" % (time.time() - start, dict(results)))


if __name__ == "__main__":
    main()
