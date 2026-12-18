"""API inputs and outputs (Pydantic). They define the REST contract of /v1/orders."""
from datetime import datetime

from typing import Literal

from pydantic import BaseModel, Field

from app.models.tables import Order


class LineIn(BaseModel):
    product_id: int
    qty: int = Field(gt=0, le=100)


class CustomerIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+$", max_length=120)
    full_name: str = Field(min_length=2, max_length=120)


class OrderIn(BaseModel):
    customer: CustomerIn
    lines: list[LineIn] = Field(min_length=1, max_length=50)


class StatusIn(BaseModel):
    status: Literal["preparing", "shipped", "delivered"]


class StatusOut(BaseModel):
    reference: str
    previous_status: str
    status: str


class LineOut(BaseModel):
    product_id: int
    qty: int
    unit_cents: int


class PaymentOut(BaseModel):
    status: str | None = None
    reason: str | None = None


class OrderOut(BaseModel):
    reference: str
    status: str
    total_cents: int
    created_at: datetime
    customer: str
    lines: list[LineOut]
    payment: PaymentOut | None = None          # only on creation
    idempotent_replay: bool | None = None      # only when the same Idempotency-Key was replayed


class OrderSummaryOut(BaseModel):
    reference: str
    customer: str
    total_cents: int
    status: str
    created_at: datetime


class ProductOrderedOut(BaseModel):
    product_id: int
    ordered: bool
    lines: int


def order_out(order: Order, payment=None, replay: bool = False) -> OrderOut:
    """Optional fields (`payment`, `idempotent_replay`) are only SET when relevant, and the routes use
    response_model_exclude_unset, so they are omitted otherwise while `"reason": null` is kept."""
    extra = {}
    if payment is not None:
        extra["payment"] = PaymentOut(status=payment.status, reason=payment.reason)
    if replay:
        extra["idempotent_replay"] = True
    return OrderOut(
        reference=order.reference, status=order.status, total_cents=order.total_cents,
        created_at=order.created_at, customer=order.customer,
        lines=[LineOut(product_id=l.product_id, qty=l.qty, unit_cents=l.unit_cents) for l in order.lines],
        **extra)
