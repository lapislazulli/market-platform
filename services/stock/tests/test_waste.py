import pytest

from stock import waste
from stock.waste import (haversine_km, markdown_percent, nearest_transfer_target, suggest_action, surplus_units)


def test_haversine_known_distances():
    assert haversine_km(48.8566, 2.3522, 45.7640, 4.8357) == pytest.approx(392, abs=3)   # Paris - Lyon
    assert haversine_km(50.6292, 3.0573, 50.6292, 3.0573) == 0


def test_surplus_is_available_minus_expected_sales():
    assert surplus_units(30, 2.0, 5) == 20          # 10 expected to sell, 20 left over
    assert surplus_units(30, 10.0, 5) == -20        # sells out long before the date
    assert surplus_units(8, 3.0, 0) == 8            # last day: nothing more to sell


def test_markdown_gets_bigger_as_the_date_gets_closer():
    assert [markdown_percent(d) for d in (5, 4, 3, 2, 1, 0)] == [15, 15, 30, 30, 50, 50]
    assert markdown_percent(6) is None


def test_expired_lot_is_never_suggested_for_sale():
    assert suggest_action(-1, 10) == {"action": "expired"}


def test_no_action_when_it_will_sell_out_or_date_is_far():
    assert suggest_action(3, -5) is None
    assert suggest_action(3, 0) is None
    assert suggest_action(waste.HORIZON_DAYS + 1, 50) is None


def test_last_day_means_donation():
    assert suggest_action(0, 12) == {"action": "donate"}


def test_nearby_empty_store_means_transfer_when_there_is_time():
    target = {"warehouse_id": 7, "name": "Market Lille Centre", "distance_km": 4.26}
    assert suggest_action(3, 10, target) == {"action": "transfer", "to_warehouse_id": 7,
                                             "to_name": "Market Lille Centre", "distance_km": 4.3}
    assert suggest_action(1, 10, target) == {"action": "markdown", "percent": 50}   # too late to move it


def test_default_is_a_markdown():
    assert suggest_action(4, 10) == {"action": "markdown", "percent": 15}
    assert suggest_action(2, 10) == {"action": "markdown", "percent": 30}


STORES = [{"id": 1, "name": "A", "kind": "store", "lat": 50.63, "lon": 3.06},
          {"id": 2, "name": "B", "kind": "store", "lat": 50.64, "lon": 3.07},      # ~1.5 km from A, has none
          {"id": 3, "name": "C", "kind": "store", "lat": 50.65, "lon": 3.08},      # ~3 km but well stocked
          {"id": 4, "name": "D", "kind": "store", "lat": 43.30, "lon": 5.37},      # Marseille: too far
          {"id": 5, "name": "W", "kind": "warehouse", "lat": 50.631, "lon": 3.061}]  # a warehouse is never a target
LOT = {"warehouse_id": 1, "lat": 50.63, "lon": 3.06}


def test_transfer_target_is_nearest_store_with_almost_no_stock():
    t = nearest_transfer_target(LOT, STORES, {1: 40, 3: 30, 4: 0})
    assert t["warehouse_id"] == 2 and t["distance_km"] < 5


def test_no_transfer_target_when_everything_nearby_is_stocked_or_far():
    assert nearest_transfer_target(LOT, STORES, {2: 10, 3: 10, 4: 0}) is None
    assert nearest_transfer_target({"warehouse_id": 1, "lat": None, "lon": None}, STORES, {}) is None
