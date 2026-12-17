"""End-to-end smoke test of the RUNNING platform, through the API gateway only (like a real client)."""
import os
import sys
import time
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "loaders"))
from common import GATEWAY, Api, http  # noqa: E402

results = []


def check(name, ok, detail=""):
    ok = bool(ok)
    results.append(ok)
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name, ("   -> " + str(detail)) if (detail and not ok) else ""))


def section(title):
    print("\n== " + title)


def gql(token, query, variables=None):
    headers = {"Authorization": "Bearer " + token} if token else {}
    return http("POST", GATEWAY + "/v1/graphql", {"query": query, "variables": variables or {}}, headers)


def main():
    admin, analyst = Api("admin@market.test"), Api("analyst@market.test")
    day = lambda n: (date.today() + timedelta(days=n)).isoformat()

    section("Public catalog (no login) and write protection")
    st, body = gql(None, "{ products(limit: 3) { productId name effectivePriceCents } }")
    check("visitor can read the catalog", st == 200 and body["data"]["products"], body)
    st, body = gql(None, 'mutation { archiveProduct(productId: 1) { productId } }')
    check("visitor cannot write (UNAUTHENTICATED)", body.get("errors") and body["errors"][0]["extensions"]["code"] == "UNAUTHENTICATED", body)
    st, _ = http("POST", GATEWAY + "/v1/graphql", {"query": "{ products { productId } }"}, {"Authorization": "Bearer not.a.token"})
    check("a bad token is still refused (401)", st == 401, st)
    st, _ = http("GET", GATEWAY + "/v1/orders")
    check("orders need a token (401)", st == 401, st)

    section("Customer role: sign-up, own orders only")
    email, other_email, pw = "cust%d@example.test" % int(time.time()), "other%d@example.test" % int(time.time()), "Sup3rSecret!"
    st, _ = http("POST", GATEWAY + "/v1/auth/register", {"email": email, "password": pw})
    check("customer can sign up (201)", st == 201, st)
    st, _ = http("POST", GATEWAY + "/v1/auth/register", {"email": email, "password": pw})
    check("same email twice is refused (409)", st == 409, st)
    st, body = http("POST", GATEWAY + "/v1/auth/login", {"email": email, "password": pw})
    check("customer logs in with role customer", st == 200 and body["roles"] == ["customer"], body)
    ctok = {"Authorization": "Bearer " + body["access_token"]}
    st, _ = http("POST", GATEWAY + "/v1/admin/users", {"email": "x@y.test", "password": "longenough1", "roles": ["admin"]}, ctok)
    check("customer cannot create staff accounts (403)", st == 403, st)
    st, _ = http("GET", GATEWAY + "/v1/inventory", None, ctok)
    check("customer cannot read stock levels (403)", st == 403, st)
    st, ro = http("POST", GATEWAY + "/v1/auth/login", {"email": other_email, "password": pw})
    check("unknown account cannot log in (401)", st == 401, st)

    section("Test product with lots in several stores (admin)")
    _, whs = admin.call("GET", "/v1/warehouses")
    paris = [w for w in whs if w["kind"] == "store" and w["city"] == "Paris"]
    lille = [w for w in whs if w["kind"] == "store" and w["city"] == "Lille"]
    check("stores with coordinates exist (3 in Paris, 2 in Lille)", len(paris) >= 3 and len(lille) >= 1, (len(paris), len(lille)))
    A, B, C = sorted(paris, key=lambda w: w["id"])[:3]
    st, res = admin.graphql('mutation { createProduct(input: {name: "TEST Yaourt anti-gaspi", category: "Produits laitiers", priceCents: 249, '
                            'attributes: {storage: "refrigere", source: "e2e-test"}, initialStock: 0}) { productId } }')
    pid = res["data"]["createProduct"]["productId"]
    lots = {}
    for key, wh, qty, exp in (("L1", A, 20, day(1)), ("L2", A, 10, day(4)), ("L3", lille[0], 30, day(10)), ("L4", C, 6, day(0))):
        st, lot = admin.call("POST", "/v1/inventory/lots", {"product_id": pid, "warehouse_id": wh["id"], "qty": qty, "expires_on": exp})
        lots[key] = lot["id"] if st == 201 else None
    check("4 lots received", all(lots.values()), lots)
    st, lot = admin.call("POST", "/v1/inventory/lots", {"product_id": pid, "warehouse_id": A["id"], "qty": 5,
                                                         "received_on": day(0), "expires_on": day(-3)})
    check("a lot expiring before reception is refused (422)", st == 422, st)

    section("FEFO reservation (customer orders 5 units)")
    order = {"customer": {"email": email, "full_name": "Lea Test"}, "lines": [{"product_id": pid, "qty": 5}]}
    st, o1 = http("POST", GATEWAY + "/v1/orders", order, {**ctok, "Idempotency-Key": "e2e-%d-1" % int(time.time())})
    check("customer places an order (201, paid)", st == 201 and o1.get("status") == "paid", o1)
    _, lot_rows = admin.call("GET", "/v1/inventory/lots?product_id=%d" % pid)
    res_by = {l["id"]: l["reserved"] for l in lot_rows}
    check("units came from the lot that expires FIRST (L4, today)", res_by.get(lots["L4"]) == 5 and res_by.get(lots["L1"]) == 0, res_by)
    st, mine = http("GET", GATEWAY + "/v1/orders", None, ctok)
    check("customer sees only their own orders", st == 200 and mine and all(o["customer"] == "Lea Test" for o in mine), mine)
    st, _ = http("GET", GATEWAY + "/v1/orders/" + o1["reference"].lstrip("#"), None, ctok)
    check("customer can open their own order", st == 200, st)
    st, bad = http("POST", GATEWAY + "/v1/orders", {**order, "customer": {"email": other_email, "full_name": "Mallory"}},
                   {**ctok, "Idempotency-Key": "e2e-%d-2" % int(time.time())})
    check("customer cannot order for someone else (403)", st == 403, bad)
    _, staff_orders = analyst.call("GET", "/v1/orders?limit=200")
    check("staff (analyst) see all orders, including the customer's", any(o["reference"] == o1["reference"] for o in staff_orders))
    _, ex = analyst.call("GET", "/v1/orders/" + o1["reference"].lstrip("#"))
    check("staff can open any order", ex.get("reference") == o1["reference"])
    st, rtok = http("POST", GATEWAY + "/v1/auth/register", {"email": other_email, "password": pw})
    st, lg = http("POST", GATEWAY + "/v1/auth/login", {"email": other_email, "password": pw})
    st, _ = http("GET", GATEWAY + "/v1/orders/" + o1["reference"].lstrip("#"), None, {"Authorization": "Bearer " + lg["access_token"]})
    check("another customer cannot open that order (403)", st == 403, st)

    section("At-risk detection and suggested actions")
    _, risk = admin.call("GET", "/v1/inventory/at-risk?days=5&product_id=%d" % pid)
    mine_r = {r["lot_id"]: r["suggestion"] for r in risk if r["product_id"] == pid}
    check("L4 (last day) -> donate", mine_r.get(lots["L4"], {}).get("action") == "donate", mine_r)
    check("L1 (1 day left) -> markdown 50%", mine_r.get(lots["L1"]) == {"action": "markdown", "percent": 50}, mine_r)
    check("L2 (4 days, empty store nearby) -> transfer", mine_r.get(lots["L2"], {}).get("action") == "transfer", mine_r)
    check("L3 (10 days) is not at risk", lots["L3"] not in mine_r, mine_r)

    section("Triggering the markdown, and the customer pays the markdown price")
    st, res = admin.graphql("mutation($ids: [Int!]) { applySuggestedMarkdowns(productIds: $ids) { productId percent until } }", {"ids": [pid]})
    applied = {a["productId"]: a for a in res["data"]["applySuggestedMarkdowns"]}
    check("suggested markdown applied to the product (50%)", applied.get(pid, {}).get("percent") == 50, applied.get(pid))
    st, p = gql(None, "query($i: Int!) { product(productId: $i) { priceCents effectivePriceCents discountPercent } }", {"i": pid})
    check("visitor sees price 249 -> 125 (half-up rounding)", p["data"]["product"]["effectivePriceCents"] == 125 and p["data"]["product"]["priceCents"] == 249, p)
    st, o2 = http("POST", GATEWAY + "/v1/orders", {**order, "lines": [{"product_id": pid, "qty": 2}]}, {**ctok, "Idempotency-Key": "e2e-%d-3" % int(time.time())})
    check("order charged at the markdown price (2 x 125)", st == 201 and o2.get("total_cents") == 250, o2.get("total_cents"))

    section("Actions: transfer, donate, write off expired")
    st, tr = admin.call("POST", "/v1/inventory/lots/%d/action" % lots["L2"], {"action": "transfer", "qty": 10, "to_warehouse_id": B["id"]})
    check("transfer 10 units Paris-Martyrs -> Paris-Barbes", st == 200 and tr.get("new_lot_id"), tr)
    _, lot_rows = admin.call("GET", "/v1/inventory/lots?product_id=%d" % pid)
    moved = [l for l in lot_rows if l["warehouse_id"] == B["id"]]
    check("new lot at destination keeps the best-before date", moved and moved[0]["expires_on"] == day(4), moved)
    l4 = next(l for l in lot_rows if l["id"] == lots["L4"])
    check("FEFO drained the expiring lot first (L4 fully reserved)", l4["qty"] == l4["reserved"], l4)
    st, dn = admin.call("POST", "/v1/inventory/lots/%d/action" % lots["L1"], {"action": "donate", "qty": 3})
    check("donate 3 units of a lot", st == 200 and dn["action"] == "donate", dn)
    st, over = admin.call("POST", "/v1/inventory/lots/%d/action" % lots["L1"], {"action": "donate", "qty": 999})
    check("cannot donate more than is unreserved (409)", st == 409, over)
    st, old = admin.call("POST", "/v1/inventory/lots", {"product_id": pid, "warehouse_id": lille[0]["id"], "qty": 4,
                                                         "received_on": day(-6), "expires_on": day(-1)})
    st, ex = admin.call("POST", "/v1/inventory/lots/expire")
    check("expired lot written off (4 units)", st == 200 and ex["units"] >= 4, ex)
    _, ws = admin.call("GET", "/v1/inventory/waste-summary?days=1")
    reasons = {r["reason"]: r["units"] for r in ws["by_reason"]}
    check("waste summary counts expired / donated / transferred", {"expired", "donated", "transferred"} <= set(reasons), reasons)

    section("Geolocation and public offers")
    st, res = gql(None, "query($i: Int!, $la: Float, $lo: Float) { availability(productId: $i, lat: $la, lon: $lo) { name city distanceKm available } }",
                  {"i": pid, "la": 48.8566, "lo": 2.3522})
    av = res["data"]["availability"]
    check("availability lists sites, nearest first", len(av) >= 2 and av[0]["distanceKm"] <= av[-1]["distanceKm"], av)
    check("a Paris store is nearer than the Lille store", av[0]["city"] == "Paris" and av[-1]["city"] == "Lille", [(a["city"], a["distanceKm"]) for a in av])
    st, res = gql(None, "query($la: Float, $lo: Float) { antiWasteOffers(lat: $la, lon: $lo, radiusKm: 30) { productId store distanceKm daysLeft priceCents offerPriceCents discountPercent } }",
                  {"la": 48.8566, "lo": 2.3522})
    offers = [o for o in res["data"]["antiWasteOffers"] if o["productId"] == pid]
    check("public anti-waste offers include our test product, cheaper than list price", offers and all(o["offerPriceCents"] < o["priceCents"] for o in offers), res)

    section("Invariants")
    admin.graphql("mutation($i: Int!) { archiveProduct(productId: $i) { productId } }", {"i": pid})
    st, res = gql(None, "query($i: Int!) { product(productId: $i) { productId } }", {"i": pid})
    check("archived product disappears from the public catalog", res["data"]["product"] is None, res)

    ok, total = sum(results), len(results)
    print("\n%d/%d checks passed" % (ok, total))
    sys.exit(0 if ok == total else 1)


if __name__ == "__main__":
    main()
