"""Unit tests of the saga (services/order_service.py)."""
import pytest

from app.exceptions.errors import (DependencyUnavailable, ProductArchived, ProductNotFound, StockRefused)
from app.schemas.orders import LineIn
from app.services.order_service import OrderService
from tests.fakes import FakeCatalog, FakeEvents, FakePayment, FakeRepo, FakeStock


def build(**overrides):
    parts = dict(repo=FakeRepo(), catalog=FakeCatalog(), stock=FakeStock(), payment=FakePayment(), events=FakeEvents())
    parts.update(overrides)
    return OrderService(**parts), parts


def lines(*pairs):
    return [LineIn(product_id=p, qty=q) for p, q in pairs]


def test_paid_order_reserves_stock_charges_once_and_publishes_event():
    svc, p = build()
    res = svc.create("a@b.test", "Lea", lines((3, 1)), "key-1")
    assert res.order.status == "paid" and res.order.total_cents == 2490
    assert p["stock"].reserved == [(res.order.reference, 3, 1)] and p["stock"].released == []
    assert p["payment"].charges == [(res.order.reference, 2490)]
    assert p["events"].published == [(res.order.reference, "paid", 2490)]


def test_price_comes_from_catalog_not_from_client():
    svc, _ = build()
    res = svc.create("a@b.test", "Lea", lines((1, 2)), "key-2")
    assert res.order.lines[0].unit_cents == 8999 and res.order.total_cents == 17998


def test_payment_refused_releases_the_reserved_stock():
    svc, p = build()
    res = svc.create("a@b.test", "Lea", lines((6, 3)), "key-3")  # 3 x 149 EUR = 447 EUR > 200 EUR
    assert res.order.status == "payment_failed"
    assert res.payment.reason == "amount_above_limit"
    assert p["stock"].released == p["stock"].reserved           # compensation: everything given back
    assert p["events"].published[-1][1] == "payment_failed"


def test_insufficient_stock_cancels_and_gives_back_earlier_lines():
    svc, p = build(stock=FakeStock(available={1: 12, 6: 1}))
    with pytest.raises(StockRefused):
        svc.create("a@b.test", "Lea", lines((1, 1), (6, 5)), "key-4")  # line 1 reserved, line 2 refused
    ref = next(iter(p["repo"].orders))
    assert p["repo"].orders[ref].status == "cancelled"
    assert [m[1] for m in p["stock"].released] == [1]                  # only the first line is given back
    assert p["payment"].charges == []                                  # payment never attempted


def test_stock_service_down_cancels_the_order():
    svc, p = build(stock=FakeStock(down=True))
    with pytest.raises(DependencyUnavailable):
        svc.create("a@b.test", "Lea", lines((3, 1)), "key-5")
    assert next(iter(p["repo"].orders.values())).status == "cancelled"
    assert p["payment"].charges == []


def test_payment_service_down_releases_stock_and_cancels():
    svc, p = build(payment=FakePayment(down=True))
    with pytest.raises(DependencyUnavailable):
        svc.create("a@b.test", "Lea", lines((3, 1)), "key-6")
    assert next(iter(p["repo"].orders.values())).status == "cancelled"
    assert len(p["stock"].released) == 1


def test_same_idempotency_key_creates_nothing_new():
    svc, p = build()
    first = svc.create("a@b.test", "Lea", lines((3, 1)), "same-key")
    second = svc.create("a@b.test", "Lea", lines((3, 1)), "same-key")
    assert second.replay is True and second.order.reference == first.order.reference
    assert len(p["repo"].orders) == 1 and len(p["stock"].reserved) == 1 and len(p["payment"].charges) == 1


def test_duplicate_lines_are_merged():
    svc, _ = build()
    res = svc.create("a@b.test", "Lea", lines((3, 1), (3, 2)), "key-7")
    assert len(res.order.lines) == 1 and res.order.lines[0].qty == 3


def test_unknown_and_archived_products_are_rejected_before_anything_is_written():
    svc, p = build()
    with pytest.raises(ProductNotFound):
        svc.create("a@b.test", "Lea", lines((404, 1)), "key-8")
    with pytest.raises(ProductArchived):
        svc.create("a@b.test", "Lea", lines((9, 1)), "key-9")
    assert p["repo"].orders == {}


def test_catalog_down_is_a_503_and_nothing_is_written():
    svc, p = build(catalog=FakeCatalog(down=True))
    with pytest.raises(DependencyUnavailable):
        svc.create("a@b.test", "Lea", lines((3, 1)), "key-10")
    assert p["repo"].orders == {}


def test_customer_sees_only_their_own_orders_and_cannot_open_others():
    from app.exceptions.errors import NotYourOrder
    svc, _ = build()
    mine = svc.create("lea@example.test", "Lea", lines((3, 1)), "k-a").order
    other = svc.create("marc@example.test", "Marc", lines((3, 1)), "k-b").order
    assert [o.reference for o in svc.list_recent(10, owner_email="LEA@example.test")] == [mine.reference]   # case-insensitive
    assert len(svc.list_recent(10)) == 2                                                                      # staff: all
    assert svc.get(mine.reference, owner_email="lea@example.test").reference == mine.reference
    with pytest.raises(NotYourOrder):
        svc.get(other.reference, owner_email="lea@example.test")
    assert svc.get(other.reference).reference == other.reference                                              # staff: any


def test_delivery_moves_one_step_at_a_time_and_is_published():
    from app.exceptions.errors import DeliveryStepRefused, OrderNotFound
    svc, p = build()
    ref = svc.create("a@b.test", "Lea", lines((3, 1)), "k-del").order.reference
    with pytest.raises(DeliveryStepRefused):
        svc.advance(ref, "delivered")
    for step in ("preparing", "shipped", "delivered"):
        assert svc.advance(ref, step)[1] == step
    assert [e[1] for e in p["events"].published if e[1].startswith("delivery:")] == ["delivery:preparing", "delivery:shipped", "delivery:delivered"]
    with pytest.raises(DeliveryStepRefused):
        svc.advance(ref, "preparing")
    with pytest.raises(OrderNotFound):
        svc.advance("#1", "preparing")


def test_a_failed_payment_order_cannot_be_shipped():
    from app.exceptions.errors import DeliveryStepRefused
    svc, _ = build()
    ref = svc.create("a@b.test", "Lea", lines((6, 3)), "k-fail-del").order.reference
    with pytest.raises(DeliveryStepRefused):
        svc.advance(ref, "preparing")
