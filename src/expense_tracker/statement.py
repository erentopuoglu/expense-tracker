"""Read bank statement CSVs without asking the user to describe the format.

Banks disagree on delimiter, encoding, decimal mark, date order and column names, and
many put account details above the real header. Format decisions are made once for the
whole file, then every row is parsed strictly: a row that does not fit is reported with
its line number, never silently guessed or dropped.
"""

import csv
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from .money import detect_decimal_mark, parse_amount
from .rules import normalise

DateOrder = Literal["dmy", "mdy"]

_DELIMITERS = (";", ",", "\t", "|")
_HEADER_SEARCH_ROWS = 40

# Normalised header names, most specific first.
_ALIASES: dict[str, tuple[str, ...]] = {
    "date": (
        "transaction date", "islem tarihi", "date", "tarih", "booking date", "posting date",
        "completed date", "started date", "valor", "value date",
    ),
    "description": (
        "description", "aciklama", "islem aciklamasi", "details", "transaction details",
        "merchant", "payee", "narrative", "memo", "name", "islem",
    ),
    "amount": ("amount", "tutar", "islem tutari", "transaction amount", "miktar"),
    "debit": ("debit", "borc", "withdrawal", "withdrawals", "paid out", "money out", "gider"),
    "credit": ("credit", "alacak", "deposit", "deposits", "paid in", "money in", "gelir"),
}  # fmt: skip


class StatementError(ValueError):
    """The file as a whole cannot be read as a statement."""


@dataclass(frozen=True, slots=True)
class StatementRow:
    line: int
    date: date
    description: str
    amount_cents: int


@dataclass(frozen=True, slots=True)
class RowError:
    line: int
    reason: str


@dataclass(slots=True)
class Statement:
    rows: list[StatementRow] = field(default_factory=list)
    errors: list[RowError] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


_Record = tuple[int, list[str]]


def decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        # Turkish banks still export Windows-1254, which is Latin-1 plus ğ, ı, ş, İ.
        return data.decode("cp1254", errors="replace")


def _header_key(cell: str) -> str:
    return normalise(re.sub(r"[(\[].*?[)\]]", "", cell))  # "Tutar (TL)" -> "tutar"


def _map_columns(cells: list[str]) -> dict[str, int] | None:
    keys = [_header_key(cell) for cell in cells]
    columns = {
        name: keys.index(alias)
        for name, aliases in _ALIASES.items()
        if (alias := next((a for a in aliases if a in keys), None)) is not None
    }
    has_amount = "amount" in columns or {"debit", "credit"} <= columns.keys()
    return columns if {"date", "description"} <= columns.keys() and has_amount else None


def _locate_table(text: str) -> tuple[dict[str, int], list[_Record]]:
    for delimiter in _DELIMITERS:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
        try:
            records = [(reader.line_num, cells) for cells in reader]
        except csv.Error as error:
            raise StatementError(f"Not a readable CSV file: {error}.") from error
        for index, (_, cells) in enumerate(records[:_HEADER_SEARCH_ROWS]):
            if columns := _map_columns(cells):
                return columns, records[index + 1 :]
    raise StatementError(
        "No header row found. The file needs a date column, a description column, "
        "and either an amount column or separate debit and credit columns."
    )


_ISO = re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[T\s].*)?", re.ASCII)
_NUMERIC = re.compile(r"(\d{1,2})([-/.])(\d{1,2})\2(\d{4}|\d{2})(?:\s.*)?", re.ASCII)


def _detect_date_order(values: list[str]) -> tuple[DateOrder, bool]:
    """Returns (order, is_certain). One day above 12 settles it for the whole file."""
    votes: Counter[DateOrder] = Counter()
    ambiguous = False
    for value in values:
        if not (match := _NUMERIC.fullmatch(value)):
            continue
        first, separator, second = int(match[1]), match[2], int(match[3])
        if first > 12 or separator == ".":  # dotted dates are always day-first
            votes["dmy"] += 1
        elif second > 12:
            votes["mdy"] += 1
        else:
            ambiguous = True
    if votes:
        return ("mdy" if votes["mdy"] > votes["dmy"] else "dmy"), True
    return "dmy", not ambiguous


def _parse_date(value: str, order: DateOrder) -> date:
    try:
        if match := _ISO.fullmatch(value):
            return date(int(match[1]), int(match[2]), int(match[3]))
        if match := _NUMERIC.fullmatch(value):
            first, second, year = int(match[1]), int(match[3]), int(match[4])
            day, month = (first, second) if order == "dmy" else (second, first)
            return date(year + 2000 if year < 100 else year, month, day)
    except ValueError:
        pass
    raise ValueError(f"unreadable date {value!r}" if value else "no date")


def parse_statement(
    data: bytes, *, date_order: DateOrder | None = None, invert: bool = False
) -> Statement:
    """Parse a statement. Money out is negative; `invert` flips card statements that
    list purchases as positive numbers."""
    columns, records = _locate_table(decode(data))
    records = [(line, cells) for line, cells in records if any(c.strip() for c in cells)]

    def cell(cells: list[str], name: str) -> str:
        index = columns.get(name)
        return cells[index].strip() if index is not None and index < len(cells) else ""

    statement = Statement()
    if date_order is None:
        date_order, certain = _detect_date_order([cell(cells, "date") for _, cells in records])
        if not certain:
            statement.warnings.append(
                "Dates like 03/04 could be day-first or month-first. Read as day-first; "
                "change the date order if that is wrong."
            )
    decimal_mark = detect_decimal_mark(
        cell(cells, name) for _, cells in records for name in ("amount", "debit", "credit")
    )

    def amount(cells: list[str]) -> int:
        if "amount" in columns:
            if not (text := cell(cells, "amount")):
                raise ValueError("no amount")
            return parse_amount(text, decimal_mark)
        debit, credit = (
            abs(parse_amount(text, decimal_mark)) if (text := cell(cells, name)) else 0
            for name in ("debit", "credit")
        )
        if debit and credit:
            raise ValueError("both debit and credit are filled in")
        return credit - debit

    for line, cells in records:
        try:
            when = _parse_date(cell(cells, "date"), date_order)
            cents = amount(cells)
            description = " ".join(cell(cells, "description").split())
            if not description:
                raise ValueError("no description")
            if cents == 0:
                raise ValueError("amount is zero")
        except ValueError as error:
            statement.errors.append(RowError(line, str(error)))
            continue
        statement.rows.append(StatementRow(line, when, description, -cents if invert else cents))
    return statement
