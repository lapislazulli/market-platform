from datetime import date

from catalog.pricing import active_discount, effective_price_cents, price_after, valid_percent

TODAY = date(2026, 11, 14)


def doc(**kw):
    return {"price_cents": 1000, **kw}


def test_no_discount_means_full_price():
    assert effective_price_cents(doc(), TODAY) == 1000


def test_discount_applies_until_its_last_day_included():
    assert effective_price_cents(doc(discount_percent=30, discount_until="2026-11-14"), TODAY) == 700
    assert effective_price_cents(doc(discount_percent=30, discount_until="2026-11-15"), TODAY) == 700


def test_expired_discount_is_ignored():
    assert active_discount(doc(discount_percent=30, discount_until="2026-11-13"), TODAY) == 0
    assert effective_price_cents(doc(discount_percent=30, discount_until="2026-11-13"), TODAY) == 1000


def test_discount_without_end_date_stays_active():
    assert effective_price_cents(doc(discount_percent=15), TODAY) == 850


def test_rounding_is_to_the_nearest_cent():
    assert price_after(249, 30) == 174          # 174.3
    assert price_after(199, 15) == 169          # 169.15
    assert price_after(249, 50) == 125          # 124.5 rounds UP (not banker's rounding)


def test_percent_bounds():
    assert valid_percent(5) and valid_percent(70)
    assert not valid_percent(4) and not valid_percent(71) and not valid_percent(0)
