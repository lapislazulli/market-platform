-- demo data, safe to run twice. Same products as the mongodb seed (product_id 1 to 6). Money in cents.
-- Auth users are created by the auth service at startup, so no password hash is stored in the repo.

INSERT INTO inventory.warehouses (name, kind, city, lat, lon, capacity, used) VALUES
    ('Entrepôt Paris Nord', 'warehouse', 'Saint-Denis', 48.936, 2.357, 10000, 9100),
    ('Entrepôt Lyon Sud',   'warehouse', 'Lyon',        45.700, 4.830, 10000, 6100),
    ('Entrepôt Lille',      'warehouse', 'Lille',       50.629, 3.057, 10000, 7800),
    ('Entrepôt Marseille',  'warehouse', 'Marseille',   43.296, 5.370, 10000, 4500)
ON CONFLICT (name) DO NOTHING;

INSERT INTO inventory.stock (product_id, warehouse_id, on_hand, reserved)
SELECT v.product_id, w.id, v.on_hand, 0
FROM (VALUES
    (1, 'Entrepôt Paris Nord', 12),
    (2, 'Entrepôt Lyon Sud',    8),
    (3, 'Entrepôt Lille',      34),
    (4, 'Entrepôt Paris Nord', 51),
    (5, 'Entrepôt Marseille',  27),
    (6, 'Entrepôt Lille',       6)
) AS v(product_id, wh_name, on_hand)
JOIN inventory.warehouses w ON w.name = v.wh_name
ON CONFLICT (product_id) DO NOTHING;

-- stock is tracked per lot: one lot without date for each seeded stock line
INSERT INTO inventory.stock_lots (product_id, warehouse_id, qty, reserved, received_on, expires_on)
SELECT s.product_id, s.warehouse_id, s.on_hand, s.reserved, current_date, NULL
FROM inventory.stock s
WHERE NOT EXISTS (SELECT 1 FROM inventory.stock_lots l WHERE l.product_id = s.product_id);

INSERT INTO orders.customers (email, full_name) VALUES
    ('claire.m@example.test', 'Claire M.'),
    ('yanis.b@example.test',  'Yanis B.'),
    ('sophie.d@example.test', 'Sophie D.'),
    ('marc.l@example.test',   'Marc L.'),
    ('ines.k@example.test',   'Inès K.')
ON CONFLICT (email) DO NOTHING;

INSERT INTO orders.orders (reference, customer_id, status, total_cents, created_at)
SELECT v.reference, c.id, v.status, v.total_cents, v.created_at::timestamptz
FROM (VALUES
    ('#48291', 'claire.m@example.test', 'paid',           11489, '2025-10-15 14:12+00'),
    ('#48290', 'yanis.b@example.test',  'preparing',       7400, '2025-10-15 14:05+00'),
    ('#48289', 'sophie.d@example.test', 'payment_failed', 21380, '2025-10-15 13:58+00'),
    ('#48288', 'marc.l@example.test',   'delivered',       3990, '2025-10-15 13:40+00'),
    ('#48287', 'ines.k@example.test',   'paid',            8999, '2025-10-15 13:22+00')
) AS v(reference, email, status, total_cents, created_at)
JOIN orders.customers c ON c.email = v.email
ON CONFLICT (reference, created_at) DO NOTHING;

INSERT INTO orders.order_lines (order_id, order_created_at, product_id, qty, unit_cents)
SELECT o.id, o.created_at, v.product_id, v.qty, v.unit_cents
FROM (VALUES
    ('#48291', 1, 1, 8999), ('#48291', 3, 1, 2490),
    ('#48290', 2, 1, 7400),
    ('#48289', 6, 1, 14900), ('#48289', 4, 1, 3990), ('#48289', 3, 1, 2490),
    ('#48288', 4, 1, 3990),
    ('#48287', 1, 1, 8999)
) AS v(reference, product_id, qty, unit_cents)
JOIN orders.orders o ON o.reference = v.reference
WHERE NOT EXISTS (SELECT 1 FROM orders.order_lines l WHERE l.order_id = o.id);

INSERT INTO payments.payments (order_ref, amount_cents, status, failure_reason, idempotency_key) VALUES
    ('#48291', 11489, 'captured', NULL, 'seed:#48291'),
    ('#48290',  7400, 'captured', NULL, 'seed:#48290'),
    ('#48289', 21380, 'failed',   'amount_above_limit', 'seed:#48289'),
    ('#48288',  3990, 'captured', NULL, 'seed:#48288'),
    ('#48287',  8999, 'captured', NULL, 'seed:#48287')
ON CONFLICT (idempotency_key) DO NOTHING;
