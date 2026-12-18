"""Calls the running platform and checks every response body against the schema the contract declares for that status code.
Needs the stack (make up). Run with: make contract-test-live"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest
import yaml
from graphql import build_schema, parse, validate
from jsonschema import Draft202012Validator

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
GATEWAY = os.environ.get("GATEWAY", "http://gateway:8000")
PAYMENT = os.environ.get("PAYMENT_URL", "http://payment:8000")
PASSWORD = os.environ["DEMO_PASSWORD"]


def load(service):
    return yaml.safe_load(open(os.path.join(ROOT, "contracts", "openapi", service + ".yaml"), encoding="utf-8"))


def inline(doc, node):
    if isinstance(node, dict):
        if "$ref" in node:
            target = doc
            for part in node["$ref"].lstrip("#/").split("/"):
                target = target[part]
            return inline(doc, target)
        return {k: inline(doc, v) for k, v in node.items()}
    if isinstance(node, list):
        return [inline(doc, v) for v in node]
    return node


CONTRACTS = {s: load(s) for s in ("auth", "orders", "stock", "payment", "dashboard", "tracking")}


def call(method, url, body=None, token=None, headers=None):
    h = {"Content-Type": "application/json", **(headers or {})}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw.decode()


_tokens = {}


def token(email):
    if email not in _tokens:
        status, body = call("POST", GATEWAY + "/v1/auth/login", {"email": email, "password": PASSWORD})
        assert status == 200, body
        _tokens[email] = body["access_token"]
    return _tokens[email]


def check(service, method, template, status, body):
    op = CONTRACTS[service]["paths"][template][method.lower()]
    assert str(status) in op["responses"], "%s %s returned %s, which the contract does not declare" % (method, template, status)
    content = inline(CONTRACTS[service], op["responses"][str(status)]).get("content", {}).get("application/json")
    if content:
        errors = sorted(Draft202012Validator(content["schema"]).iter_errors(body), key=lambda e: list(e.path))
        assert not errors, "%s %s (%s): %s at %s" % (method, template, status, errors[0].message, list(errors[0].path))


ADMIN, ANALYST, CATALOG, LOGISTICS = "admin@market.test", "analyst@market.test", "catalog@market.test", "logistics@market.test"
G = GATEWAY
CASES = [  # (service, method, url, path template, user or None, body, extra headers)
    ("auth", "POST", G + "/v1/auth/login", "/v1/auth/login", None, {"email": ADMIN, "password": PASSWORD}, None),
    ("auth", "POST", G + "/v1/auth/login", "/v1/auth/login", None, {"email": ADMIN, "password": "wrong"}, None),
    ("auth", "POST", G + "/v1/auth/login", "/v1/auth/login", None, {"email": ADMIN}, None),
    ("auth", "GET", G + "/v1/auth/me", "/v1/auth/me", ANALYST, None, None),
    ("auth", "GET", G + "/v1/admin/users", "/v1/admin/users", ADMIN, None, None),
    ("auth", "GET", G + "/v1/admin/users", "/v1/admin/users", ANALYST, None, None),
    ("auth", "POST", G + "/v1/auth/register", "/v1/auth/register", None, {"email": "contract%d@example.test" % time.time(), "password": "Sup3rSecret!"}, None),
    ("auth", "POST", G + "/v1/auth/register", "/v1/auth/register", None, {"email": "customer@market.test", "password": "Sup3rSecret!"}, None),
    ("orders", "GET", G + "/v1/orders?limit=5", "/v1/orders", ANALYST, None, None),
    ("orders", "GET", G + "/v1/orders/48291", "/v1/orders/{ref}", ANALYST, None, None),
    ("orders", "GET", G + "/v1/orders/99999999", "/v1/orders/{ref}", ANALYST, None, None),
    ("orders", "GET", G + "/v1/orders/by-product/3", "/v1/orders/by-product/{product_id}", ADMIN, None, None),
    ("orders", "POST", G + "/v1/orders", "/v1/orders", ADMIN, {"customer": {"email": "contract@example.test", "full_name": "Contract Test"},
                                                                "lines": [{"product_id": 3, "qty": 1}]}, {"Idempotency-Key": "contract-%d" % time.time()}),
    ("orders", "POST", G + "/v1/orders", "/v1/orders", ANALYST, {"customer": {"email": "a@b.test", "full_name": "No"}, "lines": [{"product_id": 3, "qty": 1}]},
     {"Idempotency-Key": "contract-403"}),
    ("orders", "POST", G + "/v1/orders", "/v1/orders", ADMIN, {"customer": {"email": "a@b.test", "full_name": "No"}, "lines": []}, {"Idempotency-Key": "contract-422"}),
    ("stock", "GET", G + "/v1/warehouses", "/v1/warehouses", ANALYST, None, None),
    ("stock", "GET", G + "/v1/inventory", "/v1/inventory", ANALYST, None, None),
    ("stock", "GET", G + "/v1/inventory/3", "/v1/inventory/{product_id}", ANALYST, None, None),
    ("stock", "GET", G + "/v1/inventory/999999", "/v1/inventory/{product_id}", ANALYST, None, None),
    ("stock", "GET", G + "/v1/inventory/at-risk?days=3&lat=48.8566&lon=2.3522&limit=20", "/v1/inventory/at-risk", ANALYST, None, None),
    ("stock", "GET", G + "/v1/inventory/waste-summary", "/v1/inventory/waste-summary", ANALYST, None, None),
    ("stock", "GET", G + "/v1/inventory/lots?limit=30", "/v1/inventory/lots", ANALYST, None, None),
    ("stock", "GET", G + "/v1/inventory/12/locations?lat=48.8566&lon=2.3522", "/v1/inventory/{product_id}/locations", ANALYST, None, None),
    ("stock", "POST", G + "/v1/inventory/lots", "/v1/inventory/lots", ANALYST, {"product_id": 3, "warehouse_id": 1, "qty": 1}, None),
    ("stock", "POST", G + "/v1/inventory/lots", "/v1/inventory/lots", ADMIN, {"product_id": 3, "warehouse_id": 1, "qty": 0}, None),
    ("payment", "GET", PAYMENT + "/v1/payments/48291", "/v1/payments/{order_ref}", ADMIN, None, None),
    ("payment", "GET", PAYMENT + "/v1/payments/NOPE", "/v1/payments/{order_ref}", ADMIN, None, None),
    ("dashboard", "GET", G + "/v1/dashboard/summary", "/v1/dashboard/summary", ANALYST, None, None),
    ("dashboard", "GET", G + "/v1/dashboard/summary", "/v1/dashboard/summary", "customer@market.test", None, None),
    ("orders", "POST", G + "/v1/orders/99999999/status", "/v1/orders/{ref}/status", LOGISTICS, {"status": "preparing"}, None),
    ("orders", "POST", G + "/v1/orders/48291/status", "/v1/orders/{ref}/status", ANALYST, {"status": "preparing"}, None),
    ("orders", "POST", G + "/v1/orders/48291/status", "/v1/orders/{ref}/status", LOGISTICS, {"status": "lost"}, None),
    ("tracking", "POST", G + "/v1/events", "/v1/events", None,
     {"events": [{"type": "page_view", "session_id": "contract-test", "page": "shop"}, {"type": "add_to_cart", "session_id": "contract-test", "product_id": 3, "qty": 1}]}, None),
    ("tracking", "POST", G + "/v1/events", "/v1/events", None, {"events": [{"type": "nope", "session_id": "contract-test"}]}, None),
    ("tracking", "POST", G + "/v1/events", "/v1/events", None, {"events": []}, None),
    ("tracking", "POST", G + "/v1/events", "/v1/events", None, {"events": [{"type": "page_view", "session_id": "contract-test"}]},
     {"Authorization": "Bearer not.a.token"}),
]


@pytest.mark.parametrize("case", CASES, ids=["%s %s %s" % (c[0], c[1], c[2].split("8000", 1)[1]) for c in CASES])
def test_response_matches_contract(case):
    service, method, url, template, user, body, headers = case
    time.sleep(0.06)                                       # stay under the gateway rate limit
    status, data = call(method, url, body, token(user) if user else None, headers)
    check(service, method, template, status, data)


def test_delivery_steps_match_the_contract():
    st, order = call("POST", G + "/v1/orders", {"customer": {"email": "contract@example.test", "full_name": "Contract Test"},
                                                 "lines": [{"product_id": 3, "qty": 1}]}, token(ADMIN), {"Idempotency-Key": "contract-d-%d" % time.time()})
    assert st == 201 and order["status"] == "paid", order
    url = G + "/v1/orders/%s/status" % urllib.parse.quote(order["reference"], safe="")
    for status in ("shipped", "preparing"):               # skipping a step is 409, the next step is 200
        st, body = call("POST", url, {"status": status}, token(LOGISTICS))
        check("orders", "POST", "/v1/orders/{ref}/status", st, body)
        assert st == (409 if status == "shipped" else 200), (status, st, body)


def test_no_token_is_401_with_the_contract_error_shape():
    status, data = call("GET", G + "/v1/orders")
    assert status == 401
    check("orders", "GET", "/v1/orders", status, data)


WEB_APP_QUERIES = [  # the queries the web app sends, they must be valid against the GraphQL contract
    'query($q: String, $c: String) { products(search: $q, category: $c, limit: 60) { productId name category priceCents effectivePriceCents discountPercent attributes } '
    'antiWasteOffers(daysAhead: 3, limit: 12) { productId name store city distanceKm daysLeft priceCents offerPriceCents discountPercent imageUrl } }',
    "{ products(includeArchived: true, limit: 300) { productId name category priceCents effectivePriceCents discountPercent status attributes } }",
    "query($i: Int!, $a: Float, $o: Float) { availability(productId: $i, lat: $a, lon: $o) { name city distanceKm available nextExpiry } }",
    "mutation($i: Int!) { applyMarkdown(productId: $i, percent: 30, days: 3) { productId } }",
    "mutation { applySuggestedMarkdowns(daysAhead: 3) { productId percent } }",
    "query($id: Int!) { product(productId: $id) { productId name effectivePriceCents status } }",   # used by the orders service
    "mutation($in: ProductInput!) { createProduct(input: $in) { productId } }",
    "mutation($i: Int!, $p: ProductPatch!) { updateProduct(productId: $i, patch: $p) { productId } }",
    "mutation($i: Int!) { archiveProduct(productId: $i) { productId } }",
    "mutation($i: Int!) { restoreProduct(productId: $i) { productId } }",
    "mutation($i: Int!) { deleteProduct(productId: $i) }",
]


def test_web_app_and_orders_queries_are_valid_against_the_graphql_contract():
    schema = build_schema(open(os.path.join(ROOT, "contracts", "catalog.graphql"), encoding="utf-8").read())
    problems = [(q[:60], [e.message for e in validate(schema, parse(q))]) for q in WEB_APP_QUERIES]
    assert all(not p for _, p in problems), problems


def test_live_graphql_answer_has_the_contract_types():
    status, data = call("POST", G + "/v1/graphql", {"query": "{ products(limit: 3) { productId name priceCents effectivePriceCents attributes } }"})
    assert status == 200 and not data.get("errors"), data
    for p in data["data"]["products"]:
        assert isinstance(p["productId"], int) and isinstance(p["name"], str) and isinstance(p["effectivePriceCents"], int) and isinstance(p["attributes"], dict)


# ---------------------------------------------------------------- kafka messages against contracts/asyncapi/events.yaml
STARTED_MS = int(time.time() * 1000) - 5000   # only messages produced by this test run (older ones predate the contract version)
EVENTS = yaml.safe_load(open(os.path.join(ROOT, "contracts", "asyncapi", "events.yaml"), encoding="utf-8"))


def recent_messages(topic):
    from confluent_kafka import Consumer, TopicPartition
    c = Consumer({"bootstrap.servers": os.environ.get("KAFKA_BOOTSTRAP", "kafka:19092"), "group.id": "contract-test-%d" % time.time(),
                  "enable.auto.commit": False})
    parts = c.list_topics(topic, timeout=10).topics[topic].partitions
    starts = c.offsets_for_times([TopicPartition(topic, p, STARTED_MS) for p in parts], timeout=10)
    c.assign([tp for tp in starts if tp.offset >= 0])
    out, idle = [], 0
    while idle < 3 and len(out) < 500:
        m = c.poll(1.0)
        if m is None:
            idle += 1
        elif not m.error():
            out.append(json.loads(m.value()))
    c.close()
    return out


@pytest.mark.parametrize("channel", ["orders", "clicks", "stock", "deliveries"])
def test_kafka_messages_match_the_event_contract(channel):
    ch = EVENTS["channels"][channel]
    (ref,) = [m["$ref"] for m in ch["messages"].values()]
    schema = EVENTS["components"]["messages"][ref.rsplit("/", 1)[1]]["payload"]
    msgs = recent_messages(ch["address"])
    assert msgs, "no message on %s during the test run" % ch["address"]
    for m in msgs:
        errors = list(Draft202012Validator(schema).iter_errors(m))
        assert not errors, "%s: %s in %s" % (ch["address"], errors[0].message, m)

