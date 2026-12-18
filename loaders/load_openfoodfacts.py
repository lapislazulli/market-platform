"""Loads REAL French food products from Open Food Facts into the catalog (MongoDB, via GraphQL), then receives stock"""
import re
import hashlib
import random
import sys
import time
import urllib.parse
from datetime import date, timedelta

from common import Api, http

OFF = "https://world.openfoodfacts.org/api/v2/search"
FIELDS = ("code,product_name,brands,quantity,nutriscore_grade,ecoscore_grade,labels_tags,allergens_tags,"
          "nutriments,image_front_small_url,origins,categories_tags")

# our category -> (Open Food Facts category tags, shelf life in days, storage, price range in cents)
CATEGORIES = {
    "Produits laitiers": (["yogurts", "cheeses", "milks"], 21, "refrigere", (89, 650)),
    "Boulangerie": (["breads", "pastries"], 6, "ambiant", (79, 420)),
    "Charcuterie": (["hams", "sausages"], 18, "refrigere", (199, 890)),
    "Plats préparés": (["prepared-meals"], 8, "refrigere", (299, 990)),
    "Surgelés": (["frozen-foods"], 180, "surgele", (199, 1290)),
    "Boissons": (["fruit-juices", "sodas"], 120, "ambiant", (79, 450)),
    "Fruits et légumes": (["fresh-vegetables", "salads", "fresh-fruits"], 7, "refrigere", (99, 590)),
}


def clean(v):
    return None if v in (None, "", []) else v


def off_products(tag, n):
    qs = urllib.parse.urlencode({"categories_tags_en": tag, "countries_tags_en": "france", "page_size": 100,
                                 "sort_by": "unique_scans_n", "fields": FIELDS})
    for attempt in range(5):                                  # the public API is sometimes overloaded (503): wait and retry
        status, body = http("GET", OFF + "?" + qs)
        if status == 200 and body:
            break
        print("  ... Open Food Facts %s -> %s, retry %d/4 in 20s" % (tag, status, attempt + 1))
        time.sleep(20)
    else:
        print("  ! Open Food Facts %s: giving up (re-run the loader later, it only tops up what is missing)" % tag)
        return []
    out = []
    for p in body.get("products", []):
        name = (p.get("product_name") or "").strip()
        if p.get("code") and 3 <= len(name) <= 80 and not re.search(r"[\u0600-\u06FF\u0750-\u077F]", name):   # French shop: no Arabic-script names
            out.append(p)
    return out[:n]


def attributes(p, storage, shelf):
    nut = p.get("nutriments") or {}
    attrs = {
        "barcode": p["code"], "brand": clean((p.get("brands") or "").split(",")[0].strip()), "quantity": clean(p.get("quantity")),
        "nutriscore": clean((p.get("nutriscore_grade") or "").upper() if p.get("nutriscore_grade") in list("abcde") else None),
        "ecoscore": clean((p.get("ecoscore_grade") or "").upper() if p.get("ecoscore_grade") in list("abcde") else None),
        "labels": [l.split(":")[-1] for l in (p.get("labels_tags") or [])][:6] or None,
        "allergens": [a.split(":")[-1] for a in (p.get("allergens_tags") or [])] or None,
        "origin": clean(p.get("origins")),
        "kcal_100g": nut.get("energy-kcal_100g"), "fat_100g": nut.get("fat_100g"), "sugars_100g": nut.get("sugars_100g"),
        "proteins_100g": nut.get("proteins_100g"), "salt_100g": nut.get("salt_100g"),
        "image_url": clean(p.get("image_front_small_url")),
        "storage": storage, "shelf_life_days": shelf, "source": "openfoodfacts",
    }
    return {k: v for k, v in attrs.items() if v is not None}


def price_cents(code, lo, hi):
    h = int(hashlib.sha256(code.encode()).hexdigest(), 16)
    cents = lo + (h % 1000) / 1000.0 * (hi - lo)
    return int(cents // 10) * 10 + 9                         # shop-style price: 1.49, 2.99 ...


def lots_for(code, stores, shelf, today):
    """2-4 lots in different stores. About 1 in 5 is close to its date, so the anti-waste logic has real work to do."""
    rng = random.Random(code)
    lots = []
    for store in rng.sample(stores, k=min(len(stores), rng.randint(2, 4))):
        roll = rng.random()
        days = rng.randint(0, 2) if roll < 0.20 else int(shelf * rng.uniform(0.2, 0.5)) if roll < 0.45 else int(shelf * rng.uniform(0.5, 1.0))
        lots.append({"warehouse_id": store["id"], "qty": rng.randint(4, 48),
                     "expires_on": (today + timedelta(days=days)).isoformat(),
                     "received_on": (today - timedelta(days=rng.randint(0, 3))).isoformat()})
    return lots


def main():
    per_category = int(sys.argv[1]) if len(sys.argv) > 1 else 35
    api, today = Api(), date.today()
    _, whs = api.call("GET", "/v1/warehouses")
    stores = [w for w in whs if w["kind"] == "store"]
    if len(stores) < 3:
        raise SystemExit("Create the stores first:  python3 loaders/load_stores.py")
    _, body = api.graphql("{ products(includeArchived: true, limit: 500) { category attributes } }")
    existing = body["data"]["products"]
    known = {(p["attributes"] or {}).get("barcode") for p in existing}
    have = {}                                                  # products already loaded from Open Food Facts, per category
    for p in existing:
        if (p["attributes"] or {}).get("source") == "openfoodfacts":
            have[p["category"]] = have.get(p["category"], 0) + 1
    print("%d stores, %d products already in the catalog" % (len(stores), len(known)))
    only = set(sys.argv[2].split(",")) if len(sys.argv) > 2 else None

    created = lots_n = 0
    for category, (tags, shelf, storage, (lo, hi)) in CATEGORIES.items():
        missing = per_category - have.get(category, 0)          # top up only what is missing: re-running never duplicates
        if missing <= 0 or (only and category not in only):
            print("  %-18s already has %d products, skipped" % (category, have.get(category, 0)))
            continue
        seen, picked = set(), []
        for tag in tags:
            for p in off_products(tag, per_category):
                if p["code"] not in seen and p["code"] not in known:
                    seen.add(p["code"]); picked.append(p)
            time.sleep(7)                                     # Open Food Facts allows ~10 searches per minute
        picked = picked[:missing]
        done = 0
        for p in picked:
            brand = (p.get("brands") or "").split(",")[0].strip()
            status, res = api.graphql(
                "mutation($i: ProductInput!) { createProduct(input: $i) { productId } }",
                {"i": {"name": p["product_name"].strip(), "category": category, "priceCents": price_cents(p["code"], lo, hi),
                       "description": (brand + " - " + (p.get("quantity") or "")).strip(" -") or None,
                       "attributes": attributes(p, storage, shelf), "initialStock": 0}})
            if status != 200 or res.get("errors"):
                print("  ! %s: %s" % (p["product_name"][:40], (res.get("errors") or [res])[0]))
                continue
            pid = res["data"]["createProduct"]["productId"]
            for lot in lots_for(p["code"], stores, shelf, today):
                st, lres = api.call("POST", "/v1/inventory/lots", {"product_id": pid, **lot})
                if st == 201:
                    lots_n += 1
                else:
                    print("  ! lot for product %s -> %s %s" % (pid, st, lres))
            created += 1; done += 1
            time.sleep(0.05)
        print("  %-18s %3d products loaded" % (category, done))
    print("DONE: %d products, %d lots received" % (created, lots_n))


if __name__ == "__main__":
    main()
