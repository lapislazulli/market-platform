"""End-to-end test of the event paths, on the RUNNING platform (make streaming first):
  site events  -> clicks.events  -> spark -> analytics.clicks_minute / cart_sessions -> dashboard traffic + abandoned_carts alert
  lot received -> stock.events   -> spark -> analytics.warehouse_fill_live           -> dashboard warehouses_live
  delivery     -> deliveries.events (read back from kafka)
A visit is only closed once spark's watermark passes its end (gap 2 min + lateness 2 min), so this test takes about 5 minutes."""
import json
import os
import subprocess
import sys
import time
import urllib.parse
import uuid
from datetime import date, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "loaders"))
from common import GATEWAY, Api, http  # noqa: E402
results = []
def check(name, ok, detail=""):
    results.append(bool(ok))
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name, ("   -> " + str(detail)) if (detail and not ok) else ""), flush=True)
def events(evs):
    return http("POST", GATEWAY + "/v1/events", {"events": evs})
def wait(what, fn, timeout, every=5, beat=None):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        if beat:
            beat()
        time.sleep(every)
    print("  ... gave up waiting for", what)
    return None
def kafka_has(topic, needle):
    out = subprocess.run(["docker", "exec", "market-kafka", "/opt/kafka/bin/kafka-console-consumer.sh", "--bootstrap-server",
                          "localhost:9092", "--topic", topic, "--from-beginning", "--timeout-ms", "6000"],
                         capture_output=True, text=True).stdout
    return any(needle in line for line in out.splitlines())
def main():
    analyst, admin, logistics = Api("analyst@market.test"), Api("admin@market.test"), Api("logistics@market.test")
    summary = lambda: analyst.call("GET", "/v1/dashboard/summary")[1]
    run = uuid.uuid4().hex[:10]
    print("\n== Site events (public, validated)")
    st, body = events([{"type": "page_view", "session_id": "v" + run, "page": "shop"}])
    check("a visitor can send events without logging in (202)", st == 202 and body == {"accepted": 1}, (st, body))
    st, _ = events([{"type": "buy_everything", "session_id": "v" + run}])
    check("an unknown event type is refused (422)", st == 422, st)
    st, _ = events([{"type": "page_view", "session_id": "v" + run}] * 51)
    check("more than 50 events in one call is refused (422)", st == 422, st)
    st, _ = http("POST", GATEWAY + "/v1/events", {"events": [{"type": "page_view", "session_id": "v" + run}]},
                 {"Authorization": "Bearer not.a.token"})
    check("a bad token is refused (401)", st == 401, st)
    print("\n== Clicks -> Spark -> dashboard traffic")
    before = summary()["traffic"]
    events([{"type": "page_view", "session_id": "v" + run, "page": "shop"} for _ in range(10)])
    after = wait("traffic", lambda: (lambda t: t if t["page_views"] >= before["page_views"] + 10 else None)(summary()["traffic"]), 60)
    check("10 page views show up in traffic.page_views", after, before)
    print("\n== Abandoned carts (session window) -> alert")
    abandoned_before = summary()["traffic"]["abandoned_carts"]
    for k in range(6):
        events([{"type": "page_view", "session_id": "a%s%d" % (run, k), "page": "shop"},
                {"type": "add_to_cart", "session_id": "a%s%d" % (run, k), "product_id": 1, "qty": 2}])
    events([{"type": "add_to_cart", "session_id": "c" + run, "product_id": 1, "qty": 1}, {"type": "checkout", "session_id": "c" + run}])
    print("  6 carts left, 1 checked out; waiting for spark to close the visits (about 5 min)...", flush=True)
    beat = lambda: events([{"type": "page_view", "session_id": "h" + run, "page": "shop"}])   # moves the watermark forward
    t = wait("abandoned carts", lambda: (lambda t: t if t["abandoned_carts"] >= abandoned_before + 6 else None)(summary()["traffic"]),
             480, every=15, beat=beat)
    check("the 6 abandoned visits are counted", t, abandoned_before)
    check("conversion rate is computed", t and t["conversion_pct"] is not None, t)
    al = [a for a in summary()["alerts"] if a["kind"] == "abandoned_carts"]
    check("an abandoned_carts alert is raised", al, summary()["alerts"][:3])
    print("\n== Stock events -> live fill rate")
    _, whs = admin.call("GET", "/v1/warehouses")
    wh = sorted(whs, key=lambda w: w["id"])[0]
    old = {w["warehouse_id"]: w["updated_at"] for w in summary()["warehouses_live"]}.get(wh["id"])
    st, lot = admin.call("POST", "/v1/inventory/lots", {"product_id": 1, "warehouse_id": wh["id"], "qty": 3,
                                                         "expires_on": (date.today() + timedelta(days=20)).isoformat()})
    check("lot received (201)", st == 201, (st, lot))
    live = wait("fill rate", lambda: next((w for w in summary()["warehouses_live"] if w["warehouse_id"] == wh["id"]
                                           and w["updated_at"] != old), None), 60)
    check("the site's fill rate is refreshed from stock.events", live, old)
    check("stock.events carries the lot", kafka_has("stock.events", '"lot_id": %d' % lot["id"]) if st == 201 else False)
    print("\n== Stock-out coming -> low_stock alert")
    _, res = admin.graphql('mutation { createProduct(input: {name: "TEST stock-out", category: "Boissons", priceCents: 150, initialStock: 0}) { productId } }')
    pid = res["data"]["createProduct"]["productId"]
    st, _ = admin.call("POST", "/v1/inventory/lots", {"product_id": pid, "warehouse_id": wh["id"], "qty": 4,
                                                       "expires_on": (date.today() + timedelta(days=20)).isoformat()})
    check("a lot of only 4 units is received (201)", st == 201, st)
    al = wait("low stock alert", lambda: [a for a in summary()["alerts"] if a["kind"] == "low_stock_%d" % pid], 60)
    check("a low_stock alert appears in the dashboard (4 units left, threshold 15)", al)
    admin.graphql("mutation($i: Int!) { archiveProduct(productId: $i) { productId } }", {"i": pid})
    print("\n== Delivery status -> deliveries.events")
    _, recent = logistics.call("GET", "/v1/orders?limit=100")
    paid = [o for o in recent if o["status"] == "paid"][:1]   # the list has no status filter: pick a paid order here
    if not paid:
        check("a paid order to deliver exists", False, "no paid order")
    else:
        ref = paid[0]["reference"]
        path = "/v1/orders/%s/status" % urllib.parse.quote(ref, safe="")
        st, _ = logistics.call("POST", path, {"status": "delivered"})
        check("a step cannot be skipped (409)", st == 409, st)
        steps = [logistics.call("POST", path, {"status": s})[0] for s in ("preparing", "shipped", "delivered")]
        check("paid -> preparing -> shipped -> delivered (200 each)", steps == [200, 200, 200], steps)
        st, _ = Api("customer@market.test").call("POST", path, {"status": "preparing"})
        check("a customer cannot move a delivery (403)", st == 403, st)
        check("deliveries.events has the delivered event", kafka_has("deliveries.events", json.dumps("%s:delivered" % ref)))
    print("\n%d/%d checks passed" % (sum(results), len(results)))
    sys.exit(0 if all(results) else 1)
if __name__ == "__main__":
    main()
