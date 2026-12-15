"""Parse and format durations such as '1h30m'."""

import re

UNITS = {"d": 86400, "h": 3600, "m": 60, "s": 1}
_PART = re.compile(r"(\d+)([dhms])")


def parse_duration(text: str) -> int:
    """'1h30m' -> 5400 seconds. Units d, h, m, s, each at most once and in that order."""
    text = text.strip().lower()
    if not text:
        raise ValueError("empty duration")
    pos, total, seen = 0, 0, []
    for match in _PART.finditer(text):
        if match.start() != pos:
            raise ValueError(f"bad duration: {text!r}")
        unit = match.group(2)
        if seen and "dhms".index(unit) <= "dhms".index(seen[-1]):
            raise ValueError(f"units out of order: {text!r}")
        seen.append(unit)
        total += int(match.group(1)) * UNITS[unit]
        pos = match.end()
    if pos != len(text):
        raise ValueError(f"bad duration: {text!r}")
    return total


def format_duration(seconds: int) -> str:
    """5400 -> '1h30m'; 0 -> '0s'. Units with a zero count are left out."""
    if seconds < 0:
        raise ValueError("negative duration")
    if seconds == 0:
        return "0s"
    parts = []
    for unit, size in UNITS.items():
        count, seconds = divmod(seconds, size)
        if count:
            parts.append(f"{count}{unit}")
    return "".join(parts)
