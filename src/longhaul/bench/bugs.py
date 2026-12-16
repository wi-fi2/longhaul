"""The bug catalogue. Each bug turns one exact snippet of a correct library file into a broken one.

`symptom` is what the issue tells the agent. Every bug makes at least one visible and one hidden
test fail (tests/test_bench.py checks this), and no two chosen bugs share a file.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Bug:
    id: str
    file: str
    good: str
    bad: str
    symptom: str


BUGS: list[Bug] = [
    Bug(
        "money.to_cents_comma",
        "shop/money.py",
        'amount.strip().replace(",", "")',
        "amount.strip()",
        "Importing a price list fails: to_cents('1,234.50') raises instead of returning 123450.",
    ),
    Bug(
        "money.format_pad",
        "shop/money.py",
        "{cents % 100:02d}",
        "{cents % 100}",
        "Receipts show $5.5 for five dollars and five cents.",
    ),
    Bug(
        "money.percent_round",
        "shop/money.py",
        'return int(exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP))',
        "return int(exact)",
        "Percentages are rounded down: 10% of 5 cents comes out as 0 cents, not 1.",
    ),
    Bug(
        "money.split_extra",
        "shop/money.py",
        "if i < extra",
        "if i <= extra",
        "split_evenly(10, 3) gives shares that do not add up to the total.",
    ),
    Bug(
        "textutil.slug_strip",
        "shop/textutil.py",
        '.strip("-")',
        "",
        "Slugs keep stray dashes at the ends: 'Hello, World!' becomes 'hello-world-'.",
    ),
    Bug(
        "textutil.truncate_boundary",
        "shop/textutil.py",
        "if len(text) <= width:",
        "if len(text) < width:",
        "truncate() cuts text that already fits exactly in the width.",
    ),
    Bug(
        "textutil.truncate_suffix",
        "shop/textutil.py",
        "text[: max(0, width - len(suffix))]",
        "text[:width]",
        "truncate() returns strings longer than the width it was given.",
    ),
    Bug(
        "textutil.csv_quotes",
        "shop/textutil.py",
        """value.replace('"', '""')""",
        "value",
        "CSV fields containing quotes are not escaped, so spreadsheets split them wrongly.",
    ),
    Bug(
        "textutil.csv_trigger",
        "shop/textutil.py",
        """',"\\n'""",
        """',\\n'""",
        "A CSV field with a double quote in it is written without quoting.",
    ),
    Bug("durations.hour", "shop/durations.py", '"h": 3600', '"h": 360', "parse_duration('2h') returns 720 seconds."),
    Bug(
        "durations.zero_units",
        "shop/durations.py",
        "        if count:\n",
        "        if count or parts:\n",
        "format_duration(3630) gives '1h0m30s' instead of '1h30s'.",
    ),
    Bug(
        "durations.trailing",
        "shop/durations.py",
        '    if pos != len(text):\n        raise ValueError(f"bad duration: {text!r}")\n    return total',
        "    return total",
        "parse_duration('5m junk') returns 300 instead of rejecting the input.",
    ),
    Bug(
        "durations.repeat_unit",
        "shop/durations.py",
        '"dhms".index(unit) <= "dhms"',
        '"dhms".index(unit) < "dhms"',
        "parse_duration('1h1h') is accepted instead of raising ValueError.",
    ),
    Bug(
        "inventory.alias",
        "shop/inventory.py",
        "self._stock = dict(stock or {})",
        "self._stock = stock if stock is not None else {}",
        "Creating an Inventory from a dict and then removing stock changes the caller's dict.",
    ),
    Bug(
        "inventory.last_unit",
        "shop/inventory.py",
        "if qty > have:",
        "if qty >= have:",
        "The last unit of a SKU can never be removed: remove('a', 2) with 2 in stock raises OutOfStock.",
    ),
    Bug(
        "inventory.low_threshold",
        "shop/inventory.py",
        "if qty <= threshold]",
        "if qty < threshold]",
        "low_stock(2) leaves out SKUs that have exactly 2 left.",
    ),
    Bug(
        "inventory.low_order",
        "shop/inventory.py",
        "sorted(items)]",
        "sorted(items, reverse=True)]",
        "low_stock() lists the best-stocked SKUs first instead of the lowest.",
    ),
    Bug(
        "pricing.tier_order",
        "shop/pricing.py",
        "BULK_TIERS = [(100, 15), (50, 10), (10, 5)]",
        "BULK_TIERS = [(10, 5), (50, 10), (100, 15)]",
        "Ordering 100 units gets only a 5% bulk discount instead of 15%.",
    ),
    Bug(
        "pricing.tier_boundary",
        "shop/pricing.py",
        "if qty >= min_qty:",
        "if qty > min_qty:",
        "Buying exactly 10 units gets no bulk discount.",
    ),
    Bug(
        "pricing.coupon_floor",
        "shop/pricing.py",
        "return max(0, cents - off)",
        "return cents - off",
        "A fixed coupon larger than the order produces a negative price.",
    ),
    Bug(
        "pricing.discount_base",
        "shop/pricing.py",
        "percent_of(gross, bulk",
        "percent_of(unit_cents, bulk",
        "The bulk discount on 10 units of $10.00 is 50 cents instead of $5.00.",
    ),
    Bug(
        "cart.add_accumulate",
        "shop/cart.py",
        "wanted = self.lines.get(sku, 0) + qty",
        "wanted = qty",
        "Adding the same SKU to a cart twice keeps only the last quantity.",
    ),
    Bug(
        "cart.coupon_after_tax",
        "shop/cart.py",
        "        cents = self.subtotal()\n        if self.coupon:\n            cents = apply_coupon(cents, self.coupon)\n"
        "        return with_tax(cents, self.tax_pct)",
        "        cents = with_tax(self.subtotal(), self.tax_pct)\n        if self.coupon:\n"
        "            cents = apply_coupon(cents, self.coupon)\n        return cents",
        "Cart totals with a fixed coupon and tax are too high: tax is charged before the coupon.",
    ),
    Bug(
        "cart.checkout_zero",
        "shop/cart.py",
        "        total = self.total()\n        self.lines = {}\n",
        "        self.lines = {}\n        total = self.total()\n",
        "Cart.checkout() always returns '$0.00'.",
    ),
    Bug(
        "cart.remove_zero",
        "shop/cart.py",
        "if left > 0:",
        "if left >= 0:",
        "Removing the last unit of an item leaves an empty line with quantity 0 in the cart.",
    ),
    Bug(
        "report.pad_id",
        "shop/report.py",
        "{order_id:06d}",
        "{order_id:6d}",
        "Export file names contain spaces instead of zero-padded order numbers.",
    ),
    Bug(
        "report.units",
        "shop/report.py",
        '    units = sum(order["items"].values())\n    fields',
        '    units = len(order["items"])\n    fields',
        "CSV rows count distinct items, not units: 2 of a and 1 of b shows 2.",
    ),
    Bug(
        "report.noun", "shop/report.py", "if units == 1 else", "if units <= 1 else", "An order with no items is described as '0 item'."
    ),
    Bug(
        "report.csv_escape",
        "shop/report.py",
        '",".join(csv_field(f) for f in fields)',
        '",".join(fields)',
        "A customer name with a comma in it breaks the CSV row into extra columns.",
    ),
]

BY_ID = {bug.id: bug for bug in BUGS}
