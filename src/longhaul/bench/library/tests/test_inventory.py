import pytest
from shop.inventory import Inventory, OutOfStock


def test_remove_and_out_of_stock():
    inv = Inventory({"a": 2})
    with pytest.raises(OutOfStock):
        inv.remove("a", 3)
    inv.remove("a", 2)
    assert inv.quantity("a") == 0


def test_does_not_change_callers_dict():
    stock = {"a": 5}
    Inventory(stock).remove("a", 1)
    assert stock == {"a": 5}


def test_low_stock():
    inv = Inventory({"a": 3, "b": 1, "c": 2, "d": 9})
    assert inv.low_stock(2) == ["b", "c"]
    assert inv.low_stock(5) == ["b", "c", "a"]
