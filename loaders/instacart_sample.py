"""Extracts a laptop-sized SAMPLE of the real Instacart dataset, keeping each sampled user's COMPLETE order history"""
import csv
import os
import sys
import time

SRC = os.environ.get("INSTACART_DIR", os.path.expanduser("~/Downloads/archive-2"))
OUT = os.path.join(os.path.dirname(__file__), "..", "data", "instacart_sample")

# Instacart department -> our catalog category. Departments we do not sell are dropped from the replay.
DEPARTMENT_TO_CATEGORY = {
    "dairy eggs": "Produits laitiers", "bakery": "Boulangerie", "meat seafood": "Charcuterie", "deli": "Plats préparés",
    "frozen": "Surgelés", "beverages": "Boissons", "produce": "Fruits et légumes",
}


def main():
    step = int(sys.argv[1]) if len(sys.argv) > 1 else 69
    t0 = time.time()
    if not os.path.exists(os.path.join(SRC, "orders.csv")):
        raise SystemExit("Instacart CSVs not found in %s (set INSTACART_DIR)" % SRC)
    os.makedirs(OUT, exist_ok=True)

    with open(os.path.join(SRC, "departments.csv")) as f:
        dept = {r["department_id"]: r["department"] for r in csv.DictReader(f)}
    with open(os.path.join(SRC, "aisles.csv")) as f:
        aisle = {r["aisle_id"]: r["aisle"] for r in csv.DictReader(f)}

    kept_orders = {}
    with open(os.path.join(SRC, "orders.csv")) as f, open(os.path.join(OUT, "orders.csv"), "w", newline="") as out:
        w = csv.writer(out); w.writerow(["order_id", "user_id", "eval_set", "order_number", "order_dow", "order_hour_of_day", "days_since_prior_order"])
        for r in csv.DictReader(f):
            if int(r["user_id"]) % step == 0:
                kept_orders[r["order_id"]] = r["user_id"]
                w.writerow([r["order_id"], r["user_id"], r["eval_set"], r["order_number"], r["order_dow"],
                            r["order_hour_of_day"], r["days_since_prior_order"]])
    print("orders: %d for %d users  (%.0fs)" % (len(kept_orders), len(set(kept_orders.values())), time.time() - t0))

    used_products, lines, mapped = set(), 0, 0
    with open(os.path.join(SRC, "products.csv")) as f:
        products = {r["product_id"]: r for r in csv.DictReader(f)}
    with open(os.path.join(OUT, "order_lines.csv"), "w", newline="") as out:
        w = csv.writer(out); w.writerow(["order_id", "product_id", "add_to_cart_order", "reordered"])
        for name in ("order_products__prior.csv", "order_products__train.csv"):
            with open(os.path.join(SRC, name)) as f:
                rd = csv.reader(f); next(rd)
                for row in rd:
                    if row[0] in kept_orders:
                        w.writerow(row); lines += 1; used_products.add(row[1])
                        mapped += dept[products[row[1]]["department_id"]] in DEPARTMENT_TO_CATEGORY
    print("order lines: %d (%.0f%% are in departments we sell)  (%.0fs)" % (lines, 100 * mapped / max(lines, 1), time.time() - t0))

    with open(os.path.join(OUT, "products.csv"), "w", newline="") as out:
        w = csv.writer(out); w.writerow(["product_id", "product_name", "aisle", "department"])
        for pid in sorted(used_products, key=int):
            p = products[pid]
            w.writerow([pid, p["product_name"], aisle[p["aisle_id"]], dept[p["department_id"]]])
    print("products used: %d  -> %s" % (len(used_products), os.path.abspath(OUT)))


if __name__ == "__main__":
    main()
