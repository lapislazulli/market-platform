"""Stock service — schema PostgreSQL `inventory` (role inventory_svc)."""
from datetime import date
from typing import Literal

import psycopg
from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, Field

from common.app import create_app
from common.db import connect
from common.events import publish
from common.security import Claims, require_roles
from stock.waste import (HORIZON_DAYS, haversine_km, nearest_transfer_target, suggest_action, surplus_units)

ALERT_PCT = 90

app = create_app("stock", "Market — Stock API", "Lots, FEFO reservations, geolocation and anti-waste.")
app.state.checks["postgres"] = lambda: connect().close()

READ = ("admin", "analyst", "logistics", "catalog_manager", "service_account")
WRITE = ("admin", "logistics", "service_account")
INTERNAL = ("admin", "service_account")

STOCK_TOPIC = "stock.events"


def stock_event(conn, kind: str, product_id: int, warehouse_id: int, qty: int, **extra) -> dict:
    """Event for stock.events, with the site's fill level after the change (the lake and Spark compute fill rates from it)."""
    site = conn.execute("SELECT used, capacity FROM inventory.warehouses WHERE id = %s", (warehouse_id,)).fetchone()
    avail = conn.execute(f"SELECT COALESCE({AVAILABLE_SQL}, 0)::int AS n FROM inventory.stock_lots l WHERE l.product_id = %s",
                         (product_id,)).fetchone()   # sellable units of the product, every site (Spark: stock-out alert)
    return {"type": kind, "product_id": product_id, "warehouse_id": warehouse_id, "qty": qty,
            "warehouse_used": site["used"] if site else None, "warehouse_capacity": site["capacity"] if site else None,
            "product_available": avail["n"], **extra}


def send(events: list[dict]) -> None:
    """Called after the transaction committed: an event is only published for a change that really happened."""
    for e in events:
        publish(STOCK_TOPIC, e["warehouse_id"], e)


AVAILABLE_SQL = "sum(l.qty - l.reserved) FILTER (WHERE l.expires_on IS NULL OR l.expires_on >= current_date)"


# schemas
class MoveIn(BaseModel):
    product_id: int
    qty: int = Field(gt=0, le=1000)
    order_ref: str = Field(min_length=2, max_length=40)
    idempotency_key: str = Field(min_length=3, max_length=120)


class StockIn(BaseModel):
    product_id: int
    on_hand: int = Field(ge=0)
    warehouse_id: int | None = None


class StockUpdate(BaseModel):
    on_hand: int = Field(ge=0)


class WarehouseIn(BaseModel):
    name: str = Field(min_length=3, max_length=80)
    city: str = Field(min_length=2, max_length=80)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    capacity: int = Field(gt=0, le=1_000_000)
    kind: Literal["warehouse", "store"] = "store"


class LotIn(BaseModel):
    product_id: int
    warehouse_id: int
    qty: int = Field(gt=0, le=100_000)
    expires_on: date | None = None
    received_on: date | None = None


class LotAction(BaseModel):
    action: Literal["donate", "transfer"]
    qty: int = Field(gt=0)
    to_warehouse_id: int | None = None


# helpers
def _add_to_warehouse(conn, warehouse_id: int, delta: int) -> None:
    """Keeps warehouses.used in step with the lots. The CHECK (used <= capacity) turns an overflow into a 409."""
    try:
        conn.execute("UPDATE inventory.warehouses SET used = used + %s WHERE id = %s", (delta, warehouse_id))
    except psycopg.errors.CheckViolation:
        raise HTTPException(409, "Warehouse capacity exceeded")


def _stock_row(conn, product_id: int, lock: bool = False) -> dict:
    row = conn.execute("SELECT product_id, on_hand, reserved, warehouse_id FROM inventory.stock WHERE product_id = %s"
                       + (" FOR UPDATE" if lock else ""), (product_id,)).fetchone()
    if not row:
        raise HTTPException(404, "No stock line for this product")
    return row


