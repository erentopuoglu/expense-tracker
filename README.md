# expense-tracker

[![CI](https://github.com/erentopuoglu/expense-tracker/actions/workflows/ci.yml/badge.svg)](https://github.com/erentopuoglu/expense-tracker/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

Import the CSV your bank lets you download, have every transaction categorised by
rules you control, and see where each month's money went. It runs on your own computer:
FastAPI and SQLite behind a small frontend, with no account and no cloud service.

![Monthly overview with a bar chart, category totals and the transaction list](docs/screenshot.png)

The screenshot shows the bundled sample statement. All of its transactions are invented.

## Features

- **Reads statements as banks export them.** Delimiter, encoding (UTF-8, UTF-16,
  Windows-1254), decimal commas, date order and English or Turkish column names are
  detected. Account details above the header row are skipped.
- **Preview before saving.** See what would be added, what is already there, and which
  lines cannot be read, with line numbers and reasons.
- **Safe to import twice.** Overlapping statements add only what is new, while two
  identical coffees on the same day stay two transactions.
- **Rule-based categories.** Whole-word or partial matches that ignore case and Turkish
  diacritics. Changing a rule refiles past transactions, except those you set by hand.
- **Monthly report.** Spending per month, categories compared with the month before,
  refunds netted off and transfers between your own accounts left out.
- **Search, CSV export and undo** for each imported file.
- Works on phones, by keyboard and in dark mode. The chart is also available as a table.

## Quick start

Requires Python 3.11 or newer.

```bash
git clone https://github.com/erentopuoglu/expense-tracker.git
cd expense-tracker
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
expense-tracker
```

Open <http://localhost:8000> and choose **Try with sample data**, or import your own file.

| Setting | Default | Meaning |
| --- | --- | --- |
| `--port` | `8000` | Port on localhost |
| `--db` or `EXPENSE_TRACKER_DB` | `~/.expense-tracker/expenses.db` | Database file |
| `EXPENSE_TRACKER_CURRENCY` | `TRY` | Currency code used for display |

## Statement format

The file needs a date column, a description column, and either one signed amount column
or separate debit and credit columns. For example:

```csv
Hesap Hareketleri;;;
İşlem Tarihi;Açıklama;Tutar (TL);Bakiye
01.03.2026;MİGROS TİC. A.Ş. KADIKÖY;-366,46;44.618,49
```

If your card statement lists purchases as positive numbers, tick that option in the
import dialog.

## API

Interactive documentation is at `/docs` while the app is running.

```console
$ curl -s 'localhost:8000/api/reports/categories?month=2026-11'
[{"category":"Housing","spending_cents":950000,"transactions":1,"previous_cents":950000},
 {"category":"Groceries","spending_cents":918906,"transactions":19,"previous_cents":970013}, ...]
```

| Endpoint | Purpose |
| --- | --- |
| `POST /api/imports` | Import a CSV; `dry_run=true` returns a preview |
| `GET /api/imports`, `DELETE /api/imports/{id}` | List imported files, undo one |
| `GET /api/transactions` | Filter by `month`, `category` and `q`, with paging |
| `PATCH /api/transactions/{id}` | Set a category; `null` hands it back to the rules |
| `GET`, `POST /api/rules`, `DELETE /api/rules/{id}` | Manage rules |
| `GET /api/reports/monthly`, `GET /api/reports/categories` | Reports |
| `GET /api/export.csv` | Download transactions |

## Design notes

- **Money is an integer.** Amounts are parsed straight from text into cents, so there is
  no floating-point rounding anywhere.
- **Decide per file, parse per row.** `03/04/2026` is ambiguous alone, but one `25/04/2026`
  elsewhere in the file settles it. Rows that still do not fit are reported, not guessed.
- **Fingerprints include an occurrence number.** A row is identified by date, amount,
  description and its position among identical rows. That is what separates a repeated
  purchase from a repeated import.
- **Rules are not regular expressions.** Plain matching covers merchant names and cannot
  be made to backtrack forever by a bad pattern.
- **No frontend build step.** The interface is one HTML, CSS and JavaScript file each,
  served by FastAPI. TypeScript or a framework would add a toolchain for little gain here.

### Security

There is no login, so the app only listens on `127.0.0.1`. Other websites open in your
browser could still try to reach it, so it checks the `Host` header (DNS rebinding) and
the `Origin` of every write (cross-site requests). A strict Content Security Policy and
text-only rendering keep markup in a merchant name inert, and exports neutralise cells
that a spreadsheet would run as formulas.

The database is **not encrypted**. Anyone who can read your user files can read it.

## Project structure

```
src/expense_tracker/
  statement.py   CSV detection and parsing
  money.py       text to integer cents
  rules.py       text normalisation, matching, default rules
  db.py          SQLite schema, queries, duplicate detection
  app.py         API routes and request protection
  cli.py         command line entry point
  static/        frontend, font and sample statement
scripts/         sample data generator
tests/
```

## Development

```bash
pip install -e ".[dev]"
pytest
ruff check . && ruff format --check . && mypy
```

## Limitations

- CSV only. PDF and Excel statements have to be converted first.
- One currency per database, with at most two decimals. There is no conversion.
- One user on one machine. It is not built to be hosted.
- If a bank rewords a description between exports, the row looks new and is added again.
- The category list is fixed in `rules.py`.
- Only the bundled sample and hand-written test files have been tried, not exports from
  every bank.

## Roadmap

- [ ] Manual column mapping for unrecognised headers
- [ ] Monthly budgets per category
- [ ] Custom categories
- [ ] Detection of recurring payments and subscriptions
- [ ] OFX and QIF import

## License

[MIT](LICENSE). The bundled Archivo typeface is licensed separately under the
[SIL Open Font License](src/expense_tracker/static/fonts/OFL.txt).
