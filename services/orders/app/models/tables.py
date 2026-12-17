"""Domain models: the rows of the `orders` schema (customers, orders, order_lines).
The DDL itself (tables, constraints, partitioning) lives in volet1-storage/postgres/init/."""
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class OrderLine:
    product_id: int          # link to the Catalog (MongoDB): no foreign key, verified by code
    qty: int
    unit_cents: int          # price in cents, read from the Catalog at order time


@dataclass
class Order:
    reference: str           # e.g. '#48291'
    status: str              # pending | paid | payment_failed | cancelled | ...
    total_cents: int
    created_at: datetime
    customer: str
    lines: list[OrderLine] = field(default_factory=list)


@dataclass
class OrderSummary:
    reference: str
    customer: str
    total_cents: int
    status: str
    created_at: datetime


@dataclass
class OrderKey:
    """Technical identity of a row of the partitioned table (id + created_at)."""
    id: int
    created_at: datetime
    reference: str