# warehouses
@app.get("/v1/warehouses", tags=["warehouses"])
def warehouses(claims: Claims = Depends(require_roles("admin", "analyst", "logistics"))):
    with connect() as conn:
        rows = conn.execute("SELECT id, name, kind, city, lat, lon, capacity, used FROM inventory.warehouses "
                            "ORDER BY id").fetchall()
    return [{**r, "fill_pct": round(100 * r["used"] / r["capacity"], 1),
             "status": "saturation_proche" if 100 * r["used"] / r["capacity"] > ALERT_PCT else "normal"}
            for r in rows]


@app.post("/v1/warehouses", status_code=201, tags=["warehouses"])
def create_warehouse(body: WarehouseIn, claims: Claims = Depends(require_roles("admin", "logistics"))):
    with connect() as conn:
        try:
            row = conn.execute("INSERT INTO inventory.warehouses (name, kind, city, lat, lon, capacity) "
                               "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id, name, kind, city, lat, lon, capacity, used",
                               (body.name, body.kind, body.city, body.lat, body.lon, body.capacity)).fetchone()
        except psycopg.errors.UniqueViolation:
            raise HTTPException(409, "A site with this name already exists")
    return row


# inventory (aggregate per product)
@app.get("/v1/inventory", tags=["inventory"])
def list_inventory(claims: Claims = Depends(require_roles(*READ))):
    with connect() as conn:
        return conn.execute(
            f"SELECT s.product_id, s.on_hand, s.reserved, COALESCE({AVAILABLE_SQL}, 0)::int AS available, "
            "min(l.expires_on) FILTER (WHERE l.qty - l.reserved > 0 AND (l.expires_on IS NULL OR l.expires_on >= current_date)) "
            "AS next_expiry, w.name AS warehouse "
            "FROM inventory.stock s JOIN inventory.warehouses w ON w.id = s.warehouse_id "
            "LEFT JOIN inventory.stock_lots l ON l.product_id = s.product_id "
            "GROUP BY s.product_id, s.on_hand, s.reserved, w.name ORDER BY available, s.product_id").fetchall()


@app.get("/v1/inventory/at-risk", tags=["anti-waste"])
def at_risk(days: int = Query(HORIZON_DAYS, ge=0, le=30), product_id: int | None = Query(None), lat: float | None = Query(None, ge=-90, le=90),
            lon: float | None = Query(None, ge=-180, le=180), radius_km: float | None = Query(None, gt=0),
            limit: int = Query(100, ge=1, le=500),
            claims: Claims = Depends(require_roles(*READ))):
    """Lots expiring within `days` that we do NOT expect to sell in time, with a suggested action.
    Sales speed = units reserved in the last 14 days / 14 (per product, all sites)."""
    with connect() as conn:
        lots = conn.execute(
            "SELECT l.id AS lot_id, l.product_id, l.warehouse_id, w.name AS store, w.city, w.lat, w.lon, "
            "l.qty - l.reserved AS available, l.expires_on, (l.expires_on - current_date) AS days_left "
            "FROM inventory.stock_lots l JOIN inventory.warehouses w ON w.id = l.warehouse_id "
            "WHERE l.expires_on IS NOT NULL AND l.qty - l.reserved > 0 AND l.expires_on <= current_date + %s "
            "AND (%s::int IS NULL OR l.product_id = %s) "
            "ORDER BY l.expires_on, l.id", (days, product_id, product_id)).fetchall()
        speed = {r["product_id"]: float(r["per_day"]) for r in conn.execute(
            "SELECT product_id, sum(qty)::float / 14 AS per_day FROM inventory.stock_moves "
            "WHERE kind = 'reserve' AND created_at > now() - interval '14 days' GROUP BY product_id").fetchall()}
        stores = conn.execute("SELECT id, name, kind, lat, lon FROM inventory.warehouses").fetchall()
        avail = {}
        for r in conn.execute("SELECT product_id, warehouse_id, sum(qty - reserved)::int AS a FROM inventory.stock_lots "
                              "WHERE expires_on IS NULL OR expires_on >= current_date GROUP BY 1, 2").fetchall():
            avail.setdefault(r["product_id"], {})[r["warehouse_id"]] = r["a"]

    out = []
    for lot in lots:
        per_day = speed.get(lot["product_id"], 0.0)
        surplus = surplus_units(lot["available"], per_day, lot["days_left"])
        target = nearest_transfer_target(lot, stores, avail.get(lot["product_id"], {}))
        suggestion = suggest_action(lot["days_left"], surplus, target)
        if suggestion is None or suggestion["action"] == "expired":
            continue
        dist = None
        if lat is not None and lon is not None and lot["lat"] is not None:
            dist = round(haversine_km(lat, lon, lot["lat"], lot["lon"]), 1)
            if radius_km is not None and dist > radius_km:
                continue
        out.append({**lot, "sales_per_day": round(per_day, 2), "surplus": round(surplus, 1),
                    "distance_km": dist, "suggestion": suggestion})
    if lat is not None and lon is not None:
        out.sort(key=lambda x: (x["distance_km"] is None, x["distance_km"] or 0))
    return out[:limit]


