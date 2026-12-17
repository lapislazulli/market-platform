-- payment service. The business rule (refuse above 200 EUR) lives in the service.
CREATE SCHEMA IF NOT EXISTS payments AUTHORIZATION payments_svc;
SET search_path TO payments;

CREATE TABLE payments (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_ref       TEXT    NOT NULL,
    amount_cents    INTEGER NOT NULL CHECK (amount_cents >= 0),
    status          TEXT    NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending','authorized','captured','failed','refunded')),
    failure_reason  TEXT,
    idempotency_key TEXT    NOT NULL UNIQUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

COMMENT ON TABLE payments IS 'Amounts above 20000 cents (200 EUR) are refused (status = failed).';

CREATE INDEX idx_payments_order  ON payments (order_ref);
CREATE INDEX idx_payments_status ON payments (status);

GRANT USAGE ON SCHEMA payments TO payments_svc;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA payments TO payments_svc;
ALTER DEFAULT PRIVILEGES IN SCHEMA payments GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO payments_svc;
