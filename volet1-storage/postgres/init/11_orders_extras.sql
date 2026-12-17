-- order numbers (#48292...) and the table behind the Idempotency-Key header
SET search_path TO orders;

CREATE SEQUENCE IF NOT EXISTS orders.order_ref_seq START 48292;

CREATE TABLE IF NOT EXISTS orders.idempotency_keys (
    key         TEXT PRIMARY KEY,
    order_ref   TEXT        NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

GRANT USAGE, SELECT ON SEQUENCE orders.order_ref_seq TO orders_svc;
GRANT SELECT, INSERT, UPDATE, DELETE ON orders.idempotency_keys TO orders_svc;