@app.get("/v1/inventory/waste-summary", tags=["anti-waste"])
def waste_summary(days: int = Query(30, ge=1, le=365), claims: Claims = Depends(require_roles(*READ))):
    with connect() as conn:
        by_reason = conn.execute("SELECT reason, count(*)::int AS events, sum(qty)::int AS units FROM inventory.waste_events "
                                 "WHERE at > now() - make_interval(days => %s) GROUP BY reason ORDER BY reason", (days,)).fetchall()
        by_product = conn.execute("SELECT product_id, reason, sum(qty)::int AS units FROM inventory.waste_events "
                                  "WHERE at > now() - make_interval(days => %s) GROUP BY 1, 2 ORDER BY units DESC LIMIT 10",
                                  (days,)).fetchall()
    return {"days": days, "by_reason": by_reason, "top_products": by_product}


@app.get("/v1/inventory/lots", tags=["lots"])
def list_lots(product_id: int | None = None, limit: int = Query(100, ge=1, le=1000),
              claims: Claims = Depends(require_roles(*READ))):
    with connect() as conn:
        return conn.execute(
            "SELECT l.id, l.product_id, l.warehouse_id, w.name AS store, l.qty, l.reserved, l.received_on, l.expires_on, "
            "(l.expires_on - current_date) AS days_left FROM inventory.stock_lots l "
            "JOIN inventory.warehouses w ON w.id = l.warehouse_id WHERE (%s::int IS NULL OR l.product_id = %s) "
            "ORDER BY l.expires_on NULLS LAST, l.id LIMIT %s", (product_id, product_id, limit)).fetchall()


@app.post("/v1/inventory/lots", status_code=201, tags=["lots"])
def receive_lot(body: LotIn, claims: Claims = Depends(require_roles(*WRITE))):
    received = body.received_on or date.today()
    if body.expires_on is not None and body.expires_on < received:
        raise HTTPException(422, "expires_on must not be before received_on")
    with connect() as conn:
        _stock_row(conn, body.product_id, lock=True)
        if not conn.execute("SELECT 1 FROM inventory.warehouses WHERE id = %s", (body.warehouse_id,)).fetchone():
            raise HTTPException(404, "Unknown warehouse")
        _add_to_warehouse(conn, body.warehouse_id, body.qty)
        lot = conn.execute("INSERT INTO inventory.stock_lots (product_id, warehouse_id, qty, received_on, expires_on) "
                           "VALUES (%s, %s, %s, %s, %s) RETURNING id, product_id, warehouse_id, qty, received_on, expires_on",
                           (body.product_id, body.warehouse_id, body.qty, received, body.expires_on)).fetchone()
        conn.execute("UPDATE inventory.stock SET on_hand = on_hand + %s, updated_at = now() WHERE product_id = %s",
                     (body.qty, body.product_id))
        ev = [stock_event(conn, "lot_received", body.product_id, body.warehouse_id, body.qty, lot_id=lot["id"],
                          expires_on=lot["expires_on"])]
    send(ev)
    return lot


