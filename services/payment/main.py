"""Payment service — schema PostgreSQL `payments` (role payments_svc)."""
from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

from common.app import create_app
from common.db import connect
from common.security import Claims, require_roles

LIMIT_CENTS = 20_000

app = create_app("payment", "Market — Payment API", "Internal payment service (refuses > EUR 200).")
app.state.checks["postgres"] = lambda: connect().close()


class PaymentIn(BaseModel):
    order_ref: str = Field(min_length=2, max_length=40)
    amount_cents: int = Field(ge=0)
    idempotency_key: str = Field(min_length=3, max_length=120)


@app.post("/v1/payments", status_code=201, tags=["payments"])
def charge(body: PaymentIn, claims: Claims = Depends(require_roles("admin", "service_account"))):
    status, reason = ("failed", "amount_above_limit") if body.amount_cents > LIMIT_CENTS else ("captured", None)
    with connect() as conn:
        row = conn.execute(
            "INSERT INTO payments.payments (order_ref, amount_cents, status, failure_reason, idempotency_key) "
            "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (idempotency_key) DO NOTHING "
            "RETURNING id, order_ref, amount_cents, status, failure_reason",
            (body.order_ref, body.amount_cents, status, reason, body.idempotency_key)).fetchone()
        replay = row is None
        if replay:  # same request already processed: return the original result, charge nothing
            row = conn.execute("SELECT id, order_ref, amount_cents, status, failure_reason FROM payments.payments "
                               "WHERE idempotency_key = %s", (body.idempotency_key,)).fetchone()
    return {**row, "idempotent_replay": replay}


@app.get("/v1/payments/{order_ref}", tags=["payments"])
def get_payment(order_ref: str, claims: Claims = Depends(require_roles("admin", "service_account"))):
    ref = order_ref if order_ref.startswith("#") else f"#{order_ref}"
    with connect() as conn:
        row = conn.execute("SELECT id, order_ref, amount_cents, status, failure_reason, created_at "
                           "FROM payments.payments WHERE order_ref = %s ORDER BY id DESC LIMIT 1", (ref,)).fetchone()
    if not row:
        raise HTTPException(404, "No payment for this order")
    return row
