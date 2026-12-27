"""Parse statement amounts into integer minor units (cents, kuruş).

Money never touches a float: "1.234,56" becomes the integer 123456.
"""

import re
from collections import Counter
from collections.abc import Iterable
from typing import Literal

DecimalMark = Literal[".", ","]

_CURRENCY = re.compile(r"(?:TRY|TL|EUR|USD|GBP|[₺€$£])", re.IGNORECASE)
_SPACES = re.compile(r"[\s'’]")


def _clean(text: str) -> tuple[str, bool]:
    """Strip currency, spaces and sign. Returns (digits and separators, is_negative)."""
    value = _SPACES.sub("", _CURRENCY.sub("", text)).replace("−", "-")
    if value.startswith("(") and value.endswith(")"):  # accounting notation
        return value[1:-1], True
    if value.endswith(("-", "+")):  # trailing sign, common in bank exports
        value = value[-1] + value[:-1]
    if value.startswith(("-", "+")):
        return value[1:], value[0] == "-"
    return value, False


def _vote(text: str) -> DecimalMark | None:
    """Which decimal mark does this one value imply, if any?"""
    value, _ = _clean(text)
    dot, comma = value.rfind("."), value.rfind(",")
    if dot < 0 and comma < 0:
        return None
    if dot >= 0 and comma >= 0:
        return "." if dot > comma else ","
    mark: DecimalMark = "." if dot >= 0 else ","
    other: DecimalMark = "," if mark == "." else "."
    # Amounts have at most two decimals, so "1.234" can only be a thousands separator.
    grouped = value.count(mark) > 1 or len(value) - value.rfind(mark) - 1 == 3
    return other if grouped else mark


def detect_decimal_mark(values: Iterable[str]) -> DecimalMark:
    """Pick one decimal mark for a whole file by majority vote."""
    votes = Counter(vote for value in values if (vote := _vote(value)))
    return "," if votes[","] > votes["."] else "."


def parse_amount(text: str, decimal_mark: DecimalMark) -> int:
    """Convert an amount to minor units. Raises ValueError instead of guessing."""
    value, negative = _clean(text)
    group = "," if decimal_mark == "." else "."
    d, g = re.escape(decimal_mark), re.escape(group)
    match = re.fullmatch(
        rf"(?P<whole>[0-9]{{1,3}}(?:{g}[0-9]{{3}})+|[0-9]+)(?:{d}(?P<frac>[0-9]{{1,2}}))?", value
    )
    if not match or len(value) > 18:
        raise ValueError(f"unreadable amount {text.strip()!r}")
    cents = int(match["whole"].replace(group, "")) * 100 + int((match["frac"] or "").ljust(2, "0"))
    return -cents if negative else cents
