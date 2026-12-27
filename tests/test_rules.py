import pytest

from expense_tracker.rules import Rule, categorise, normalise


def rule(pattern, category="Groceries", match="word", direction="any"):
    return Rule(1, pattern, match, direction, category, 100)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("MİGROS TİC. A.Ş.", "migros tic a s"),
        ("Iğdır ışık", "igdir isik"),
        ("  Café--BERLIN_2 ", "cafe berlin 2"),
        ("***", ""),
    ],
)
def test_normalise(text, expected):
    assert normalise(text) == expected


def test_word_match_ignores_longer_words():
    assert categorise([rule("bim")], normalise("BİM A.Ş."), -100)
    assert not categorise([rule("bim")], normalise("BIMEKS"), -100)
    assert categorise([rule("bim", match="contains")], normalise("BIMEKS"), -100)


def test_direction():
    salary = rule("salary", direction="in")
    assert categorise([salary], "salary", 100)
    assert not categorise([salary], "salary", -100)
    assert not categorise([rule("rent", direction="out")], "rent", 100)


def test_first_match_wins():
    rules = [rule("getir yemek", "Dining"), rule("getir", "Groceries")]
    found = categorise(rules, "getir yemek 123", -100)
    assert found is not None
    assert found.category == "Dining"
