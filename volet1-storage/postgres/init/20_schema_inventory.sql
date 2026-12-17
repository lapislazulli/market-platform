-- stock service
CREATE SCHEMA IF NOT EXISTS inventory AUTHORIZATION inventory_svc;
SET search_path TO inventory;

CREATE TABLE warehouses (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        TEXT    NOT NULL UNIQUE,
    capacity    INTEGER NOT NULL CHECK (capacity > 0),
    used        INTEGER NOT NULL DEFAULT 0 CHECK (used >= 0)
);
ALTER TABLE warehouses ADD CONSTRAINT chk_used_le_capacity CHECK (used <= capacity);

-- one row per product (product_id comes from the catalog, no foreign key)
CREATE TABLE stock (
    product_id      INTEGER PRIMARY KEY,
    warehouse_id    BIGINT  NOT NULL REFERENCES warehouses(id),
    on_hand         INTEGER NOT NULL DEFAULT 0 CHECK (on_hand >= 0),
    reserved        INTEGER NOT NULL DEFAULT 0 CHECK (reserved >= 0),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (reserved <= on_hand)
);

-- one row per reserve/release call; the unique key makes a retry harmless
CREATE TABLE stock_moves (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id      INTEGER NOT NULL,
    order_ref       TEXT    NOT NULL,
    kind            TEXT    NOT NULL CHECK (kind IN ('reserve','release','ship')),
    qty             INTEGER NOT NULL CHECK (qty > 0),
    idempotency_key TEXT    NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (idempotency_key)
);

CREATE INDEX idx_stock_warehouse ON stock (warehouse_id);
CREATE INDEX idx_stock_low       ON stock (on_hand);
CREATE INDEX idx_moves_order     ON stock_moves (order_ref);
CREATE INDEX idx_moves_product   ON stock_moves (product_id);

GRANT USAGE ON SCHEMA inventory TO inventory_svc;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA inventory TO inventory_svc;
ALTER DEFAULT PRIVILEGES IN SCHEMA inventory GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO inventory_svc;
