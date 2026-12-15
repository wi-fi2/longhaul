"""Stock levels per SKU."""


class OutOfStock(Exception):
    pass


class Inventory:
    def __init__(self, stock: dict[str, int] | None = None):
        self._stock = dict(stock or {})

    def quantity(self, sku: str) -> int:
        return self._stock.get(sku, 0)

    def add(self, sku: str, qty: int) -> None:
        if qty <= 0:
            raise ValueError("qty must be positive")
        self._stock[sku] = self.quantity(sku) + qty

    def remove(self, sku: str, qty: int) -> None:
        if qty <= 0:
            raise ValueError("qty must be positive")
        have = self.quantity(sku)
        if qty > have:
            raise OutOfStock(f"{sku}: want {qty}, have {have}")
        if qty == have:
            del self._stock[sku]
        else:
            self._stock[sku] = have - qty

    def low_stock(self, threshold: int) -> list[str]:
        """SKUs with a quantity at or below `threshold`, lowest quantity first, ties by SKU."""
        items = [(qty, sku) for sku, qty in self._stock.items() if qty <= threshold]
        return [sku for qty, sku in sorted(items)]
