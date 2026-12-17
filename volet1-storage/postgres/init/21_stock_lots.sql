-- lots (quantity + best-before date) and site coordinates. Safe to run twice.
-- stock.on_hand / stock.reserved stay as the per-product total, the service keeps them equal to the sum of the lots.
SET search_path TO inventory;

ALTER TABLE warehouses ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'warehouse';
ALTER TABLE warehouses ADD COLUMN IF NOT EXISTS city TEXT;
ALTER TABLE warehouses ADD COLUMN IF NOT EXISTS lat  DOUBLE PRECISION;
ALTER TABLE warehouses ADD COLUMN IF NOT EXISTS lon  DOUBLE PRECISION;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_wh_kind') THEN
    ALTER TABLE warehouses ADD CONSTRAINT chk_wh_kind CHECK (kind IN ('warehouse','store'));
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_wh_geo') THEN
    ALTER TABLE warehouses ADD CONSTRAINT chk_wh_geo CHECK (
      (lat IS NULL AND lon IS NULL) OR (lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180));
  END IF;
END $$;

UPDATE warehouses SET city = 'Saint-Denis', lat = 48.936, lon = 2.357 WHERE name = 'Entrepôt Paris Nord' AND lat IS NULL;
UPDATE warehouses SET city = 'Lyon',        lat = 45.700, lon = 4.830 WHERE name = 'Entrepôt Lyon Sud'   AND lat IS NULL;
UPDATE warehouses SET city = 'Lille',       lat = 50.629, lon = 3.057 WHERE name = 'Entrepôt Lille'      AND lat IS NULL;
UPDATE warehouses SET city = 'Marseille',   lat = 43.296, lon = 5.370 WHERE name = 'Entrepôt Marseille'  AND lat IS NULL;

CREATE TABLE IF NOT EXISTS stock_lots (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id    INTEGER NOT NULL REFERENCES stock(product_id) ON DELETE CASCADE,
    warehouse_id  BIGINT  NOT NULL REFERENCES warehouses(id),
    qty           INTEGER NOT NULL CHECK (qty >= 0),
    reserved      INTEGER NOT NULL DEFAULT 0 CHECK (reserved >= 0),
    received_on   DATE    NOT NULL DEFAULT current_date,
    expires_on    DATE,
    CHECK (reserved <= qty),
    CHECK (expires_on IS NULL OR expires_on >= received_on)
);
CREATE INDEX IF NOT EXISTS idx_lots_fefo      ON stock_lots (product_id, expires_on NULLS LAST);
CREATE INDEX IF NOT EXISTS idx_lots_warehouse ON stock_lots (warehouse_id);
CREATE INDEX IF NOT EXISTS idx_lots_expiry    ON stock_lots (expires_on) WHERE expires_on IS NOT NULL;

-- which lots a reservation took from, so a release gives back to the same lots
CREATE TABLE IF NOT EXISTS stock_move_lots (
    move_id  BIGINT NOT NULL REFERENCES stock_moves(id) ON DELETE CASCADE,
    lot_id   BIGINT NOT NULL REFERENCES stock_lots(id)  ON DELETE CASCADE,
    qty      INTEGER NOT NULL CHECK (qty > 0),
    PRIMARY KEY (move_id, lot_id)
);

CREATE TABLE IF NOT EXISTS waste_events (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id    INTEGER NOT NULL,
    warehouse_id  BIGINT  NOT NULL,
    lot_id        BIGINT,
    qty           INTEGER NOT NULL CHECK (qty > 0),
    reason        TEXT    NOT NULL CHECK (reason IN ('expired','donated','transferred')),
    at            TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_waste_at ON waste_events (at DESC);

-- existing stock rows get one lot without a date
INSERT INTO stock_lots (product_id, warehouse_id, qty, reserved, received_on, expires_on)
SELECT s.product_id, s.warehouse_id, s.on_hand, s.reserved, current_date, NULL
FROM stock s
WHERE NOT EXISTS (SELECT 1 FROM stock_lots l WHERE l.product_id = s.product_id);

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA inventory TO inventory_svc;
