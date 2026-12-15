from shop.textutil import csv_field, normalize_ws, slugify, truncate


def test_slugify():
    assert slugify("Hello, World!") == "hello-world"


def test_truncate():
    assert truncate("abcde", 5) == "abcde"
    assert truncate("abcdefghij", 6) == "abc..."


def test_normalize_ws():
    assert normalize_ws("  a \t b\n") == "a b"


def test_csv_field():
    assert csv_field("plain") == "plain"
    assert csv_field("a,b") == '"a,b"'
    assert csv_field('say "hi"') == '"say ""hi"""'
