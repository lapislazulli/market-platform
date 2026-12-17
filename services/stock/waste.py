"""Anti-gaspillage rules — pure functions (no database, no network), unit-tested in tests/test_waste.py."""
from __future__ import annotations

import math
import os

HORIZON_DAYS = int(os.environ.get("WASTE_HORIZON_DAYS", "5"))
TRANSFER_MAX_KM = float(os.environ.get("WASTE_TRANSFER_MAX_KM", "50"))
TRANSFER_TARGET_MAX_STOCK = 2  # a store with <= 2 units is considered "out of this product"
# (days_left <= N, discount %) — checked in order, so the closest date gets the biggest discount
MARKDOWN_TIERS = ((1, 50), (3, 30), (5, 15))


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in km."""
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi, dlmb = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def surplus_units(available: int, sales_per_day: float, days_left: int) -> float:
    return available - sales_per_day * max(days_left, 0)


def markdown_percent(days_left: int) -> int | None:
    for limit, percent in MARKDOWN_TIERS:
        if days_left <= limit:
            return percent
    return None


def suggest_action(days_left: int, surplus: float, transfer_to: dict | None = None) -> dict | None:
    """`transfer_to` = nearest suitable store {"warehouse_id", "name", "distance_km"} or None."""
    if days_left < 0:
        return {"action": "expired"}
    if surplus <= 0 or days_left > HORIZON_DAYS:
        return None
    if days_left == 0:
        return {"action": "donate"}
    if days_left >= 2 and transfer_to is not None:
        return {"action": "transfer", "to_warehouse_id": transfer_to["warehouse_id"],
                "to_name": transfer_to["name"], "distance_km": round(transfer_to["distance_km"], 1)}
    percent = markdown_percent(days_left)
    return {"action": "markdown", "percent": percent} if percent else None


def nearest_transfer_target(lot: dict, stores: list[dict], available_by_store: dict[int, int]) -> dict | None:
    """Closest OTHER store (with coordinates) that has almost none of this product, within TRANSFER_MAX_KM."""
    if lot.get("lat") is None:
        return None
    best = None
    for s in stores:
        if s["id"] == lot["warehouse_id"] or s.get("lat") is None or s.get("kind") != "store":
            continue
        if available_by_store.get(s["id"], 0) > TRANSFER_TARGET_MAX_STOCK:
            continue
        d = haversine_km(lot["lat"], lot["lon"], s["lat"], s["lon"])
        if d <= TRANSFER_MAX_KM and (best is None or d < best["distance_km"]):
            best = {"warehouse_id": s["id"], "name": s["name"], "distance_km": d}
    return best
