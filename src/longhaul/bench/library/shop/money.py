"""Money helpers. Amounts are integer cents."""

from decimal import ROUND_HALF_UP, Decimal


def to_cents(amount: str) -> int:
    """Parse '12.34', '1,234.5' or '-0.5' into cents, rounding half up."""
    value = Decimal(amount.strip().replace(",", ""))
    return int((value * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def format_cents(cents: int) -> str:
    """Format cents as '$1,234.56'; negative amounts as '-$1.50'."""
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}${cents // 100:,}.{cents % 100:02d}"


def percent_of(cents: int, pct: float) -> int:
    """`pct` percent of an amount, rounded half up to the cent."""
    exact = Decimal(cents) * Decimal(str(pct)) / 100
    return int(exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def split_evenly(cents: int, parts: int) -> list[int]:
    """Split an amount into `parts` shares that sum to it and differ by at most a cent.

    The first shares carry the extra cents.
    """
    if parts <= 0:
        raise ValueError("parts must be positive")
    base, extra = divmod(cents, parts)
    return [base + 1 if i < extra else base for i in range(parts)]
