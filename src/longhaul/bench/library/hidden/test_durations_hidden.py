import pytest
from shop.durations import format_duration, parse_duration


def test_parse_more():
    assert parse_duration("1d1h") == 90000
    assert parse_duration(" 45S ") == 45
    assert parse_duration("1d2h3m4s") == 93784


@pytest.mark.parametrize("bad", ["", "1h30", "30s30s", "1m1h", "h", "1x", "1h 30m"])
def test_parse_rejects(bad):
    with pytest.raises(ValueError):
        parse_duration(bad)


def test_format_more():
    assert format_duration(3600) == "1h"
    assert format_duration(86401) == "1d1s"
    assert format_duration(93784) == "1d2h3m4s"
    with pytest.raises(ValueError):
        format_duration(-1)
