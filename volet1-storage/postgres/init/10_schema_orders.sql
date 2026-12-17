-- orders service. No foreign key to other services: product_id is checked by the code.
-- Prices are in cents.
CREATE SCHEMA IF NOT EXISTS orders AUTHORIZATION orders_svc;
SET search_path TO orders;

CREATE TABLE customers (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email       TEXT        NOT NULL UNIQUE,
    full_name   TEXT        NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- partitioned by month, so the primary key has to include created_at
CREATE TABLE orders (
    id            BIGINT      GENERATED ALWAYS AS IDENTITY,
    reference     TEXT        NOT NULL,
    customer_id   BIGINT      NOT NULL REFERENCES customers(id),
    status        TEXT        NOT NULL DEFAULT 'pending'
                  CHECK (status IN ('pending','paid','preparing','payment_failed','shipped','delivered','cancelled')),
    total_cents   INTEGER     NOT NULL CHECK (total_cents >= 0),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (id, created_at),
    UNIQUE (reference, created_at)
) PARTITION BY RANGE (created_at);

CREATE TABLE orders_2025_10 PARTITION OF orders FOR VALUES FROM ('2025-10-01') TO ('2025-11-01');
CREATE TABLE orders_2025_11 PARTITION OF orders FOR VALUES FROM ('2025-11-01') TO ('2025-12-01');
CREATE TABLE orders_default PARTITION OF orders DEFAULT;

CREATE TABLE order_lines (
    id                BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id          BIGINT      NOT NULL,
    order_created_at  TIMESTAMPTZ NOT NULL,
    product_id        INTEGER     NOT NULL,
    qty               INTEGER     NOT NULL CHECK (qty > 0),
    unit_cents        INTEGER     NOT NULL CHECK (unit_cents >= 0),
    FOREIGN KEY (order_id, order_created_at) REFERENCES orders(id, created_at) ON DELETE CASCADE
);

CREATE INDEX idx_orders_customer ON orders (customer_id);
CREATE INDEX idx_orders_status   ON orders (status);
CREATE INDEX idx_orders_created  ON orders (created_at DESC);
CREATE INDEX idx_lines_order     ON order_lines (order_id);
CREATE INDEX idx_lines_product   ON order_lines (product_id);

GRANT USAGE ON SCHEMA orders TO orders_svc;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA orders TO orders_svc;
ALTER DEFAULT PRIVILEGES IN SCHEMA orders GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO orders_svc;
