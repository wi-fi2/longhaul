"""Text helpers for file names, headlines and CSV output."""

import re
import unicodedata


def slugify(text: str) -> str:
    """'Hello, World!' -> 'hello-world'. Accents are dropped; other runs of symbols become one dash."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-")
    return text.lower()


def truncate(text: str, width: int, suffix: str = "...") -> str:
    """Cut text to at most `width` characters, suffix included."""
    if len(text) <= width:
        return text
    return text[: max(0, width - len(suffix))] + suffix


def normalize_ws(text: str) -> str:
    """Collapse runs of whitespace to single spaces and trim the ends."""
    return " ".join(text.split())


def csv_field(value: str) -> str:
    """Quote a CSV field that holds a comma, a quote or a newline; double the quotes inside."""
    if any(c in value for c in ',"\n'):
        return '"' + value.replace('"', '""') + '"'
    return value
