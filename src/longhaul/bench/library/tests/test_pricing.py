from shop.pricing import apply_coupon, bulk_discount_pct, line_total, with_tax


def test_bulk_discount():
    assert bulk_discount_pct(9) == 0
    assert bulk_discount_pct(10) == 5
    assert bulk_discount_pct(100) == 15


def test_line_total():
    assert line_total(250, 2) == 500
    assert line_total(1000, 10) == 9500


def test_coupons():
    assert apply_coupon(1000, {"kind": "percent", "value": 25}) == 750
    assert apply_coupon(500, {"kind": "fixed", "value": 800}) == 0


def test_with_tax():
    assert with_tax(1000, 8.5) == 1085
