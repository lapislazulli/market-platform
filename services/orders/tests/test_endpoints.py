"""Endpoint tests: authentication (401), authorization (403), validation (422), response shape."""
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.clients.payment_client import PaymentResult
from app.exceptions.errors import OrderNotFound
from app.main import create_app
from app.models.tables import Order, OrderLine, OrderSummary
from app.security.tokens import make_token
from app.services.order_service import CreateResult

NOW = datetime(2026, 11, 12, 20, 0, tzinfo=timezone.utc)
ORDER = Order("#48500", "paid", 2490, NOW, "Lea", [OrderLine(3, 1, 2490)])
BODY = {"customer": {"email": "lea@example.test", "full_name": "Lea T."}, "lines": [{"product_id": 3, "qty": 1}]}


class StubService:
    def create(self, email, full_name, lines, idempotency_key):
        return CreateResult(order=ORDER, payment=PaymentResult("captured", None, True))

    def list_recent(self, limit, owner_email=None):
        return [OrderSummary("#48500", "Lea", 2490, "paid", NOW)]

    def get(self, ref, owner_email=None):
        if ref.lstrip("#") != "48500":
            raise OrderNotFound("Order not found")
        return ORDER

    def count_lines_for_product(self, product_id):
        return 2

    def advance(self, ref, status):
        return "paid", status


class StubAccounts:
    """account id -> e-mail, like the Auth service lookup"""
    def __init__(self):
        self.emails = {"101": "lea@example.test", "102": "someone@else.test", "103": "intruder@example.test"}

    def email(self, account_id):
        return self.emails.get(account_id)


client = TestClient(create_app(order_service=StubService(), accounts=StubAccounts()))


def auth(role: str, ttl: int = 900) -> dict:
    return {"Authorization": f"Bearer {make_token(f'{role}@market.test', [role], ttl=ttl)}"}


def post(headers):
    return client.post("/v1/orders", json=BODY, headers={"Idempotency-Key": "k-123", **headers})


def test_no_token_is_401():
    assert client.get("/v1/orders").status_code == 401


def test_invalid_and_expired_tokens_are_401():
    assert client.get("/v1/orders", headers={"Authorization": "Bearer abc.def.ghi"}).status_code == 401
    assert client.get("/v1/orders", headers=auth("admin", ttl=-10)).status_code == 401


def test_analyst_can_read_but_not_create():
    assert client.get("/v1/orders", headers=auth("analyst")).status_code == 200
    assert post(auth("analyst")).status_code == 403


def test_catalog_manager_cannot_read_orders():
    assert client.get("/v1/orders", headers=auth("catalog_manager")).status_code == 403


def test_admin_creates_an_order_with_payment_in_the_response():
    r = post(auth("admin"))
    assert r.status_code == 201
    body = r.json()
    assert body["reference"] == "#48500" and body["payment"] == {"status": "captured", "reason": None}
    assert "idempotent_replay" not in body


def test_missing_idempotency_key_or_bad_body_is_422():
    assert client.post("/v1/orders", json=BODY, headers=auth("admin")).status_code == 422
    bad = {"customer": {"email": "nope", "full_name": "L"}, "lines": []}
    assert client.post("/v1/orders", json=bad, headers={"Idempotency-Key": "k-123", **auth("admin")}).status_code == 422


def test_unknown_order_uses_the_common_error_format():
    r = client.get("/v1/orders/99999", headers=auth("admin"))
    assert r.status_code == 404 and r.json() == {"detail": "Order not found", "code": "order_not_found"}


def test_by_product_route_is_not_shadowed_by_the_reference_route():
    r = client.get("/v1/orders/by-product/3", headers=auth("service_account"))
    assert r.status_code == 200 and r.json() == {"product_id": 3, "ordered": True, "lines": 2}


def test_health_and_metrics_are_public():
    assert client.get("/metrics").status_code == 200


# role `customer`
class OwnerAwareStub(StubService):
    """Remembers which owner filter the router passed down."""
    def __init__(self):
        self.seen = []

    def list_recent(self, limit, owner_email=None):
        self.seen.append(("list", owner_email))
        return super().list_recent(limit)

    def get(self, ref, owner_email=None):
        self.seen.append(("get", owner_email))
        if owner_email == "intruder@example.test":
            from app.exceptions.errors import NotYourOrder
            raise NotYourOrder("This order belongs to another customer")
        return super().get(ref)


IDS = {"lea@example.test": "101", "someone@else.test": "102", "intruder@example.test": "103"}


def customer_headers(email="lea@example.test"):
    return {"Authorization": f"Bearer {make_token(IDS[email], ['customer'])}"}


def test_customer_can_order_for_themselves_but_not_for_someone_else():
    stub = OwnerAwareStub()
    c = TestClient(create_app(order_service=stub, accounts=StubAccounts()))
    ok = c.post("/v1/orders", json=BODY, headers={"Idempotency-Key": "k-123", **customer_headers("lea@example.test")})
    assert ok.status_code == 201
    other = c.post("/v1/orders", json=BODY, headers={"Idempotency-Key": "k-124", **customer_headers("someone@else.test")})
    assert other.status_code == 403


def test_customer_listing_and_reading_are_scoped_to_their_login():
    stub = OwnerAwareStub()
    c = TestClient(create_app(order_service=stub, accounts=StubAccounts()))
    assert c.get("/v1/orders", headers=customer_headers()).status_code == 200
    assert c.get("/v1/orders/48500", headers=customer_headers()).status_code == 200
    assert stub.seen == [("list", "lea@example.test"), ("get", "lea@example.test")]
    r = c.get("/v1/orders/48500", headers=customer_headers("intruder@example.test"))
    assert r.status_code == 403 and r.json()["code"] == "not_your_order"


def test_staff_are_not_filtered_and_customer_cannot_use_internal_routes():
    stub = OwnerAwareStub()
    c = TestClient(create_app(order_service=stub, accounts=StubAccounts()))
    c.get("/v1/orders", headers=auth("analyst"))
    assert stub.seen == [("list", None)]
    assert c.get("/v1/orders/by-product/3", headers=customer_headers()).status_code == 403


def test_the_token_carries_no_email():
    import jwt
    token = customer_headers()["Authorization"].split()[1]
    payload = jwt.decode(token, options={"verify_signature": False})
    assert "@" not in str(payload) and payload["sub"] == "101"


def test_unknown_customer_account_is_refused():
    c = TestClient(create_app(order_service=OwnerAwareStub(), accounts=StubAccounts()))
    h = {"Authorization": f"Bearer {make_token('999', ['customer'])}"}
    assert c.get("/v1/orders", headers=h).status_code == 403


def test_only_logistics_admin_and_services_move_a_delivery():
    body = {"status": "preparing"}
    assert client.post("/v1/orders/48500/status", json=body, headers=auth("logistics")).status_code == 200
    assert client.post("/v1/orders/48500/status", json=body, headers=auth("analyst")).status_code == 403
    assert client.post("/v1/orders/48500/status", json={"status": "teleported"}, headers=auth("admin")).status_code == 422
