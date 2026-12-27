"""Rule-based categorisation.

Rules compare normalised text, so "MİGROS", "Migros" and "migros" are the same word.
There are no regular expressions on purpose: patterns come from the user, and plain
substring checks cannot be made to backtrack forever.
"""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

Match = Literal["word", "contains"]
Direction = Literal["any", "in", "out"]

INCOME = "Income"
TRANSFERS = "Transfers"
UNCATEGORISED = "Uncategorised"

CATEGORIES: tuple[str, ...] = (
    "Groceries",
    "Dining",
    "Transport",
    "Housing",
    "Bills",
    "Shopping",
    "Health",
    "Education",
    "Entertainment",
    "Cash & fees",
    INCOME,
    TRANSFERS,
    UNCATEGORISED,
)


@dataclass(frozen=True, slots=True)
class Rule:
    id: int
    pattern: str
    match: Match
    direction: Direction
    category: str
    priority: int


def normalise(text: str) -> str:
    """Lower-case, drop diacritics and reduce punctuation to single spaces."""
    decomposed = unicodedata.normalize("NFKD", text).casefold().replace("ı", "i")
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.sub(r"[\W_]+", " ", plain).strip()


def matches(rule: Rule, text: str, amount_cents: int) -> bool:
    """`text` must already be normalised."""
    if rule.direction == "in" and amount_cents <= 0:
        return False
    if rule.direction == "out" and amount_cents >= 0:
        return False
    pattern = normalise(rule.pattern)
    if not pattern:
        return False
    if rule.match == "word":
        return f" {pattern} " in f" {text} "
    return pattern in text


def categorise(rules: Iterable[Rule], text: str, amount_cents: int) -> Rule | None:
    """First matching rule wins; `rules` must be in priority order."""
    return next((rule for rule in rules if matches(rule, text, amount_cents)), None)


# (category, direction, match, patterns). Seeded into a new database, editable afterwards.
DEFAULT_RULES: tuple[tuple[str, Direction, Match, tuple[str, ...]], ...] = (
    (INCOME, "in", "word", ("maaş", "salary", "payroll", "burs", "kyk", "scholarship")),
    ("Housing", "out", "word", ("kira", "rent", "aidat")),
    ("Groceries", "any", "word", ("migros", "bim", "a101", "şok", "carrefoursa", "lidl", "aldi")),
    ("Dining", "any", "word", ("yemeksepeti", "getir yemek", "starbucks", "restaurant", "cafe")),
    ("Dining", "any", "word", ("kahve", "lokanta", "restoran", "burger king", "mcdonalds")),
    ("Groceries", "any", "word", ("getir", "market")),
    ("Transport", "any", "word", ("istanbulkart", "uber", "bitaksi", "martı", "shell", "opet")),
    ("Transport", "any", "word", ("tcdd", "pegasus", "thy", "metro")),
    ("Bills", "any", "word", ("turkcell", "vodafone", "türk telekom", "elektrik", "doğalgaz")),
    ("Bills", "any", "word", ("iski", "igdaş", "internet", "fatura")),
    ("Shopping", "any", "word", ("trendyol", "hepsiburada", "amazon", "ikea", "teknosa", "zara")),
    ("Health", "any", "word", ("eczane", "eczanesi", "pharmacy", "hastane", "hastanesi")),
    ("Education", "any", "word", ("udemy", "coursera", "kırtasiye", "kitabevi", "üniversite")),
    ("Entertainment", "any", "word", ("netflix", "spotify", "steam", "sinema", "biletix")),
    ("Cash & fees", "out", "word", ("atm", "nakit çekim", "bsmv", "hesap işletim ücreti")),
    (TRANSFERS, "any", "word", ("havale", "eft", "fast", "virman", "transfer")),
)
