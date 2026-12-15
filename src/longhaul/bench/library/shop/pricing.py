"""Line prices, bulk discounts, coupons and tax."""

from .money import percent_of

# (minimum quantity, discount percent), checked in this order; the first match wins.
BULK_TIERS = [(100, 15), (50, 10), (10, 5)]


def bulk_discount_pct(qty: int) -> int:
    for min_qty, pct in BULK_TIERS:
        if qty >= min_qty:
            return pct
    return 0


def line_total(unit_cents: int, qty: int) -> int:
    """Price of `qty` units after the bulk discount."""
    gross = unit_cents * qty
    return gross - percent_of(gross, bulk_discount_pct(qty))


def with_tax(cents: int, rate_pct: float) -> int:
    return cents + percent_of(cents, rate_pct)


def apply_coupon(cents: int, coupon: dict) -> int:
    """A coupon is {'kind': 'percent' or 'fixed', 'value': n}. The result never goes below zero."""
    if coupon["kind"] == "percent":
        off = percent_of(cents, coupon["value"])
    elif coupon["kind"] == "fixed":
        off = coupon["value"]
    else:
        raise ValueError(f"unknown coupon kind {coupon['kind']!r}")
    return max(0, cents - off)
