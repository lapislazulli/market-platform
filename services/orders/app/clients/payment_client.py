"""Calls the Payment service (internal, not published by the gateway)."""
from dataclasses import dataclass

from app.clients.resilient import ResilientClient
from app.security.tokens import service_token


@dataclass
class PaymentResult:
    status: str | None
    reason: str | None
    captured: bool


class PaymentClient:
    def __init__(self, http: ResilientClient):
        self._http = http

    def charge(self, order_ref: str, amount_cents: int) -> PaymentResult:
        r = self._http.request("POST", "/v1/payments", token=service_token("orders"), json={
            "order_ref": order_ref, "amount_cents": amount_cents, "idempotency_key": f"{order_ref}:payment"})
        try:
            body = r.json()
        except ValueError:
            body = {}
        status = body.get("status")
        return PaymentResult(status, body.get("failure_reason"),
                             captured=r.status_code in (200, 201) and status == "captured")
