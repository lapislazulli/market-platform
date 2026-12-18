"""PostgreSQL access for the `orders` schema. All SQL of the service lives here."""
import psycopg

from app.core.database import connect
from app.exceptions.errors import IdempotencyConflict
from app.models.tables import Order, OrderKey, OrderLine, OrderSummary


class OrdersRepository:
    def find_reference_by_key(self, key: str) -> str | None:
        with connect() as conn:
            row = conn.execute("SELECT order_ref FROM orders.idempotency_keys WHERE key = %s", (key,)).fetchone()
        return row["order_ref"] if row else None

    def load(self, reference: str) -> Order | None:
        with connect() as conn:
            o = conn.execute(
                "SELECT o.reference, o.status, o.total_cents, o.created_at, c.full_name AS customer "
                "FROM orders.orders o JOIN orders.customers c ON c.id = o.customer_id "
                "WHERE o.reference = %s", (reference,)).fetchone()
            if not o:
                return None
            lines = conn.execute(
                "SELECT l.product_id, l.qty, l.unit_cents FROM orders.order_lines l "
                "JOIN orders.orders o ON o.id = l.order_id AND o.created_at = l.order_created_at "
                "WHERE o.reference = %s ORDER BY l.id", (reference,)).fetchall()
        return Order(**o, lines=[OrderLine(**l) for l in lines])

    def owner_email(self, reference: str) -> str | None:
        with connect() as conn:
            row = conn.execute("SELECT c.email FROM orders.orders o JOIN orders.customers c ON c.id = o.customer_id "
                               "WHERE o.reference = %s", (reference,)).fetchone()
        return row["email"] if row else None

    def list_recent(self, limit: int, owner_email: str | None = None) -> list[OrderSummary]:
        """owner_email set => only that customer's orders (role `customer`)."""
        with connect() as conn:
            rows = conn.execute(
                "SELECT o.reference, c.full_name AS customer, o.total_cents, o.status, o.created_at "
                "FROM orders.orders o JOIN orders.customers c ON c.id = o.customer_id "
                "WHERE (%s::text IS NULL OR lower(c.email) = lower(%s)) "
                "ORDER BY o.created_at DESC, o.id DESC LIMIT %s", (owner_email, owner_email, limit)).fetchall()
        return [OrderSummary(**r) for r in rows]

    def count_lines_for_product(self, product_id: int) -> int:
        with connect() as conn:
            return conn.execute("SELECT count(*) AS n FROM orders.order_lines WHERE product_id = %s",
                                (product_id,)).fetchone()["n"]

    def create_pending(self, email: str, full_name: str, lines: list[OrderLine], total_cents: int,
                       idempotency_key: str) -> OrderKey:
        """Customer + order + lines + idempotency key in ONE transaction: all or nothing."""
        try:
            with connect() as conn:
                cust = conn.execute(
                    "INSERT INTO orders.customers (email, full_name) VALUES (%s, %s) "
                    "ON CONFLICT (email) DO UPDATE SET full_name = EXCLUDED.full_name RETURNING id",
                    (email, full_name)).fetchone()
                ref = conn.execute("SELECT '#' || nextval('orders.order_ref_seq') AS ref").fetchone()["ref"]
                order = conn.execute(
                    "INSERT INTO orders.orders (reference, customer_id, status, total_cents) "
                    "VALUES (%s, %s, 'pending', %s) RETURNING id, created_at", (ref, cust["id"], total_cents)).fetchone()
                for l in lines:
                    conn.execute(
                        "INSERT INTO orders.order_lines (order_id, order_created_at, product_id, qty, unit_cents) "
                        "VALUES (%s, %s, %s, %s, %s)", (order["id"], order["created_at"], l.product_id, l.qty, l.unit_cents))
                conn.execute("INSERT INTO orders.idempotency_keys (key, order_ref) VALUES (%s, %s)",
                             (idempotency_key, ref))
        except psycopg.errors.UniqueViolation as exc:  # same key inserted concurrently
            raise IdempotencyConflict() from exc
        return OrderKey(id=order["id"], created_at=order["created_at"], reference=ref)

    def key_and_status(self, reference: str):
        with connect() as conn:
            row = conn.execute("SELECT id, created_at, reference, status FROM orders.orders WHERE reference = %s",
                               (reference,)).fetchone()
        if not row:
            return None, None
        return OrderKey(id=row["id"], created_at=row["created_at"], reference=row["reference"]), row["status"]

    def set_status(self, key: OrderKey, status: str) -> None:
        with connect() as conn:
            conn.execute("UPDATE orders.orders SET status = %s WHERE id = %s AND created_at = %s",
                         (status, key.id, key.created_at))
