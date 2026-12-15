import pytest
from shop.money import format_cents, percent_of, split_evenly, to_cents


def test_to_cents_more():
    assert to_cents("2,000") == 200000
    assert to_cents("-0.5") == -50
    assert to_cents(" 7 ") == 700
    assert to_cents("0.125") == 13


def test_format_cents_more():
    assert format_cents(-7) == "-$0.07"
    assert format_cents(100001) == "$1,000.01"
    assert format_cents(0) == "$0.00"


def test_percent_of_more():
    assert percent_of(1999, 8.25) == 165
    assert percent_of(15, 10) == 2
    assert percent_of(14, 10) == 1


def test_split_more():
    assert split_evenly(8, 4) == [2, 2, 2, 2]
    assert sum(split_evenly(101, 4)) == 101
    assert split_evenly(1, 3) == [1, 0, 0]
    with pytest.raises(ValueError):
        split_evenly(5, 0)
