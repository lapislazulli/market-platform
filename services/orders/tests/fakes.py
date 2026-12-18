"""In-memory stand-ins for the repository and the downstream services (no network, no database)."""
from datetime import datetime, timezone

from app.clients.catalog_client import CatalogProduct
from app.clients.payment_client import PaymentResult
from app.clients.resilient import Unavailable
from app.clients.stock_client import StockReply
from app.models.tables import Order, OrderKey


class FakeRepo:
    def __init__(self):
        self.orders, self.keys, self.seq, self.owners = {}, {}, 48400, {}

    def find_reference_by_key(self, key):
        return self.keys.get(key)

    def load(self, ref):
        return self.orders.get(ref)

    def create_pending(self, email, full_name, lines, total, key):
        self.seq += 1
        ref = f"#{self.seq}"
        order = Order(reference=ref, status="pending", total_cents=total,
                      created_at=datetime.now(timezone.utc), customer=full_name, lines=list(lines))
        self.orders[ref], self.keys[key], self.owners[ref] = order, ref, email
        return OrderKey(id=self.seq, created_at=order.created_at, reference=ref)

    def key_and_status(self, ref):
        o = self.orders.get(ref)
        if not o:
            return None, None
        return OrderKey(id=0, created_at=o.created_at, reference=ref), o.status

    def set_status(self, key, status):
        self.orders[key.reference].status = status

    def owner_email(self, ref):
        return self.owners.get(ref)

    def list_recent(self, limit, owner_email=None):
        from app.models.tables import OrderSummary
        return [OrderSummary(o.reference, o.customer, o.total_cents, o.status, o.created_at)
                for ref, o in self.orders.items()
                if owner_email is None or self.owners[ref].lower() == owner_email.lower()][:limit]

    def count_lines_for_product(self, product_id):
        return sum(1 for o in self.orders.values() for l in o.lines if l.product_id == product_id)


class FakeCatalog:
    def __init__(self, products=None, down=False):
        self.products = products if products is not None else {
            1: CatalogProduct(1, 8999, "active"), 3: CatalogProduct(3, 2490, "active"),
            6: CatalogProduct(6, 14900, "active"), 9: CatalogProduct(9, 500, "inactive")}
        self.down = down

    def get_product(self, product_id):
        if self.down:
            raise Unavailable("catalog down")
        return self.products.get(product_id)


class FakeStock:
    def __init__(self, available=None, down=False):
        self.available = available if available is not None else {1: 12, 3: 34, 6: 6}
        self.down, self.reserved, self.released = down, [], []

    def reserve(self, ref, product_id, qty):
        if self.down:
            raise Unavailable("stock down")
        if self.available.get(product_id, 0) < qty:
            return StockReply(False, "Insufficient stock")
        self.reserved.append((ref, product_id, qty))
        return StockReply(True)

    def release(self, ref, product_id, qty):
        self.released.append((ref, product_id, qty))


class FakePayment:
    def __init__(self, limit_cents=20_000, down=False):
        self.limit, self.down, self.charges = limit_cents, down, []

    def charge(self, ref, amount):
        if self.down:
            raise Unavailable("payment down")
        self.charges.append((ref, amount))
        if amount > self.limit:
            return PaymentResult("failed", "amount_above_limit", False)
        return PaymentResult("captured", None, True)


class FakeEvents:
    def __init__(self):
        self.published = []

    def publish_delivery(self, ref, previous, status):
        self.published.append((ref, "delivery:" + status, previous))

    def publish_order_completed(self, ref, status, total, lines, email):
        self.published.append((ref, status, total))
