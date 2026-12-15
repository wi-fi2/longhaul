from shop.report import headline, order_filename, order_row

ORDER = {"id": 7, "customer": "Zoë Smith", "items": {"a": 2, "b": 1}, "total_cents": 1250, "delivery_s": 5400}


def test_order_filename():
    assert order_filename("Zoë Smith", 7) == "zoe-smith-000007.csv"


def test_order_row():
    assert order_row(ORDER) == "7,Zoë Smith,3,$12.50,1h30m"
    assert order_row({**ORDER, "customer": "Smith, Jo"}).startswith('7,"Smith, Jo",')


def test_headline():
    assert headline(ORDER) == "#7 Zoë Smith: 3 items"
    assert headline({**ORDER, "id": 3, "customer": "Al", "items": {}}) == "#3 Al: 0 items"
