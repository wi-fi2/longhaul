"""A shopping cart priced through pricing.py and stocked from inventory.py."""

from .inventory import Inventory, OutOfStock
from .money import format_cents
from .pricing import apply_coupon, line_total, with_tax


class Cart:
    def __init__(self, inventory: Inventory, prices: dict[str, int], tax_pct: float = 0.0):
        self.inventory = inventory
        self.prices = prices
        self.tax_pct = tax_pct
        self.lines: dict[str, int] = {}
        self.coupon: dict | None = None

    def add(self, sku: str, qty: int = 1) -> None:
        if sku not in self.prices:
            raise KeyError(sku)
        wanted = self.lines.get(sku, 0) + qty
        if wanted > self.inventory.quantity(sku):
            raise OutOfStock(sku)
        self.lines[sku] = wanted

    def remove(self, sku: str, qty: int = 1) -> None:
        left = self.lines.get(sku, 0) - qty
        if left > 0:
            self.lines[sku] = left
        else:
            self.lines.pop(sku, None)

    def subtotal(self) -> int:
        return sum(line_total(self.prices[sku], qty) for sku, qty in self.lines.items())

    def total(self) -> int:
        """Subtotal, then the coupon, then tax on what is left."""
        cents = self.subtotal()
        if self.coupon:
            cents = apply_coupon(cents, self.coupon)
        return with_tax(cents, self.tax_pct)

    def checkout(self) -> str:
        """Take the items out of stock, empty the cart and return the formatted total."""
        for sku, qty in self.lines.items():
            self.inventory.remove(sku, qty)
        total = self.total()
        self.lines = {}
        return format_cents(total)
