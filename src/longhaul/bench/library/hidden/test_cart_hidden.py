import pytest
from shop.cart import Cart
from shop.inventory import Inventory, OutOfStock


def make_cart(tax_pct=0.0):
    return Cart(Inventory({"a": 10, "b": 5}), {"a": 1000, "b": 250}, tax_pct=tax_pct)


def test_add_checks_accumulated_stock():
    cart = make_cart()
    cart.add("b", 3)
    cart.add("b", 2)
    assert cart.lines == {"b": 5}
    with pytest.raises(OutOfStock):
        cart.add("b", 1)


def test_remove_more():
    cart = make_cart()
    cart.add("a", 2)
    cart.remove("a", 2)
    assert "a" not in cart.lines
    cart.add("b", 3)
    cart.remove("b")
    assert cart.lines == {"b": 2}


def test_total_more():
    cart = make_cart(tax_pct=20)
    cart.add("b", 4)
    cart.coupon = {"kind": "fixed", "value": 200}
    assert cart.total() == 960
    cart.coupon = None
    assert cart.total() == 1200


def test_checkout_more():
    cart = make_cart(tax_pct=10)
    cart.add("b", 5)
    assert cart.checkout() == "$13.75"
    assert cart.lines == {}
    assert cart.inventory.quantity("b") == 0
