"""SQLite storage. All SQL lives here, and every value is a bound parameter."""

import hashlib
import sqlite3
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .rules import (
    DEFAULT_RULES,
    INCOME,
    TRANSFERS,
    UNCATEGORISED,
    Direction,
    Match,
    Rule,
    categorise,
    normalise,
)
from .statement import StatementRow

DEFAULT_PRIORITY = 100
USER_PRIORITY = 50  # user rules run before the built-in ones

_SCHEMA = """
CREATE TABLE IF NOT EXISTS imports (
    id INTEGER PRIMARY KEY,
    filename TEXT NOT NULL,
    imported_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rules (
    id INTEGER PRIMARY KEY,
    pattern TEXT NOT NULL,
    match TEXT NOT NULL CHECK (match IN ('word', 'contains')),
    direction TEXT NOT NULL CHECK (direction IN ('any', 'in', 'out')),
    category TEXT NOT NULL,
    priority INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY,
    import_id INTEGER NOT NULL REFERENCES imports(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    description TEXT NOT NULL,
    search_text TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents <> 0),
    category TEXT NOT NULL,
    is_manual INTEGER NOT NULL DEFAULT 0,
    fingerprint TEXT NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS transactions_by_date ON transactions(date);
CREATE INDEX IF NOT EXISTS transactions_by_import ON transactions(import_id);
"""

# A refund in "Groceries" lowers grocery spending instead of counting as income, and
# transfers between accounts are neither. Uncategorised money in is treated as income.
_IS_INCOME = "(category = :income OR (category = :uncategorised AND amount_cents > 0))"
_IS_SPENDING = f"(category <> :transfers AND NOT {_IS_INCOME})"
_KINDS = {"income": INCOME, "transfers": TRANSFERS, "uncategorised": UNCATEGORISED}


@dataclass(frozen=True, slots=True)
class ImportOutcome:
    import_id: int | None
    added: int
    duplicates: int


