import pytest
from shop.inventory import Inventory, OutOfStock


def test_remove_last_unit():
    inv = Inventory({"x": 1})
    inv.remove("x", 1)
    assert inv.quantity("x") == 0
    with pytest.raises(OutOfStock):
        inv.remove("x", 1)


def test_add_does_not_alias():
    stock = {"a": 1}
    inv = Inventory(stock)
    inv.add("b", 4)
    assert stock == {"a": 1}
    assert inv.quantity("b") == 4


def test_low_stock_ties_and_bounds():
    inv = Inventory({"b": 5, "a": 5, "c": 6})
    assert inv.low_stock(5) == ["a", "b"]
    assert inv.low_stock(4) == []
    assert inv.low_stock(6) == ["a", "b", "c"]


def test_rejects_non_positive():
    with pytest.raises(ValueError):
        Inventory().add("a", 0)
