from shop.cart import Cart
from shop.inventory import Inventory


def make_cart(tax_pct=0.0):
    return Cart(Inventory({"a": 10, "b": 5}), {"a": 1000, "b": 250}, tax_pct=tax_pct)


def test_add_accumulates():
    cart = make_cart()
    cart.add("a")
    cart.add("a")
    assert cart.lines == {"a": 2}


def test_remove_drops_empty_lines():
    cart = make_cart()
    cart.add("b")
    cart.remove("b")
    assert cart.lines == {}


def test_total_applies_coupon_before_tax():
    cart = make_cart(tax_pct=10)
    cart.add("a", 10)
    cart.coupon = {"kind": "fixed", "value": 500}
    assert cart.total() == 9900


def test_checkout():
    cart = make_cart()
    cart.add("a", 2)
    assert cart.checkout() == "$20.00"
    assert cart.inventory.quantity("a") == 8
