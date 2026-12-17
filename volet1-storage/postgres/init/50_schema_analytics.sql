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
