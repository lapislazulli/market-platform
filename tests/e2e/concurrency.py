"""80 customers race for 30 units. Exactly 30 orders must win and the stock must never go negative or inconsistent.
    python3 tests/e2e/concurrency.py        (uses the dev port of the orders service: no gateway rate limit)"""
import os
import sys
import threading
import time
from collections import Counter
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "loaders"))
from common import Api, http  # noqa: E402

ORDERS = "http://localhost:8102"
UNITS, BUYERS, THREADS = 30, 80, 16


def main():
    admin = Api()
    _, whs = admin.call("GET", "/v1/warehouses")
    store = next(w for w in whs if w["kind"] == "store")
    _, res = admin.graphql('mutation { createProduct(input: {name: "TEST concurrency", category: "Boissons", priceCents: 199, initialStock: 0}) { productId } }')
    pid = res["data"]["createProduct"]["productId"]
    admin.call("POST", "/v1/inventory/lots", {"product_id": pid, "warehouse_id": store["id"], "qty": UNITS, "expires_on": (date.today() + timedelta(days=20)).isoformat()})

    token, run, results, lock = admin.token(), str(int(time.time())), Counter(), threading.Lock()
    todo = list(range(BUYERS))

    def buyer():
        while True:
            with lock:
                if not todo:
                    return
                i = todo.pop()
            st, body = http("POST", ORDERS + "/v1/orders", {"customer": {"email": "race%d@example.test" % i, "full_name": "Race %d" % i},
                                                           "lines": [{"product_id": pid, "qty": 1}]},
                            {"Authorization": "Bearer " + token, "Idempotency-Key": "race-%s-%d" % (run, i)})
            with lock:
                results[body.get("status") if st == 201 else "refused_%s" % st] += 1

    t0 = time.time()
    ts = [threading.Thread(target=buyer) for _ in range(THREADS)]
    [t.start() for t in ts]; [t.join() for t in ts]
    _, inv = admin.call("GET", "/v1/inventory/%d" % pid)
    _, lots = admin.call("GET", "/v1/inventory/lots?product_id=%d" % pid)
    print("%d buyers, %d units, %d threads, %.1fs -> %s" % (BUYERS, UNITS, THREADS, time.time() - t0, dict(results)))
    print("stock: on_hand=%d reserved=%d available=%d | lots: %s" % (inv["on_hand"], inv["reserved"], inv["available"], [(l["qty"], l["reserved"]) for l in lots]))
    ok = (results["paid"] == UNITS and inv["reserved"] == UNITS and inv["available"] == 0 and sum(l["reserved"] for l in lots) == inv["reserved"]
          and results["refused_409"] == BUYERS - UNITS and not any(k.startswith("refused_5") for k in results))
    admin.graphql("mutation($i: Int!) { archiveProduct(productId: $i) { productId } }", {"i": pid})
    print("RESULT:", "PASS, no overselling" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
