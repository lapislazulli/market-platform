-- results of the streaming job (not used yet)
\getenv analytics_pw ANALYTICS_DB_PASSWORD

SELECT format('CREATE ROLE analytics_svc LOGIN PASSWORD %L', :'analytics_pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'analytics_svc')
\gexec

CREATE SCHEMA IF NOT EXISTS analytics AUTHORIZATION analytics_svc;

-- one row per minute, upserted by the job so a replay never creates duplicates
CREATE TABLE IF NOT EXISTS analytics.kpi_minute (
    window_start   TIMESTAMPTZ PRIMARY KEY,
    orders         INTEGER NOT NULL CHECK (orders >= 0),
    paid           INTEGER NOT NULL CHECK (paid >= 0),
    payment_failed INTEGER NOT NULL CHECK (payment_failed >= 0),
    cancelled      INTEGER NOT NULL CHECK (cancelled >= 0),
    revenue_cents  BIGINT  NOT NULL CHECK (revenue_cents >= 0),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS analytics.alerts (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind         TEXT NOT NULL,
    window_start TIMESTAMPTZ NOT NULL,
    severity     TEXT NOT NULL CHECK (severity IN ('info','warning','critical')),
    message      TEXT NOT NULL,
    value        INTEGER NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (kind, window_start)
);
CREATE INDEX IF NOT EXISTS idx_alerts_created ON analytics.alerts (created_at DESC);

-- one row per micro-batch: throughput, latency and how far behind Kafka the job is
CREATE TABLE IF NOT EXISTS analytics.pipeline_progress (
    batch_id          BIGINT PRIMARY KEY,
    at                TIMESTAMPTZ NOT NULL DEFAULT now(),
    input_rows        INTEGER NOT NULL,
    input_rate        DOUBLE PRECISION,
    processed_rate    DOUBLE PRECISION,
    batch_ms          INTEGER,
    lag_messages      BIGINT
);

GRANT USAGE ON SCHEMA analytics TO analytics_svc;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA analytics TO analytics_svc;
ALTER DEFAULT PRIVILEGES IN SCHEMA analytics GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO analytics_svc;

-- site traffic per minute (from clicks.events)
CREATE TABLE IF NOT EXISTS analytics.clicks_minute (
    window_start   TIMESTAMPTZ PRIMARY KEY,
    page_views     INTEGER NOT NULL DEFAULT 0,
    product_views  INTEGER NOT NULL DEFAULT 0,
    searches       INTEGER NOT NULL DEFAULT 0,
    add_to_cart    INTEGER NOT NULL DEFAULT 0,
    checkouts      INTEGER NOT NULL DEFAULT 0,
    sessions       INTEGER NOT NULL DEFAULT 0,
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- one row per visit (session window): a visit with items in the cart and no checkout is an abandoned cart
CREATE TABLE IF NOT EXISTS analytics.cart_sessions (
    session_id     TEXT NOT NULL,
    session_start  TIMESTAMPTZ NOT NULL,
    session_end    TIMESTAMPTZ NOT NULL,
    items_added    INTEGER NOT NULL,
    checked_out    BOOLEAN NOT NULL,
    PRIMARY KEY (session_id, session_start)
);
CREATE INDEX IF NOT EXISTS idx_cart_sessions_end ON analytics.cart_sessions (session_end DESC);

-- latest fill rate of each site (from stock.events)
CREATE TABLE IF NOT EXISTS analytics.warehouse_fill_live (
    warehouse_id   BIGINT PRIMARY KEY,
    used           INTEGER NOT NULL,
    capacity       INTEGER NOT NULL,
    fill_pct       NUMERIC(5,1) NOT NULL,
    updated_at     TIMESTAMPTZ NOT NULL
);

-- several streaming queries now report their progress
ALTER TABLE analytics.pipeline_progress ADD COLUMN IF NOT EXISTS query_name TEXT NOT NULL DEFAULT 'orders';
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'pipeline_progress_pkey'
             AND pg_get_constraintdef(oid) = 'PRIMARY KEY (batch_id)') THEN
    ALTER TABLE analytics.pipeline_progress DROP CONSTRAINT pipeline_progress_pkey;
    ALTER TABLE analytics.pipeline_progress ADD PRIMARY KEY (query_name, batch_id);
  END IF;
END $$;

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA analytics TO analytics_svc;