@app.post("/v1/inventory/lots/expire", tags=["anti-waste"])
def expire_lots(claims: Claims = Depends(require_roles(*WRITE))):
    """Writes off the unreserved units of every lot whose best-before date has passed (run once a day)."""
    written_off, ev = [], []
    with connect() as conn:
        for lot in conn.execute("SELECT id, product_id, warehouse_id, qty, reserved FROM inventory.stock_lots "
                                "WHERE expires_on < current_date AND qty > reserved ORDER BY id FOR UPDATE").fetchall():
            n = lot["qty"] - lot["reserved"]
            conn.execute("UPDATE inventory.stock_lots SET qty = qty - %s WHERE id = %s", (n, lot["id"]))
            conn.execute("UPDATE inventory.stock SET on_hand = on_hand - %s, updated_at = now() WHERE product_id = %s",
                         (n, lot["product_id"]))
            _add_to_warehouse(conn, lot["warehouse_id"], -n)
            conn.execute("INSERT INTO inventory.waste_events (product_id, warehouse_id, lot_id, qty, reason) "
                         "VALUES (%s, %s, %s, %s, 'expired')", (lot["product_id"], lot["warehouse_id"], lot["id"], n))
            written_off.append({"lot_id": lot["id"], "product_id": lot["product_id"], "units": n})
            ev.append(stock_event(conn, "lot_expired", lot["product_id"], lot["warehouse_id"], n, lot_id=lot["id"]))
    send(ev)
    return {"lots": len(written_off), "units": sum(w["units"] for w in written_off), "details": written_off[:50]}


@app.post("/v1/inventory/lots/{lot_id}/action", tags=["anti-waste"])
def lot_action(lot_id: int, body: LotAction, claims: Claims = Depends(require_roles("admin", "logistics", "service_account"))):
    """donate: give units away. transfer: move units to another site (keeps the best-before date)."""
    with connect() as conn:
        lot = conn.execute("SELECT id, product_id, warehouse_id, qty, reserved, received_on, expires_on "
                           "FROM inventory.stock_lots WHERE id = %s FOR UPDATE", (lot_id,)).fetchone()
        if not lot:
            raise HTTPException(404, "Lot not found")
        if body.qty > lot["qty"] - lot["reserved"]:
            raise HTTPException(409, f"Only {lot['qty'] - lot['reserved']} unreserved units in this lot")
        if lot["expires_on"] is not None and lot["expires_on"] < date.today():
            raise HTTPException(409, "Lot is expired: write it off (POST /v1/inventory/lots/expire)")
        conn.execute("UPDATE inventory.stock_lots SET qty = qty - %s WHERE id = %s", (body.qty, lot_id))
        _add_to_warehouse(conn, lot["warehouse_id"], -body.qty)
        if body.action == "donate":
            conn.execute("UPDATE inventory.stock SET on_hand = on_hand - %s, updated_at = now() WHERE product_id = %s",
                         (body.qty, lot["product_id"]))
            reason, target = "donated", None
        else:
            if body.to_warehouse_id is None or body.to_warehouse_id == lot["warehouse_id"]:
                raise HTTPException(422, "transfer needs a to_warehouse_id different from the lot's site")
            if not conn.execute("SELECT 1 FROM inventory.warehouses WHERE id = %s", (body.to_warehouse_id,)).fetchone():
                raise HTTPException(404, "Unknown destination site")
            _add_to_warehouse(conn, body.to_warehouse_id, body.qty)
            target = conn.execute("INSERT INTO inventory.stock_lots (product_id, warehouse_id, qty, received_on, expires_on) "
                                  "VALUES (%s, %s, %s, %s, %s) RETURNING id", (lot["product_id"], body.to_warehouse_id, body.qty,
                                                                              lot["received_on"], lot["expires_on"])).fetchone()["id"]
            reason = "transferred"
        conn.execute("INSERT INTO inventory.waste_events (product_id, warehouse_id, lot_id, qty, reason) "
                     "VALUES (%s, %s, %s, %s, %s)", (lot["product_id"], lot["warehouse_id"], lot_id, body.qty, reason))
        if body.action == "donate":
            ev = [stock_event(conn, "lot_donated", lot["product_id"], lot["warehouse_id"], body.qty, lot_id=lot_id)]
        else:
            ev = [stock_event(conn, "lot_transferred_out", lot["product_id"], lot["warehouse_id"], body.qty, lot_id=lot_id, to_warehouse_id=body.to_warehouse_id),
                  stock_event(conn, "lot_transferred_in", lot["product_id"], body.to_warehouse_id, body.qty, lot_id=target, from_warehouse_id=lot["warehouse_id"])]
    send(ev)
    return {"lot_id": lot_id, "action": body.action, "qty": body.qty, "new_lot_id": target}


