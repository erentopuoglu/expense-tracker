from datetime import date

import pytest

from expense_tracker.statement import StatementError, parse_statement


def parse(text, **options):
    return parse_statement(text.encode(), **options)


def test_turkish_export_with_preamble():
    result = parse(
        "Hesap Hareketleri;;;\nIBAN;TR00;;\n\n"
        "İşlem Tarihi;Açıklama;Tutar (TL);Bakiye\n"
        "05.03.2026;MİGROS   KADIKÖY;-1.250,75;3.000,00\n"
    )
    (row,) = result.rows
    assert (row.date, row.description, row.amount_cents) == (
        date(2026, 3, 5),
        "MİGROS KADIKÖY",
        -125075,
    )
    assert row.line == 5
    assert not result.errors
    assert not result.warnings


def test_debit_and_credit_columns():
    result = parse(
        "Date,Description,Debit,Credit\n"
        "2026-03-01,Rent,950.00,\n"
        "2026-03-02,Salary,,2000.00\n"
        "2026-03-03,Broken,1.00,1.00\n"
    )
    assert [r.amount_cents for r in result.rows] == [-95000, 200000]
    assert [(e.line, e.reason) for e in result.errors] == [
        (4, "both debit and credit are filled in")
    ]


def test_windows_1254_encoding():
    data = "Tarih;Açıklama;Tutar\n01.02.2026;ŞOK MARKET ığ;-10,00\n".encode("cp1254")
    assert parse_statement(data).rows[0].description == "ŞOK MARKET ığ"


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16"])
def test_byte_order_marks(encoding):
    data = "Date,Description,Amount\n2026-01-01,Şok,-1.00\n".encode(encoding)
    assert parse_statement(data).rows[0].description == "Şok"


@pytest.mark.parametrize(
    ("dates", "expected", "warned"),
    [
        (["03/04/2026", "25/04/2026"], date(2026, 4, 3), False),
        (["03/04/2026", "04/25/2026"], date(2026, 3, 4), False),
        (["03/04/2026"], date(2026, 4, 3), True),
        (["03.04.2026"], date(2026, 4, 3), False),
        (["2026-04-03T10:15:00"], date(2026, 4, 3), False),
        (["03-04-26 10:15"], date(2026, 4, 3), True),
    ],
)
def test_date_order(dates, expected, warned):
    result = parse("Date,Description,Amount\n" + "".join(f"{d},x,-1.00\n" for d in dates))
    assert result.rows[0].date == expected
    assert bool(result.warnings) is warned


def test_date_order_can_be_forced():
    text = "Date,Description,Amount\n03/04/2026,x,-1.00\n"
    result = parse(text, date_order="mdy")
    assert result.rows[0].date == date(2026, 3, 4)
    assert not result.warnings


def test_bad_rows_are_reported_with_line_numbers():
    result = parse(
        "Date,Description,Amount\n"
        "2026-02-30,Impossible date,-1.00\n"
        "\n"
        "2026-02-01,,-1.00\n"
        "2026-02-01,No amount,\n"
        "2026-02-01,Good,-1.00\n"
        "Total,,-1.00\n"
    )
    assert len(result.rows) == 1
    assert [e.line for e in result.errors] == [2, 4, 5, 7]


def test_quoted_delimiters_and_invert():
    result = parse('Date,Description,Amount\n2026-01-01,"Cafe, Berlin",4.50\n', invert=True)
    assert result.rows[0].description == "Cafe, Berlin"
    assert result.rows[0].amount_cents == -450


@pytest.mark.parametrize("text", ["", "hello", "Date,Amount\n2026-01-01,5\n", "\x00\x01\x02"])
def test_files_without_a_usable_header(text):
    with pytest.raises(StatementError):
        parse(text)
