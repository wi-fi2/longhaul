import pytest
from shop.pricing import apply_coupon, bulk_discount_pct, line_total


def test_tiers():
    assert [bulk_discount_pct(q) for q in (1, 49, 50, 60, 99, 100, 500)] == [0, 5, 10, 10, 10, 15, 15]


def test_line_total_more():
    assert line_total(199, 100) == 16915
    assert line_total(333, 50) == 14985


def test_coupon_more():
    assert apply_coupon(1000, {"kind": "percent", "value": 150}) == 0
    assert apply_coupon(1000, {"kind": "fixed", "value": 1}) == 999
    with pytest.raises(ValueError):
        apply_coupon(1000, {"kind": "bogus", "value": 1})