# one product
@app.get("/v1/inventory/{product_id}", tags=["inventory"])
def get_inventory(product_id: int, claims: Claims = Depends(require_roles(*READ))):
    with connect() as conn:
        row = conn.execute(
            f"SELECT s.product_id, s.on_hand, s.reserved, COALESCE({AVAILABLE_SQL}, 0)::int AS available, "
            "min(l.expires_on) FILTER (WHERE l.qty - l.reserved > 0 AND (l.expires_on IS NULL OR l.expires_on >= current_date)) "
            "AS next_expiry, w.name AS warehouse "
            "FROM inventory.stock s JOIN inventory.warehouses w ON w.id = s.warehouse_id "
            "LEFT JOIN inventory.stock_lots l ON l.product_id = s.product_id WHERE s.product_id = %s "
            "GROUP BY s.product_id, s.on_hand, s.reserved, w.name", (product_id,)).fetchone()
    if not row:
        raise HTTPException(404, "No stock line for this product")
    return row


@app.get("/v1/inventory/{product_id}/locations", tags=["geolocation"])
def locations(product_id: int, lat: float | None = Query(None, ge=-90, le=90), lon: float | None = Query(None, ge=-180, le=180),
              limit: int = Query(20, ge=1, le=100), claims: Claims = Depends(require_roles(*READ))):
    """Which sites hold this product right now (unexpired, unreserved units). Nearest first when lat/lon are given."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT w.id AS warehouse_id, w.name, w.kind, w.city, w.lat, w.lon, sum(l.qty - l.reserved)::int AS available, "
            "min(l.expires_on) AS next_expiry FROM inventory.stock_lots l JOIN inventory.warehouses w ON w.id = l.warehouse_id "
            "WHERE l.product_id = %s AND l.qty - l.reserved > 0 AND (l.expires_on IS NULL OR l.expires_on >= current_date) "
            "GROUP BY w.id", (product_id,)).fetchall()
    for r in rows:
        r["distance_km"] = (round(haversine_km(lat, lon, r["lat"], r["lon"]), 1)
                            if lat is not None and lon is not None and r["lat"] is not None else None)
    rows.sort(key=lambda r: (r["distance_km"] is None, r["distance_km"] or 0, -r["available"]))
    return rows[:limit]


@app.post("/v1/inventory", status_code=201, tags=["inventory"])
def create_stock(body: StockIn, claims: Claims = Depends(require_roles(*INTERNAL))):
    with connect() as conn:
        wh = body.warehouse_id
        if wh is None:  # least-filled site
            wh = conn.execute("SELECT id FROM inventory.warehouses ORDER BY used::float / capacity LIMIT 1").fetchone()["id"]
        try:
            conn.execute("INSERT INTO inventory.stock (product_id, warehouse_id, on_hand) VALUES (%s, %s, %s)",
                         (body.product_id, wh, body.on_hand))
        except psycopg.errors.UniqueViolation:
            raise HTTPException(409, "Stock line already exists for this product")
        except psycopg.errors.ForeignKeyViolation:
            raise HTTPException(404, "Unknown warehouse")
        if body.on_hand > 0:
            _add_to_warehouse(conn, wh, body.on_hand)
            conn.execute("INSERT INTO inventory.stock_lots (product_id, warehouse_id, qty) VALUES (%s, %s, %s)",
                         (body.product_id, wh, body.on_hand))
        ev = [stock_event(conn, "stock_line_created", body.product_id, wh, body.on_hand)]
    send(ev)
    return {"product_id": body.product_id, "on_hand": body.on_hand, "warehouse_id": wh}


@app.put("/v1/inventory/{product_id}", tags=["inventory"])
def set_on_hand(product_id: int, body: StockUpdate, claims: Claims = Depends(require_roles(*WRITE))):
    """Sets the total. An increase becomes a new lot without best-before date at the product's home site;
    a decrease takes units from the lots that expire last (never reserved units)."""
    with connect() as conn:
        cur = _stock_row(conn, product_id, lock=True)
        delta = body.on_hand - cur["on_hand"]
        if delta > 0:
            _add_to_warehouse(conn, cur["warehouse_id"], delta)
            conn.execute("INSERT INTO inventory.stock_lots (product_id, warehouse_id, qty) VALUES (%s, %s, %s)",
                         (product_id, cur["warehouse_id"], delta))
        elif delta < 0:
            need = -delta
            for lot in conn.execute("SELECT id, warehouse_id, qty - reserved AS free FROM inventory.stock_lots "
                                    "WHERE product_id = %s AND qty > reserved ORDER BY expires_on DESC NULLS FIRST, id DESC "
                                    "FOR UPDATE", (product_id,)).fetchall():
                take = min(need, lot["free"])
                conn.execute("UPDATE inventory.stock_lots SET qty = qty - %s WHERE id = %s", (take, lot["id"]))
                _add_to_warehouse(conn, lot["warehouse_id"], -take)
                need -= take
                if need == 0:
                    break
            if need > 0:
                conn.rollback()
                raise HTTPException(409, "Refused: below the reserved quantity")
        conn.execute("UPDATE inventory.stock SET on_hand = %s, updated_at = now() WHERE product_id = %s",
                     (body.on_hand, product_id))
        ev = [stock_event(conn, "stock_adjusted", product_id, cur["warehouse_id"], abs(delta) or 0, delta=delta)] if delta else []
    send(ev)
    return {"product_id": product_id, "on_hand": body.on_hand}


@app.delete("/v1/inventory/{product_id}", tags=["inventory"])
def delete_stock(product_id: int, claims: Claims = Depends(require_roles(*INTERNAL))):
    with connect() as conn:
        cur = _stock_row(conn, product_id, lock=True)
        if cur["reserved"] > 0:
            raise HTTPException(409, "Stock is reserved by pending orders")
        ev = []
        for lot in conn.execute("SELECT warehouse_id, sum(qty)::int AS n FROM inventory.stock_lots WHERE product_id = %s "
                                "GROUP BY warehouse_id", (product_id,)).fetchall():
            _add_to_warehouse(conn, lot["warehouse_id"], -lot["n"])
            ev.append(stock_event(conn, "stock_line_deleted", product_id, lot["warehouse_id"], lot["n"]))
        conn.execute("DELETE FROM inventory.stock WHERE product_id = %s", (product_id,))  # lots cascade
    send(ev)
    return {"deleted": product_id}


# saga: FEFO reserve / release
@app.post("/v1/inventory/reserve", tags=["saga"])
def reserve(body: MoveIn, claims: Claims = Depends(require_roles(*INTERNAL))):
    """Atomic FEFO reservation: takes units from the lots that expire first (never from expired lots).
    Same idempotency_key twice => reserved once."""
    with connect() as conn:
        _stock_row(conn, body.product_id)
        move = conn.execute("INSERT INTO inventory.stock_moves (product_id, order_ref, kind, qty, idempotency_key) "
                            "VALUES (%s, %s, 'reserve', %s, %s) ON CONFLICT (idempotency_key) DO NOTHING RETURNING id",
                            (body.product_id, body.order_ref, body.qty, body.idempotency_key)).fetchone()
        if not move:
            return {"status": "already_applied", "product_id": body.product_id}
        need, taken = body.qty, []
        for lot in conn.execute("SELECT id, qty - reserved AS free FROM inventory.stock_lots "
                                "WHERE product_id = %s AND qty > reserved AND (expires_on IS NULL OR expires_on >= current_date) "
                                "ORDER BY expires_on NULLS LAST, id FOR UPDATE", (body.product_id,)).fetchall():
            n = min(need, lot["free"])
            taken.append((lot["id"], n))
            need -= n
            if need == 0:
                break
        if need > 0:
            conn.rollback()  # also removes the stock_moves row, so a retry is evaluated again
            raise HTTPException(409, "Insufficient stock")
        for lot_id, n in taken:
            conn.execute("UPDATE inventory.stock_lots SET reserved = reserved + %s WHERE id = %s", (n, lot_id))
            conn.execute("INSERT INTO inventory.stock_move_lots (move_id, lot_id, qty) VALUES (%s, %s, %s)",
                         (move["id"], lot_id, n))
        conn.execute("UPDATE inventory.stock SET reserved = reserved + %s, updated_at = now() WHERE product_id = %s",
                     (body.qty, body.product_id))
        wh = {r["id"]: r["warehouse_id"] for r in conn.execute("SELECT id, warehouse_id FROM inventory.stock_lots WHERE id = ANY(%s)",
                                                               ([i for i, _ in taken],)).fetchall()}
        ev = [stock_event(conn, "stock_reserved", body.product_id, wh[i], n, lot_id=i, order_ref=body.order_ref) for i, n in taken]
    send(ev)
    return {"status": "reserved", "product_id": body.product_id, "qty": body.qty,
            "lots": [{"lot_id": i, "qty": n} for i, n in taken]}


@app.post("/v1/inventory/release", tags=["saga"])
def release(body: MoveIn, claims: Claims = Depends(require_roles(*INTERNAL))):
    """Saga compensation: gives the units back to the SAME lots they were taken from. Idempotent."""
    with connect() as conn:
        if not conn.execute("SELECT 1 FROM inventory.stock_moves WHERE order_ref = %s AND product_id = %s AND kind = 'reserve'",
                            (body.order_ref, body.product_id)).fetchone():
            raise HTTPException(404, "No reservation to release for this order/product")
        move = conn.execute("INSERT INTO inventory.stock_moves (product_id, order_ref, kind, qty, idempotency_key) "
                            "VALUES (%s, %s, 'release', %s, %s) ON CONFLICT (idempotency_key) DO NOTHING RETURNING id",
                            (body.product_id, body.order_ref, body.qty, body.idempotency_key)).fetchone()
        if not move:
            return {"status": "already_applied", "product_id": body.product_id}
        need = body.qty
        for ml in conn.execute("SELECT ml.lot_id, ml.qty FROM inventory.stock_move_lots ml "
                               "JOIN inventory.stock_moves m ON m.id = ml.move_id "
                               "WHERE m.order_ref = %s AND m.product_id = %s AND m.kind = 'reserve' ORDER BY ml.lot_id",
                               (body.order_ref, body.product_id)).fetchall():
            n = min(need, ml["qty"])
            if n and conn.execute("UPDATE inventory.stock_lots SET reserved = reserved - %s WHERE id = %s AND reserved >= %s "
                                  "RETURNING id", (n, ml["lot_id"], n)).fetchone():
                need -= n
            if need == 0:
                break
        if need > 0:  # reservation made before lots existed: free whatever is still reserved for this product
            for lot in conn.execute("SELECT id, reserved FROM inventory.stock_lots WHERE product_id = %s AND reserved > 0 "
                                    "ORDER BY expires_on DESC NULLS FIRST, id FOR UPDATE", (body.product_id,)).fetchall():
                n = min(need, lot["reserved"])
                conn.execute("UPDATE inventory.stock_lots SET reserved = reserved - %s WHERE id = %s", (n, lot["id"]))
                need -= n
                if need == 0:
                    break
        row = conn.execute("UPDATE inventory.stock SET reserved = reserved - %s, updated_at = now() "
                           "WHERE product_id = %s AND reserved >= %s RETURNING reserved", (body.qty, body.product_id, body.qty)).fetchone()
        if need > 0 or not row:
            conn.rollback()
            raise HTTPException(409, "Nothing reserved to release")
        home = conn.execute("SELECT warehouse_id FROM inventory.stock WHERE product_id = %s", (body.product_id,)).fetchone()
        ev = [stock_event(conn, "stock_released", body.product_id, home["warehouse_id"], body.qty, order_ref=body.order_ref)]
    send(ev)
    return {"status": "released", "product_id": body.product_id, "qty": body.qty}
