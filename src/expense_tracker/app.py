"""HTTP API and static frontend."""

import csv
import io
import os
import sqlite3
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AfterValidator, BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__, db
from .rules import CATEGORIES, Direction, Match, categorise, normalise
from .statement import StatementError, parse_statement

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
STATIC = Path(__file__).parent / "static"

_CSP = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"


def _known_category(value: str) -> str:
    if value not in CATEGORIES:
        raise ValueError("unknown category")
    return value


def _has_letters(value: str) -> str:
    if not normalise(value):
        raise ValueError("pattern needs at least one letter or digit")
    return value.strip()


Category = Annotated[str, AfterValidator(_known_category)]
Month = Annotated[str, Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]


class NewRule(BaseModel):
    pattern: Annotated[str, Field(min_length=1, max_length=100), AfterValidator(_has_letters)]
    category: Category
    match: Match = "word"
    direction: Direction = "any"


class CategoryChange(BaseModel):
    category: Category | None


def _shift(month: str, delta: int) -> str:
    index = int(month[:4]) * 12 + int(month[5:]) - 1 + delta
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def _spreadsheet_safe(text: str) -> str:
    """Stop Excel from running a merchant name such as '=HYPERLINK(...)' as a formula."""
    return f"'{text}" if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def create_app(db_path: Path, *, currency: str = "TRY") -> FastAPI:
    db.initialise(db_path)
    app = FastAPI(title="Expense Tracker", version=__version__)

    @app.middleware("http")
    async def protect(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """The app has no login, so other websites must not be able to drive it.

        A page on another origin can still POST a form to localhost; checking Origin blocks
        that, and TrustedHostMiddleware below blocks DNS rebinding.
        """
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            if origin and urlsplit(origin).netloc != request.headers.get("host"):
                return JSONResponse({"detail": "Cross-origin request blocked."}, 403)
            length = request.headers.get("content-length")
            if length is None and "transfer-encoding" in request.headers:
                return JSONResponse({"detail": "Content-Length is required."}, 411)
            if int(length or 0) > MAX_UPLOAD_BYTES + 10_000:  # allow for multipart framing
                return JSONResponse({"detail": "The file is larger than 5 MB."}, 413)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path != "/docs":  # Swagger UI loads from a CDN
            response.headers["Content-Security-Policy"] = _CSP
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    def connection() -> Iterator[sqlite3.Connection]:
        conn = db.connect(db_path)
        try:
            yield conn
        finally:
            conn.close()

    Conn = Annotated[sqlite3.Connection, Depends(connection)]

    @app.get("/api/meta")
    def meta() -> dict[str, Any]:
        return {"currency": currency, "categories": CATEGORIES}

    @app.post("/api/imports")
    def import_statement(
        conn: Conn,
        file: UploadFile,
        dry_run: Annotated[bool, Form()] = False,
        invert: Annotated[bool, Form()] = False,
        date_order: Annotated[Literal["auto", "dmy", "mdy"], Form()] = "auto",
    ) -> dict[str, Any]:
        """Import a CSV. With `dry_run` nothing is stored and a preview is returned."""
        data = file.file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "The file is larger than 5 MB.")
        try:
            statement = parse_statement(
                data, date_order=None if date_order == "auto" else date_order, invert=invert
            )
        except StatementError as error:
            raise HTTPException(422, str(error)) from error

        result: dict[str, Any] = {
            "errors": [{"line": e.line, "reason": e.reason} for e in statement.errors],
            "warnings": statement.warnings,
        }
        if not dry_run:
            name = (file.filename or "statement.csv")[:200]
            outcome = db.add_statement(conn, name, statement.rows)
            return result | {
                "import_id": outcome.import_id,
                "added": outcome.added,
                "duplicates": outcome.duplicates,
            }
        prints = db.fingerprints(statement.rows)
        known = db.existing_fingerprints(conn, prints)
        rules = db.list_rules(conn)
        preview = []
        for row in statement.rows[:8]:
            rule = categorise(rules, normalise(row.description), row.amount_cents)
            preview.append(
                {
                    "date": row.date.isoformat(),
                    "description": row.description,
                    "amount_cents": row.amount_cents,
                    "category": rule.category if rule else CATEGORIES[-1],
                }
            )
        return result | {
            "added": len(prints) - len(known),
            "duplicates": len(known),
            "preview": preview,
        }

    @app.get("/api/imports")
    def imports(conn: Conn) -> list[dict[str, Any]]:
        return db.list_imports(conn)

    @app.delete("/api/imports/{import_id}", status_code=204)
    def undo_import(conn: Conn, import_id: int) -> None:
        if not db.delete_import(conn, import_id):
            raise HTTPException(404, "No such import.")

    @app.get("/api/transactions")
    def transactions(
        conn: Conn,
        month: Month | None = None,
        category: str | None = None,
        q: Annotated[str, Query(max_length=100)] = "",
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        items, total = db.list_transactions(
            conn, month=month, category=category, query=q, limit=limit, offset=offset
        )
        return {"items": items, "total": total}

    @app.patch("/api/transactions/{transaction_id}")
    def change_category(conn: Conn, transaction_id: int, change: CategoryChange) -> dict[str, Any]:
        updated = db.set_category(conn, transaction_id, change.category)
        if updated is None:
            raise HTTPException(404, "No such transaction.")
        return updated

    @app.get("/api/export.csv")
    def export(conn: Conn, month: Month | None = None) -> Response:
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        writer.writerow(["Date", "Description", "Amount", "Category"])
        for item in db.list_transactions(conn, month=month)[0]:
            cents = item["amount_cents"]
            amount = f"{'-' if cents < 0 else ''}{abs(cents) // 100}.{abs(cents) % 100:02d}"
            writer.writerow(
                [item["date"], _spreadsheet_safe(item["description"]), amount, item["category"]]
            )
        name = f"expenses-{month or 'all'}.csv"
        return Response(
            "\ufeff" + buffer.getvalue(),  # BOM so Excel reads it as UTF-8
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    @app.get("/api/rules")
    def rules(conn: Conn) -> list[dict[str, Any]]:
        return [
            {
                "id": r.id,
                "pattern": r.pattern,
                "match": r.match,
                "direction": r.direction,
                "category": r.category,
                "is_default": r.priority == db.DEFAULT_PRIORITY,
            }
            for r in db.list_rules(conn)
        ]

    @app.post("/api/rules", status_code=201)
    def create_rule(conn: Conn, rule: NewRule) -> dict[str, int]:
        rule_id, changed = db.add_rule(
            conn, rule.pattern, rule.match, rule.direction, rule.category
        )
        return {"id": rule_id, "recategorised": changed}

    @app.delete("/api/rules/{rule_id}")
    def remove_rule(conn: Conn, rule_id: int) -> dict[str, int]:
        changed = db.delete_rule(conn, rule_id)
        if changed is None:
            raise HTTPException(404, "No such rule.")
        return {"recategorised": changed}

    @app.get("/api/reports/monthly")
    def monthly(
        conn: Conn, months: Annotated[int, Query(ge=1, le=60)] = 12
    ) -> list[dict[str, Any]]:
        """The latest months up to the newest transaction; empty months in between are zeros."""
        totals = db.monthly_totals(conn)
        if not totals:
            return []
        first, last = min(totals), max(totals)
        span = [_shift(last, -i) for i in reversed(range(months))]
        return [
            {"month": m, "spending_cents": s, "income_cents": i, "net_cents": i - s}
            for m in span
            if m >= first
            for s, i in [totals.get(m, (0, 0))]
        ]

    @app.get("/api/reports/categories")
    def by_category(conn: Conn, month: Month) -> list[dict[str, Any]]:
        """Net spending per category, next to the month before."""
        current = db.category_totals(conn, month)
        previous = db.category_totals(conn, _shift(month, -1))
        return [
            {
                "category": name,
                "spending_cents": spending,
                "transactions": count,
                "previous_cents": previous.get(name, (0, 0))[0],
            }
            for name, (spending, count) in current.items()
        ]

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def app_from_env() -> FastAPI:
    """Factory for `uvicorn --factory expense_tracker.app:app_from_env --reload`."""
    default = Path.home() / ".expense-tracker" / "expenses.db"
    return create_app(
        Path(os.environ.get("EXPENSE_TRACKER_DB", default)).expanduser(),
        currency=os.environ.get("EXPENSE_TRACKER_CURRENCY", "TRY"),
    )
