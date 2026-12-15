from shop.report import headline, order_filename, order_row

ORDER = {"id": 7, "customer": "Zoë Smith", "items": {"a": 2, "b": 1}, "total_cents": 1250, "delivery_s": 5400}


def test_filename_more():
    assert order_filename("Al", 1234567) == "al-1234567.csv"
    assert order_filename("Bo", 0) == "bo-000000.csv"


def test_row_more():
    row = order_row({**ORDER, "customer": 'Jo "JJ" Li', "items": {"x": 4}, "total_cents": 99, "delivery_s": 60})
    assert row == '7,"Jo ""JJ"" Li",4,$0.99,1m'


def test_headline_more():
    assert headline({**ORDER, "items": {"a": 1}}) == "#7 Zoë Smith: 1 item"
    assert headline({**ORDER, "customer": "A very long customer name indeed"}, width=20) == "#7 A very long cu..."
