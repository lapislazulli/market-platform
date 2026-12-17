-- EXPLAIN before/after an index, and partition pruning, on a throwaway table of 300 000 orders.
-- Runs in its own schema and drops it at the end:  make explain
\set ON_ERROR_STOP on
\pset pager off

DROP SCHEMA IF EXISTS explain_demo CASCADE;
CREATE SCHEMA explain_demo;
SET search_path TO explain_demo;
SET max_parallel_workers_per_gather = 0;

CREATE TABLE orders_big (
    id           BIGINT      NOT NULL,
    customer_id  BIGINT      NOT NULL,
    status       TEXT        NOT NULL,
    total_cents  INTEGER     NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (id, created_at)
) PARTITION BY RANGE (created_at);

CREATE TABLE orders_big_2025_09 PARTITION OF orders_big FOR VALUES FROM ('2025-09-01') TO ('2025-10-01');
CREATE TABLE orders_big_2025_10 PARTITION OF orders_big FOR VALUES FROM ('2025-10-01') TO ('2025-11-01');
CREATE TABLE orders_big_2025_11 PARTITION OF orders_big FOR VALUES FROM ('2025-11-01') TO ('2025-12-01');
CREATE TABLE orders_big_2025_12 PARTITION OF orders_big FOR VALUES FROM ('2025-12-01') TO ('2026-01-01');

INSERT INTO orders_big
SELECT g,
       1 + (random() * 19999)::int,
       (ARRAY['paid','preparing','payment_failed','delivered','cancelled'])[1 + (random() * 4)::int],
       500 + (random() * 30000)::int,
       timestamptz '2025-09-01' + random() * interval '120 days'
FROM generate_series(1, 300000) g;
ANALYZE orders_big;

\echo '--- 1) one customer, no index'
EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF, SUMMARY ON) SELECT * FROM orders_big WHERE customer_id = 4242;

CREATE INDEX idx_orders_big_customer ON orders_big (customer_id);
ANALYZE orders_big;

\echo '--- 2) same query with an index on customer_id'
EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF, SUMMARY ON) SELECT * FROM orders_big WHERE customer_id = 4242;

\echo '--- 3) one month: only the october partition is read'
EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF, SUMMARY ON)
SELECT count(*), sum(total_cents) FROM orders_big WHERE created_at >= '2025-10-01' AND created_at < '2025-11-01';

\echo '--- 4) no date filter: all four partitions are read'
EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF, SUMMARY ON) SELECT count(*), sum(total_cents) FROM orders_big;

DROP SCHEMA explain_demo CASCADE;
