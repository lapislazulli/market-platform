"""Calls the Stock service: reserve, and release (saga compensation). Both are idempotent."""
from dataclasses import dataclass

from app.clients.resilient import ResilientClient
from app.security.tokens import service_token


@dataclass
class StockReply:
    ok: bool
    detail: str = ""


class StockClient:
    def __init__(self, http: ResilientClient):
        self._http = http

    def _move(self, action: str, order_ref: str, product_id: int, qty: int):
        return self._http.request("POST", f"/v1/inventory/{action}", token=service_token("orders"), json={
            "product_id": product_id, "qty": qty, "order_ref": order_ref,
            "idempotency_key": f"{order_ref}:{product_id}:{action}"})

    def reserve(self, order_ref: str, product_id: int, qty: int) -> StockReply:
        r = self._move("reserve", order_ref, product_id, qty)
        if r.status_code == 200:
            return StockReply(True)
        try:
            detail = r.json().get("detail", "stock refused")
        except ValueError:
            detail = "stock refused"
        return StockReply(False, str(detail))

    def release(self, order_ref: str, product_id: int, qty: int) -> None:
        self._move("release", order_ref, product_id, qty)
