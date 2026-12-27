from pathlib import Path

import pytest

import expense_tracker
from expense_tracker.app import MAX_UPLOAD_BYTES

HEADER = "Date,Description,Amount\n"
MARCH = (
    HEADER + "2026-03-01,Salary,3000.00\n"
    "2026-03-02,Migros,-100.10\n"
    "2026-03-03,Migros refund,20.00\n"
    "2026-03-04,Transfer to savings,-500.00\n"
    "2026-03-05,Mystery shop,-7.00\n"
)


def transactions(client, **params):
    return client.get("/api/transactions", params=params).json()["items"]


# --- importing


def test_import_categorises_and_reports(client, upload):
    assert upload(MARCH)["added"] == 5
    found = {t["description"]: t["category"] for t in transactions(client)}
    assert found == {
        "Salary": "Income",
        "Migros": "Groceries",
        "Migros refund": "Groceries",
        "Transfer to savings": "Transfers",
        "Mystery shop": "Uncategorised",
    }


def test_importing_twice_adds_nothing(client, upload):
    upload(MARCH)
    again = upload(MARCH)
    assert (again["added"], again["duplicates"], again["import_id"]) == (0, 5, None)
    assert len(client.get("/api/imports").json()) == 1


def test_identical_purchases_are_kept_and_overlaps_are_not(client, upload):
    coffee = "2026-03-01,Coffee,-3.00\n"
    assert upload(HEADER + coffee)["added"] == 1
    overlap = upload(HEADER + coffee * 2)  # a later export shows a second coffee that day
    assert (overlap["added"], overlap["duplicates"]) == (1, 1)
    assert len(transactions(client)) == 2


def test_dry_run_stores_nothing(client, upload):
    upload(HEADER + "2026-03-02,Migros,-100.10\n")
    preview = upload(MARCH, dry_run=True)
    assert (preview["added"], preview["duplicates"]) == (4, 1)
    assert preview["preview"][1]["category"] == "Groceries"
    assert len(transactions(client)) == 1


def test_undo_import(client, upload):
    import_id = upload(MARCH)["import_id"]
    assert client.delete(f"/api/imports/{import_id}").status_code == 204
    assert transactions(client) == []
    assert client.delete(f"/api/imports/{import_id}").status_code == 404
    assert upload(MARCH)["added"] == 5


def test_unusable_and_oversized_files(client, upload):
    assert "header" in upload("nope", status=422)["detail"]
    upload("x" * (MAX_UPLOAD_BYTES + 1), status=413)
    upload("x" * (MAX_UPLOAD_BYTES + 50_000), status=413)


def test_bundled_sample_imports_cleanly(client, upload):
    sample = Path(expense_tracker.__file__).parent / "static" / "sample-statement.csv"
    result = upload(sample.read_text(encoding="utf-8"))
    assert result["added"] > 200
    assert result["errors"] == []
    assert len(client.get("/api/reports/monthly").json()) == 9


# --- reports


def test_refunds_and_transfers_in_reports(client, upload):
    upload(MARCH)
    assert client.get("/api/reports/monthly").json() == [
        {
            "month": "2026-03",
            "spending_cents": 8710,  # 100.10 - 20.00 refund + 7.00
            "income_cents": 300000,
            "net_cents": 291290,
        }
    ]
    rows = client.get("/api/reports/categories", params={"month": "2026-03"}).json()
    assert [(r["category"], r["spending_cents"]) for r in rows] == [
        ("Groceries", 8010),
        ("Uncategorised", 700),
    ]


def test_months_without_data_are_zero_across_a_year_boundary(client, upload):
    upload(HEADER + "2025-11-30,Migros,-1.00\n2026-01-01,Migros,-3.00\n")
    rows = client.get("/api/reports/monthly").json()
    assert [(r["month"], r["spending_cents"]) for r in rows] == [
        ("2025-11", 100),
        ("2025-12", 0),
        ("2026-01", 300),
    ]
    (row,) = client.get("/api/reports/categories", params={"month": "2026-01"}).json()
    assert row["previous_cents"] == 0
    assert len(client.get("/api/reports/monthly", params={"months": 2}).json()) == 2


def test_empty_database(client):
    assert client.get("/api/reports/monthly").json() == []
    assert client.get("/api/reports/categories", params={"month": "2026-13"}).status_code == 422


# --- rules and manual categories


def test_new_rule_recategorises_but_respects_manual_choices(client, upload):
    upload(HEADER + "2026-03-05,Mystery shop,-7.00\n2026-03-06,Mystery shop,-8.00\n")
    pinned = transactions(client)[0]["id"]
    client.patch(f"/api/transactions/{pinned}", json={"category": "Health"})

    created = client.post("/api/rules", json={"pattern": "mystery", "category": "Shopping"})
    assert created.status_code == 201
    assert created.json()["recategorised"] == 1
    assert {t["category"] for t in transactions(client)} == {"Health", "Shopping"}

    reset = client.patch(f"/api/transactions/{pinned}", json={"category": None}).json()
    assert (reset["category"], reset["is_manual"]) == ("Shopping", False)

    removed = client.delete(f"/api/rules/{created.json()['id']}").json()
    assert removed["recategorised"] == 2


def test_user_rules_run_before_defaults(client, upload):
    client.post("/api/rules", json={"pattern": "migros cafe", "category": "Dining"})
    upload(HEADER + "2026-03-02,Migros Cafe,-5.00\n")
    assert transactions(client)[0]["category"] == "Dining"


@pytest.mark.parametrize(
    "body",
    [
        {"pattern": "x", "category": "Nope"},
        {"pattern": "***", "category": "Health"},
        {"pattern": "", "category": "Health"},
        {"pattern": "x", "category": "Health", "match": "regex"},
    ],
)
def test_invalid_rules(client, body):
    assert client.post("/api/rules", json=body).status_code == 422


def test_missing_records(client):
    assert client.delete("/api/rules/9999").status_code == 404
    assert client.patch("/api/transactions/1", json={"category": "Health"}).status_code == 404


# --- browsing and export


def test_filters_and_paging(client, upload):
    upload(MARCH + "2026-04-01,MİGROS,-1.00\n")
    assert len(transactions(client, month="2026-03")) == 5
    assert len(transactions(client, category="Groceries")) == 3
    assert len(transactions(client, q="mİgros", month="2026-03")) == 2
    assert transactions(client, q="' OR 1=1 --") == []
    page = client.get("/api/transactions", params={"limit": 2, "offset": 4}).json()
    assert (len(page["items"]), page["total"]) == (2, 6)


def test_export_neutralises_formulas(client, upload):
    upload(HEADER + '2026-03-01,"=HYPERLINK(""http://x"")",-0.05\n')
    body = client.get("/api/export.csv").content.decode("utf-8-sig")
    assert body.splitlines()[1] == ('2026-03-01,"\'=HYPERLINK(""http://x"")",-0.05,Uncategorised')


# --- browser-facing protection


def test_cross_origin_writes_are_blocked(client):
    body = {"pattern": "x", "category": "Health"}
    evil = client.post("/api/rules", json=body, headers={"Origin": "https://evil.example"})
    assert evil.status_code == 403
    assert client.post("/api/rules", json=body, headers={"Origin": "null"}).status_code == 403
    same = client.post("/api/rules", json=body, headers={"Origin": "http://localhost"})
    assert same.status_code == 201


def test_unknown_hosts_are_rejected(client):
    assert client.get("/api/rules", headers={"Host": "evil.example"}).status_code == 400


def test_index_has_security_headers(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"