def connect(path: Path) -> sqlite3.Connection:
    # One connection per request; FastAPI may open and close it on different threads.
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def initialise(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        is_new = not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'rules'").fetchone()
        conn.executescript(_SCHEMA)
        if is_new:
            with conn:
                conn.executemany(
                    "INSERT INTO rules (pattern, match, direction, category, priority)"
                    " VALUES (?, ?, ?, ?, ?)",
                    [
                        (pattern, match, direction, category, DEFAULT_PRIORITY)
                        for category, direction, match, patterns in DEFAULT_RULES
                        for pattern in patterns
                    ],
                )
    finally:
        conn.close()


# --- importing ---------------------------------------------------------------------------


def fingerprints(rows: Iterable[StatementRow]) -> list[str]:
    """Identify each row by content plus its occurrence number within the file.

    Two identical coffees on one day are two real transactions (occurrence 0 and 1), while
    the same statement imported twice yields the same fingerprints and adds nothing.
    """
    seen: Counter[tuple[str, int, str]] = Counter()
    result = []
    for row in rows:
        key = (row.date.isoformat(), row.amount_cents, normalise(row.description))
        raw = "\x1f".join(map(str, (*key, seen[key])))
        seen[key] += 1
        result.append(hashlib.sha256(raw.encode()).hexdigest())
    return result


def existing_fingerprints(conn: sqlite3.Connection, prints: Sequence[str]) -> set[str]:
    found: set[str] = set()
    for value in prints:
        if conn.execute("SELECT 1 FROM transactions WHERE fingerprint = ?", (value,)).fetchone():
            found.add(value)
    return found


def add_statement(
    conn: sqlite3.Connection, filename: str, rows: Sequence[StatementRow]
) -> ImportOutcome:
    """Store new rows atomically and skip the ones already present."""
    rules = list_rules(conn)
    added = 0
    with conn:
        import_id = conn.execute(
            "INSERT INTO imports (filename, imported_at) VALUES (?, ?)",
            (filename, datetime.now(UTC).isoformat(timespec="seconds")),
        ).lastrowid
        for row, fingerprint in zip(rows, fingerprints(rows), strict=True):
            text = normalise(row.description)
            rule = categorise(rules, text, row.amount_cents)
            added += conn.execute(
                "INSERT INTO transactions"
                " (import_id, date, description, search_text, amount_cents, category, fingerprint)"
                " VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (fingerprint) DO NOTHING",
                (
                    import_id,
                    row.date.isoformat(),
                    row.description,
                    text,
                    row.amount_cents,
                    rule.category if rule else UNCATEGORISED,
                    fingerprint,
                ),
            ).rowcount
        if not added:
            conn.execute("DELETE FROM imports WHERE id = ?", (import_id,))
    return ImportOutcome(import_id if added else None, added, len(rows) - added)


def list_imports(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT i.id, i.filename, i.imported_at, COUNT(t.id) AS transactions"
        " FROM imports i LEFT JOIN transactions t ON t.import_id = i.id"
        " GROUP BY i.id ORDER BY i.id DESC"
    )
    return [dict(row) for row in rows]


def delete_import(conn: sqlite3.Connection, import_id: int) -> bool:
    with conn:
        return conn.execute("DELETE FROM imports WHERE id = ?", (import_id,)).rowcount > 0


# --- rules -------------------------------------------------------------------------------


def list_rules(conn: sqlite3.Connection) -> list[Rule]:
    rows = conn.execute(
        "SELECT id, pattern, match, direction, category, priority FROM rules ORDER BY priority, id"
    )
    return [Rule(**dict(row)) for row in rows]


def add_rule(
    conn: sqlite3.Connection, pattern: str, match: Match, direction: Direction, category: str
) -> tuple[int, int]:
    """Returns (rule id, number of transactions recategorised)."""
    with conn:
        rule_id = conn.execute(
            "INSERT INTO rules (pattern, match, direction, category, priority)"
            " VALUES (?, ?, ?, ?, ?)",
            (pattern, match, direction, category, USER_PRIORITY),
        ).lastrowid
        assert rule_id is not None  # noqa: S101 - narrows the type; INSERT always sets it
        return rule_id, _apply_rules(conn)


def delete_rule(conn: sqlite3.Connection, rule_id: int) -> int | None:
    """Returns the number of transactions recategorised, or None if there is no such rule."""
    with conn:
        if not conn.execute("DELETE FROM rules WHERE id = ?", (rule_id,)).rowcount:
            return None
        return _apply_rules(conn)


def _apply_rules(conn: sqlite3.Connection) -> int:
    """Recategorise everything the user has not categorised by hand."""
    rules = list_rules(conn)
    changes = []
    for row in conn.execute(
        "SELECT id, search_text, amount_cents, category FROM transactions WHERE is_manual = 0"
    ):
        rule = categorise(rules, row["search_text"], row["amount_cents"])
        category = rule.category if rule else UNCATEGORISED
        if category != row["category"]:
            changes.append((category, row["id"]))
    conn.executemany("UPDATE transactions SET category = ? WHERE id = ?", changes)
    return len(changes)


# --- transactions ------------------------------------------------------------------------

_TRANSACTION_COLUMNS = "id, date, description, amount_cents, category, is_manual"


def _transaction(row: sqlite3.Row) -> dict[str, Any]:
    return {**dict(row), "is_manual": bool(row["is_manual"])}


def list_transactions(
    conn: sqlite3.Connection,
    *,
    month: str | None = None,
    category: str | None = None,
    query: str = "",
    limit: int = -1,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """Returns (page of transactions, total number of matches)."""
    where = (
        " FROM transactions WHERE (:month IS NULL OR substr(date, 1, 7) = :month)"
        " AND (:category IS NULL OR category = :category)"
        " AND instr(search_text, :query) > 0"
    )
    params = {
        "month": month,
        "category": category,
        "query": normalise(query),
        "limit": limit,
        "offset": offset,
    }
    if not params["query"]:
        where = where.replace(" AND instr(search_text, :query) > 0", "")
    total = conn.execute(f"SELECT COUNT(*){where}", params).fetchone()[0]
    rows = conn.execute(
        f"SELECT {_TRANSACTION_COLUMNS}{where} ORDER BY date DESC, id LIMIT :limit OFFSET :offset",
        params,
    )
    return [_transaction(row) for row in rows], total


def set_category(
    conn: sqlite3.Connection, transaction_id: int, category: str | None
) -> dict[str, Any] | None:
    """Pin a category by hand, or pass None to hand the transaction back to the rules."""
    with conn:
        conn.execute(
            "UPDATE transactions SET category = coalesce(?, category), is_manual = ? WHERE id = ?",
            (category, category is not None, transaction_id),
        )
        if category is None:
            _apply_rules(conn)
    row = conn.execute(
        f"SELECT {_TRANSACTION_COLUMNS} FROM transactions WHERE id = ?",  # noqa: S608
        (transaction_id,),
    ).fetchone()
    return _transaction(row) if row else None


# --- reports -----------------------------------------------------------------------------


def monthly_totals(conn: sqlite3.Connection) -> dict[str, tuple[int, int]]:
    """Map each month with data to (spending, income), both normally positive."""
    rows = conn.execute(
        "SELECT substr(date, 1, 7) AS month,"  # noqa: S608
        f" -SUM(CASE WHEN {_IS_SPENDING} THEN amount_cents ELSE 0 END) AS spending,"
        f" SUM(CASE WHEN {_IS_INCOME} THEN amount_cents ELSE 0 END) AS income"
        " FROM transactions GROUP BY month ORDER BY month",
        _KINDS,
    )
    return {row["month"]: (row["spending"], row["income"]) for row in rows}


def category_totals(conn: sqlite3.Connection, month: str) -> dict[str, tuple[int, int]]:
    """Map each spending category to (net spending, number of transactions)."""
    rows = conn.execute(
        "SELECT category, -SUM(amount_cents) AS spending, COUNT(*) AS n"  # noqa: S608
        f" FROM transactions WHERE substr(date, 1, 7) = :month AND {_IS_SPENDING}"
        " GROUP BY category ORDER BY spending DESC, category",
        {**_KINDS, "month": month},
    )
    return {row["category"]: (row["spending"], row["n"]) for row in rows}
