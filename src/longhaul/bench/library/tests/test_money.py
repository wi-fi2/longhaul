from shop.money import format_cents, percent_of, split_evenly, to_cents


def test_to_cents():
    assert to_cents("12.34") == 1234
    assert to_cents("1,234.50") == 123450


def test_format_cents():
    assert format_cents(123456) == "$1,234.56"
    assert format_cents(505) == "$5.05"


def test_percent_of_rounds_half_up():
    assert percent_of(1000, 10) == 100
    assert percent_of(5, 10) == 1


def test_split_evenly():
    assert split_evenly(10, 3) == [4, 3, 3]
