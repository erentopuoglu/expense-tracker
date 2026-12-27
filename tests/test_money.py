import pytest

from expense_tracker.money import detect_decimal_mark, parse_amount


@pytest.mark.parametrize(
    ("text", "mark", "cents"),
    [
        ("1.234,56", ",", 123456),
        ("1,234.56", ".", 123456),
        ("-12,5", ",", -1250),
        ("12", ".", 1200),
        ("1.234.567,00", ",", 123456700),
        ("(45.10)", ".", -4510),
        ("45,10-", ",", -4510),
        ("\u221245.10", ".", -4510),  # typographic minus
        ("₺1.000,00", ",", 100000),
        ("250,00 TL", ",", 25000),
        ("1 234,56", ",", 123456),
        ("0.29", ".", 29),  # int(0.29 * 100) would be 28
    ],
)
def test_parse_amount(text, mark, cents):
    assert parse_amount(text, mark) == cents


@pytest.mark.parametrize("text", ["", "-", "abc", "1.2.3", "12.345", "1,23,456.00", "--5", "1e5"])
def test_unreadable_amounts_are_rejected(text):
    with pytest.raises(ValueError, match="unreadable amount"):
        parse_amount(text, ".")


@pytest.mark.parametrize(
    ("values", "mark"),
    [
        (["1.234,56"], ","),
        (["1,234.56"], "."),
        (["12,50", "7"], ","),
        (["1.234"], ","),  # three digits: a thousands separator
        (["1.234.567"], ","),
        (["100", "200"], "."),
        (["12,50", "13,75", "1.5"], ","),  # one odd cell does not flip the file
    ],
)
def test_detect_decimal_mark(values, mark):
    assert detect_decimal_mark(values) == mark
