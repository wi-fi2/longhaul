import pytest
from shop.durations import format_duration, parse_duration


def test_parse_duration():
    assert parse_duration("1h30m") == 5400
    assert parse_duration("2h") == 7200


def test_parse_duration_rejects_bad_input():
    with pytest.raises(ValueError):
        parse_duration("5m junk")
    with pytest.raises(ValueError):
        parse_duration("1h1h")


def test_format_duration():
    assert format_duration(5400) == "1h30m"
    assert format_duration(3630) == "1h30s"
    assert format_duration(0) == "0s"
