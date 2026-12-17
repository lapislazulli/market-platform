"""Markdown (discount) pricing — pure functions, unit-tested in tests/test_pricing.py.
A product carries `discount_percent` and an optional `discount_until` (ISO date, inclusive)."""
from __future__ import annotations

from datetime import date

MIN_PERCENT, MAX_PERCENT = 5, 70


def active_discount(doc: dict, today: date | None = None) -> int:
    """Discount in % currently applying to this product document (0 if none or expired)."""
    pct = doc.get("discount_percent") or 0
    until = doc.get("discount_until")
    if pct and (not until or until >= (today or date.today()).isoformat()):
        return int(pct)
    return 0


def price_after(price_cents: int, percent: int) -> int:
    """Exact integer arithmetic, rounded HALF UP (Python's round() is banker's rounding: 124.5 -> 124)."""
    return (price_cents * (100 - percent) + 50) // 100


def effective_price_cents(doc: dict, today: date | None = None) -> int:
    return price_after(doc["price_cents"], active_discount(doc, today))


def valid_percent(percent: int) -> bool:
    return MIN_PERCENT <= percent <= MAX_PERCENT
