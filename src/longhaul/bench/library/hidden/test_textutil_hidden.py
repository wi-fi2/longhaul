from shop.textutil import csv_field, slugify, truncate


def test_slugify_more():
    assert slugify("  --Zoë  Smith-- ") == "zoe-smith"
    assert slugify("Crème brûlée #2") == "creme-brulee-2"


def test_truncate_more():
    assert truncate("abc", 3) == "abc"
    assert truncate("", 0) == ""
    assert len(truncate("x" * 50, 10)) == 10
    assert truncate("hello world", 8) == "hello..."


def test_csv_field_more():
    assert csv_field('"') == '""""'
    assert csv_field('5" pipe') == '"5"" pipe"'
    assert csv_field("two\nlines") == '"two\nlines"'
