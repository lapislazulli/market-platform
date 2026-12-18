"""Business logic of the Orders service: the order SAGA, idempotency and compensation."""
import logging
from dataclasses import dataclass

from app.clients.payment_client import PaymentResult
from app.clients.resilient import Unavailable
from app.exceptions.errors import (DeliveryStepRefused, DependencyUnavailable, IdempotencyConflict, NotYourOrder, OrderNotFound,
                                   ProductArchived, ProductNotFound, StockRefused)
from app.models.tables import Order, OrderKey, OrderLine, OrderSummary
from app.schemas.orders import LineIn

log = logging.getLogger("orders")

# delivery steps: one at a time, in this order
NEXT_STEP = {"paid": "preparing", "preparing": "shipped", "shipped": "delivered"}


@dataclass
class CreateResult:
    order: Order
    payment: PaymentResult | None = None
    replay: bool = False


class OrderService:
    def __init__(self, repo, catalog, stock, payment, events):
        self.repo, self.catalog, self.stock, self.payment, self.events = repo, catalog, stock, payment, events

    # create (saga)
    def create(self, email: str, full_name: str, lines: list[LineIn], idempotency_key: str) -> CreateResult:
        # Idempotency: the same request sent twice returns the first order, creates nothing.
        existing = self.repo.find_reference_by_key(idempotency_key)
        if existing:
            return CreateResult(order=self.repo.load(existing), replay=True)

        order_lines = self._price_lines(lines)
        total = sum(l.qty * l.unit_cents for l in order_lines)
        try:
            key = self.repo.create_pending(email, full_name, order_lines, total, idempotency_key)
        except IdempotencyConflict:  # concurrent duplicate request
            return CreateResult(order=self.repo.load(self.repo.find_reference_by_key(idempotency_key)), replay=True)
        ref = key.reference

        reserved: list[OrderLine] = []
        try:
            for line in order_lines:
                reply = self.stock.reserve(ref, line.product_id, line.qty)
                if not reply.ok:
                    self._close(key, "cancelled", total, order_lines, email, reserved)
                    raise StockRefused(f"Order {ref} cancelled: {reply.detail}")
                reserved.append(line)
        except Unavailable as exc:
            self._close(key, "cancelled", total, order_lines, email, reserved)
            raise DependencyUnavailable(f"Order {ref} cancelled, stock service unavailable: {exc}")

        try:
            pay = self.payment.charge(ref, total)
        except Unavailable as exc:
            self._close(key, "cancelled", total, order_lines, email, reserved)
            raise DependencyUnavailable(f"Order {ref} cancelled, payment service unavailable: {exc}")

        if pay.captured:
            self._close(key, "paid", total, order_lines, email, [])
        else:  # payment refused -> the stock goes back
            self._close(key, "payment_failed", total, order_lines, email, reserved)
        return CreateResult(order=self.repo.load(ref), payment=pay)

    def _price_lines(self, lines: list[LineIn]) -> list[OrderLine]:
        merged: dict[int, int] = {}
        for line in lines:  # same product twice -> one line
            merged[line.product_id] = merged.get(line.product_id, 0) + line.qty
        priced = []
        for product_id, qty in merged.items():
            try:
                product = self.catalog.get_product(product_id)
            except Unavailable as exc:
                raise DependencyUnavailable(f"Catalog service unavailable: {exc}")
            if product is None:
                raise ProductNotFound(f"Unknown product {product_id}")
            if product.status != "active":
                raise ProductArchived(f"Product {product_id} is archived and cannot be ordered")
            priced.append(OrderLine(product_id=product_id, qty=qty, unit_cents=product.price_cents))
        return priced

    def _close(self, key: OrderKey, status: str, total: int, lines: list[OrderLine], email: str,
               to_release: list[OrderLine]) -> None:
        """Saga compensation (give the stock back), then the final status, then the Kafka event."""
        for line in to_release:
            try:
                self.stock.release(key.reference, line.product_id, line.qty)
            except Unavailable:
                log.error("COMPENSATION FAILED for %s product %s - manual action needed", key.reference, line.product_id)
        self.repo.set_status(key, status)
        self.events.publish_order_completed(key.reference, status, total, lines, email)

    # delivery
    def advance(self, ref: str, status: str) -> tuple[str, str]:
        ref = ref if ref.startswith("#") else f"#{ref}"
        key, current = self.repo.key_and_status(ref)
        if key is None:
            raise OrderNotFound("Order not found")
        if NEXT_STEP.get(current) != status:
            raise DeliveryStepRefused(f"Order {ref} is '{current}': the next step is "
                                      f"'{NEXT_STEP.get(current, 'none')}', not '{status}'")
        self.repo.set_status(key, status)
        self.events.publish_delivery(ref, current, status)
        return current, status

    # reads
    def get(self, ref: str, owner_email: str | None = None) -> Order:
        """owner_email set (role customer) => the order must belong to that customer, else 403."""
        ref = ref if ref.startswith("#") else f"#{ref}"
        order = self.repo.load(ref)
        if order is None:
            raise OrderNotFound("Order not found")
        if owner_email is not None and (self.repo.owner_email(ref) or "").lower() != owner_email.lower():
            raise NotYourOrder("This order belongs to another customer")
        return order

    def list_recent(self, limit: int, owner_email: str | None = None) -> list[OrderSummary]:
        return self.repo.list_recent(limit, owner_email)

    def count_lines_for_product(self, product_id: int) -> int:
        return self.repo.count_lines_for_product(product_id)
