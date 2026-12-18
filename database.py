"""Database layer for Receipt & Warranty Vault (PostgreSQL on Vercel, SQLite locally)."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from dateutil.relativedelta import relativedelta

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "vault.db"
EXPIRING_SOON_DAYS = 30
UPCOMING_WINDOW_DAYS = 90

_pg_initialized = False


def get_postgres_url() -> str | None:
    """Return configured Postgres connection string if available."""
    for key in ("DATABASE_URL_POOLED", "POSTGRES_URL", "DATABASE_URL"):
        val = (os.getenv(key) or "").strip()
        if val and val.startswith(("postgres://", "postgresql://")):
            return val
    return None


def is_postgres_mode() -> bool:
    """Return True when PostgreSQL is configured."""
    return get_postgres_url() is not None


class _DBWrapper:
    """Unified thin wrapper over SQLite or psycopg connection."""

    def __init__(self, conn: Any, is_pg: bool) -> None:
        self.conn = conn
        self.is_pg = is_pg

    def _sql(self, query: str) -> str:
        return query.replace("?", "%s") if self.is_pg else query

    def execute(self, query: str, params: tuple[Any, ...] = ()) -> Any:
        return self.conn.execute(self._sql(query), params)

    def executescript(self, script: str) -> None:
        if self.is_pg:
            for stmt in script.split(";"):
                cleaned = stmt.strip()
                if cleaned:
                    self.conn.execute(cleaned)
        else:
            self.conn.executescript(script)

    def insert_returning_id(self, query: str, params: tuple[Any, ...] = ()) -> int:
        if self.is_pg:
            cur = self.conn.execute(self._sql(query) + " RETURNING id", params)
            row = cur.fetchone()
            return int(row["id"])
        cur = self.conn.execute(query, params)
        return int(cur.lastrowid)


def get_connection(db_path: Path | str = DB_PATH) -> sqlite3.Connection:
    """Return a SQLite connection configured with Row factory and foreign keys."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def db_session(db_path: Path | str = DB_PATH):
    """Context manager yielding a _DBWrapper for Postgres (when configured) or SQLite."""
    pg_url = get_postgres_url()
    if pg_url:
        import psycopg
        from psycopg.rows import dict_row

        # prepare_threshold=None disables server-side prepared statements for PgBouncer/Supabase pooler compatibility
        conn = psycopg.connect(pg_url, row_factory=dict_row, prepare_threshold=None)
        try:
            yield _DBWrapper(conn, is_pg=True)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return

    if os.getenv("VERCEL"):
        raise RuntimeError(
            "PostgreSQL database is not configured for Vercel. "
            "Connect a Neon or Supabase Postgres database so POSTGRES_URL / DATABASE_URL is set."
        )

    conn = get_connection(db_path)
    try:
        yield _DBWrapper(conn, is_pg=False)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | str = DB_PATH) -> None:
    """Create database tables if they do not already exist."""
    global _pg_initialized

    if is_postgres_mode():
        with db_session(db_path) as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS receipts (
                    id SERIAL PRIMARY KEY,
                    store_name TEXT,
                    purchase_date TEXT,
                    total_amount DOUBLE PRECISION,
                    currency TEXT,
                    payment_method TEXT,
                    warranty_summary TEXT,
                    file_name TEXT NOT NULL,
                    file_url TEXT,
                    original_file_name TEXT NOT NULL,
                    file_type TEXT NOT NULL,
                    mime_type TEXT NOT NULL,
                    notes TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS receipt_items (
                    id SERIAL PRIMARY KEY,
                    receipt_id INTEGER REFERENCES receipts(id) ON DELETE CASCADE,
                    product_name TEXT NOT NULL,
                    quantity DOUBLE PRECISION,
                    unit_price DOUBLE PRECISION,
                    total_price DOUBLE PRECISION,
                    warranty_duration_text TEXT,
                    warranty_duration_months INTEGER,
                    warranty_duration_days INTEGER,
                    warranty_start_date TEXT,
                    warranty_expiry_date TEXT,
                    warranty_notes TEXT,
                    is_manual_warranty INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                ALTER TABLE receipts ADD COLUMN IF NOT EXISTS file_url TEXT;

                CREATE INDEX IF NOT EXISTS idx_receipts_purchase_date
                    ON receipts(purchase_date);
                CREATE INDEX IF NOT EXISTS idx_items_receipt_id
                    ON receipt_items(receipt_id);
                CREATE INDEX IF NOT EXISTS idx_items_warranty_expiry
                    ON receipt_items(warranty_expiry_date);
                """
            )
        _pg_initialized = True
        return

    with db_session(db_path) as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS receipts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                store_name TEXT,
                purchase_date TEXT,
                total_amount REAL,
                currency TEXT,
                payment_method TEXT,
                warranty_summary TEXT,
                file_name TEXT NOT NULL,
                file_url TEXT,
                original_file_name TEXT NOT NULL,
                file_type TEXT NOT NULL,
                mime_type TEXT NOT NULL,
                notes TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS receipt_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                receipt_id INTEGER REFERENCES receipts(id) ON DELETE CASCADE,
                product_name TEXT NOT NULL,
                quantity REAL,
                unit_price REAL,
                total_price REAL,
                warranty_duration_text TEXT,
                warranty_duration_months INTEGER,
                warranty_duration_days INTEGER,
                warranty_start_date TEXT,
                warranty_expiry_date TEXT,
                warranty_notes TEXT,
                is_manual_warranty INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_receipts_purchase_date
                ON receipts(purchase_date);
            CREATE INDEX IF NOT EXISTS idx_items_receipt_id
                ON receipt_items(receipt_id);
            CREATE INDEX IF NOT EXISTS idx_items_warranty_expiry
                ON receipt_items(warranty_expiry_date);
            """
        )
        # Migrate older local vault.db if file_url column is missing
        cols = [dict(r)["name"] for r in db.execute("PRAGMA table_info(receipts)").fetchall()]
        if "file_url" not in cols:
            db.execute("ALTER TABLE receipts ADD COLUMN file_url TEXT")


def ensure_db_initialized(db_path: Path | str = DB_PATH) -> None:
    """Ensure schema exists lazily before database operations."""
    if is_postgres_mode():
        if not _pg_initialized:
            init_db(db_path)
    elif not os.getenv("VERCEL"):
        init_db(db_path)


def parse_iso_date(value: Any) -> str | None:
    """Validate and normalize a YYYY-MM-DD date string, or return None."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.strptime(text[:10], "%Y-%m-%d").date()
        return parsed.isoformat()
    except ValueError:
        return None


def to_float_or_none(value: Any) -> float | None:
    """Convert numeric input to float, returning None for empty or invalid values."""
    if value is None or value == "":
        return None
    try:
        num = float(value)
        if num != num:  # NaN check
            return None
        return round(num, 2)
    except (TypeError, ValueError):
        return None


def to_int_or_none(value: Any) -> int | None:
    """Convert integer input to int, returning None for empty or invalid values."""
    if value is None or value == "":
        return None
    try:
        num = int(float(value))
        return num
    except (TypeError, ValueError):
        return None


def clean_text(value: Any) -> str | None:
    """Normalize text strings; empty strings become None."""
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def compute_warranty_expiry(
    start_date_str: str | None,
    duration_months: int | None = None,
    duration_days: int | None = None,
    explicit_expiry_str: str | None = None,
) -> str | None:
    """Return an ISO expiry date ONLY when reliably determinable."""
    explicit = parse_iso_date(explicit_expiry_str)
    if explicit:
        return explicit

    start = parse_iso_date(start_date_str)
    if not start:
        return None

    months = duration_months if (duration_months is not None and duration_months > 0) else 0
    days = duration_days if (duration_days is not None and duration_days > 0) else 0
    if months == 0 and days == 0:
        return None

    start_date = datetime.strptime(start, "%Y-%m-%d").date()
    expiry_date = start_date + relativedelta(months=months) + timedelta(days=days)
    return expiry_date.isoformat()


def enrich_warranty_status(item: dict[str, Any]) -> dict[str, Any]:
    """Attach computed warranty status and days_remaining to an item dict."""
    expiry_str = parse_iso_date(item.get("warranty_expiry_date"))
    item["warranty_expiry_date"] = expiry_str
    today = date.today()

    if expiry_str:
        expiry = datetime.strptime(expiry_str, "%Y-%m-%d").date()
        days_remaining = (expiry - today).days
        item["days_remaining"] = days_remaining
        if days_remaining < 0:
            item["warranty_status"] = "expired"
        elif days_remaining <= EXPIRING_SOON_DAYS:
            item["warranty_status"] = "expiring_soon"
        else:
            item["warranty_status"] = "active"
    else:
        item["days_remaining"] = None
        has_any_warranty_info = any(
            item.get(k)
            for k in (
                "warranty_duration_text",
                "warranty_duration_months",
                "warranty_duration_days",
                "warranty_notes",
            )
        )
        item["warranty_status"] = "undetermined" if has_any_warranty_info else "none"

    return item


def _now_iso() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def _normalize_item_payload(
    raw_item: dict[str, Any],
    fallback_purchase_date: str | None,
) -> dict[str, Any] | None:
    product_name = clean_text(raw_item.get("product_name"))
    if not product_name:
        return None

    quantity = to_float_or_none(raw_item.get("quantity"))
    unit_price = to_float_or_none(raw_item.get("unit_price"))
    total_price = to_float_or_none(raw_item.get("total_price"))

    duration_text = clean_text(raw_item.get("warranty_duration_text"))
    duration_months = to_int_or_none(raw_item.get("warranty_duration_months"))
    duration_days = to_int_or_none(raw_item.get("warranty_duration_days"))
    if duration_months is not None and duration_months <= 0:
        duration_months = None
    if duration_days is not None and duration_days <= 0:
        duration_days = None

    start_date = parse_iso_date(raw_item.get("warranty_start_date")) or fallback_purchase_date
    explicit_expiry = parse_iso_date(raw_item.get("warranty_expiry_date"))

    has_warranty = any(
        [duration_text, duration_months, duration_days, explicit_expiry, clean_text(raw_item.get("warranty_notes"))]
    )
    if not has_warranty:
        start_date = None

    expiry_date = compute_warranty_expiry(
        start_date_str=start_date,
        duration_months=duration_months,
        duration_days=duration_days,
        explicit_expiry_str=explicit_expiry,
    )

    return {
        "product_name": product_name,
        "quantity": quantity,
        "unit_price": unit_price,
        "total_price": total_price,
        "warranty_duration_text": duration_text,
        "warranty_duration_months": duration_months,
        "warranty_duration_days": duration_days,
        "warranty_start_date": start_date,
        "warranty_expiry_date": expiry_date,
        "warranty_notes": clean_text(raw_item.get("warranty_notes")),
    }


def _attach_public_file_url(receipt: dict[str, Any]) -> dict[str, Any]:
    receipt["blob_url"] = receipt.get("file_url")
    receipt["file_url"] = f"/uploads/{receipt['file_name']}"
    return receipt


def create_receipt(
    data: dict[str, Any],
    file_name: str,
    original_file_name: str,
    file_type: str,
    mime_type: str,
    stored_file_url: str | None = None,
    db_path: Path | str = DB_PATH,
) -> dict[str, Any]:
    """Insert a confirmed receipt and its line items."""
    ensure_db_initialized(db_path)
    now = _now_iso()
    purchase_date = parse_iso_date(data.get("purchase_date"))
    items_raw = data.get("items") or []

    with db_session(db_path) as db:
        receipt_id = db.insert_returning_id(
            """
            INSERT INTO receipts (
                store_name, purchase_date, total_amount, currency,
                payment_method, warranty_summary, file_name, file_url,
                original_file_name, file_type, mime_type, notes,
                created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_text(data.get("store_name")),
                purchase_date,
                to_float_or_none(data.get("total_amount")),
                clean_text(data.get("currency")),
                clean_text(data.get("payment_method")),
                clean_text(data.get("warranty_summary")),
                file_name,
                stored_file_url,
                original_file_name,
                file_type,
                mime_type,
                clean_text(data.get("notes")),
                now,
                now,
            ),
        )

        for raw_item in items_raw:
            if not isinstance(raw_item, dict):
                continue
            item = _normalize_item_payload(raw_item, purchase_date)
            if not item:
                continue
            db.execute(
                """
                INSERT INTO receipt_items (
                    receipt_id, product_name, quantity, unit_price, total_price,
                    warranty_duration_text, warranty_duration_months,
                    warranty_duration_days, warranty_start_date,
                    warranty_expiry_date, warranty_notes,
                    is_manual_warranty, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    receipt_id,
                    item["product_name"],
                    item["quantity"],
                    item["unit_price"],
                    item["total_price"],
                    item["warranty_duration_text"],
                    item["warranty_duration_months"],
                    item["warranty_duration_days"],
                    item["warranty_start_date"],
                    item["warranty_expiry_date"],
                    item["warranty_notes"],
                    now,
                    now,
                ),
            )

    return get_receipt(receipt_id, db_path=db_path)  # type: ignore[return-value]


def get_receipt(receipt_id: int, db_path: Path | str = DB_PATH) -> dict[str, Any] | None:
    """Fetch a single receipt with its items."""
    ensure_db_initialized(db_path)
    with db_session(db_path) as db:
        row = db.execute("SELECT * FROM receipts WHERE id = ?", (receipt_id,)).fetchone()
        if not row:
            return None
        receipt = _attach_public_file_url(dict(row))
        item_rows = db.execute(
            "SELECT * FROM receipt_items WHERE receipt_id = ? ORDER BY id ASC",
            (receipt_id,),
        ).fetchall()
        receipt["items"] = [enrich_warranty_status(dict(r)) for r in item_rows]
        return receipt


def list_receipts(
    q: str | None = None,
    payment_method: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    warranty_only: bool = False,
    db_path: Path | str = DB_PATH,
) -> list[dict[str, Any]]:
    """List receipts with optional search and filtering."""
    ensure_db_initialized(db_path)
    with db_session(db_path) as db:
        rows = db.execute(
            """
            SELECT * FROM receipts
            ORDER BY COALESCE(purchase_date, substr(created_at, 1, 10)) DESC, id DESC
            """
        ).fetchall()
        receipts = [_attach_public_file_url(dict(r)) for r in rows]

        items_rows = db.execute(
            "SELECT * FROM receipt_items WHERE receipt_id IS NOT NULL ORDER BY id ASC"
        ).fetchall()
        items_by_receipt: dict[int, list[dict[str, Any]]] = {}
        for ir in items_rows:
            item = enrich_warranty_status(dict(ir))
            items_by_receipt.setdefault(item["receipt_id"], []).append(item)

    query = clean_text(q)
    query_lower = query.lower() if query else None
    pm_filter = clean_text(payment_method)
    pm_lower = pm_filter.lower() if pm_filter else None
    df = parse_iso_date(date_from)
    dt = parse_iso_date(date_to)

    results: list[dict[str, Any]] = []
    for receipt in receipts:
        items = items_by_receipt.get(receipt["id"], [])
        receipt["items"] = items
        receipt["item_count"] = len(items)
        receipt["warranty_count"] = sum(
            1 for it in items if it.get("warranty_status") not in (None, "none")
        )

        if pm_lower and (receipt.get("payment_method") or "").lower() != pm_lower:
            continue
        pdate = receipt.get("purchase_date")
        if df and (not pdate or pdate < df):
            continue
        if dt and (not pdate or pdate > dt):
            continue
        if warranty_only and receipt["warranty_count"] == 0 and not receipt.get("warranty_summary"):
            continue

        if query_lower:
            haystack_parts = [
                receipt.get("store_name") or "",
                receipt.get("payment_method") or "",
                receipt.get("warranty_summary") or "",
                receipt.get("notes") or "",
                receipt.get("original_file_name") or "",
            ]
            haystack_parts.extend(it.get("product_name") or "" for it in items)
            haystack = " ".join(haystack_parts).lower()
            if query_lower not in haystack:
                continue

        results.append(receipt)

    return results


def update_receipt(
    receipt_id: int,
    data: dict[str, Any],
    db_path: Path | str = DB_PATH,
) -> dict[str, Any] | None:
    """Update an existing receipt and replace its items if provided."""
    ensure_db_initialized(db_path)
    existing = get_receipt(receipt_id, db_path=db_path)
    if not existing:
        return None

    now = _now_iso()
    purchase_date = (
        parse_iso_date(data.get("purchase_date"))
        if "purchase_date" in data
        else existing["purchase_date"]
    )

    with db_session(db_path) as db:
        db.execute(
            """
            UPDATE receipts
            SET store_name = ?,
                purchase_date = ?,
                total_amount = ?,
                currency = ?,
                payment_method = ?,
                warranty_summary = ?,
                notes = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                clean_text(data["store_name"]) if "store_name" in data else existing["store_name"],
                purchase_date,
                to_float_or_none(data["total_amount"]) if "total_amount" in data else existing["total_amount"],
                clean_text(data["currency"]) if "currency" in data else existing["currency"],
                clean_text(data["payment_method"]) if "payment_method" in data else existing["payment_method"],
                clean_text(data["warranty_summary"]) if "warranty_summary" in data else existing["warranty_summary"],
                clean_text(data["notes"]) if "notes" in data else existing["notes"],
                now,
                receipt_id,
            ),
        )

        if "items" in data and isinstance(data["items"], list):
            db.execute("DELETE FROM receipt_items WHERE receipt_id = ?", (receipt_id,))
            for raw_item in data["items"]:
                if not isinstance(raw_item, dict):
                    continue
                item = _normalize_item_payload(raw_item, purchase_date)
                if not item:
                    continue
                db.execute(
                    """
                    INSERT INTO receipt_items (
                        receipt_id, product_name, quantity, unit_price, total_price,
                        warranty_duration_text, warranty_duration_months,
                        warranty_duration_days, warranty_start_date,
                        warranty_expiry_date, warranty_notes,
                        is_manual_warranty, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                    """,
                    (
                        receipt_id,
                        item["product_name"],
                        item["quantity"],
                        item["unit_price"],
                        item["total_price"],
                        item["warranty_duration_text"],
                        item["warranty_duration_months"],
                        item["warranty_duration_days"],
                        item["warranty_start_date"],
                        item["warranty_expiry_date"],
                        item["warranty_notes"],
                        now,
                        now,
                    ),
                )

    return get_receipt(receipt_id, db_path=db_path)


def delete_receipt(receipt_id: int, db_path: Path | str = DB_PATH) -> dict[str, Any] | None:
    """Delete a receipt (cascading its items) and return file metadata if found."""
    ensure_db_initialized(db_path)
    with db_session(db_path) as db:
        row = db.execute(
            "SELECT file_name, file_url FROM receipts WHERE id = ?",
            (receipt_id,),
        ).fetchone()
        if not row:
            return None
        row_dict = dict(row)
        db.execute("DELETE FROM receipts WHERE id = ?", (receipt_id,))
        return {"file_name": row_dict["file_name"], "file_url": row_dict.get("file_url")}


def list_warranties(
    status_filter: str | None = None,
    q: str | None = None,
    include_untracked: bool = False,
    db_path: Path | str = DB_PATH,
) -> list[dict[str, Any]]:
    """Return tracked warranty items joined with parent receipt metadata."""
    ensure_db_initialized(db_path)
    with db_session(db_path) as db:
        rows = db.execute(
            """
            SELECT
                ri.*,
                r.store_name,
                r.purchase_date AS receipt_purchase_date,
                r.file_name,
                r.file_type
            FROM receipt_items ri
            LEFT JOIN receipts r ON ri.receipt_id = r.id
            ORDER BY
                CASE WHEN ri.warranty_expiry_date IS NULL THEN 1 ELSE 0 END,
                ri.warranty_expiry_date ASC,
                ri.id DESC
            """
        ).fetchall()

    query = clean_text(q)
    query_lower = query.lower() if query else None
    status_req = clean_text(status_filter)

    items: list[dict[str, Any]] = []
    for row in rows:
        item = enrich_warranty_status(dict(row))
        item["purchase_date"] = item.get("warranty_start_date") or item.get("receipt_purchase_date")

        if not include_untracked and item["warranty_status"] == "none":
            continue
        if status_req and status_req != "all" and item["warranty_status"] != status_req:
            continue
        if query_lower:
            haystack = " ".join(
                [
                    item.get("product_name") or "",
                    item.get("store_name") or "",
                    item.get("warranty_duration_text") or "",
                    item.get("warranty_notes") or "",
                ]
            ).lower()
            if query_lower not in haystack:
                continue

        items.append(item)

    return items


def create_manual_warranty(data: dict[str, Any], db_path: Path | str = DB_PATH) -> dict[str, Any]:
    """Create a manual warranty entry (optionally attached to a receipt)."""
    ensure_db_initialized(db_path)
    product_name = clean_text(data.get("product_name"))
    if not product_name:
        raise ValueError("Product name is required.")

    receipt_id = to_int_or_none(data.get("receipt_id"))
    receipt_purchase_date = None
    if receipt_id is not None:
        rec = get_receipt(receipt_id, db_path=db_path)
        if not rec:
            raise ValueError("Selected receipt does not exist.")
        receipt_purchase_date = rec.get("purchase_date")

    start_date = parse_iso_date(data.get("purchase_date")) or parse_iso_date(data.get("warranty_start_date")) or receipt_purchase_date
    duration_text = clean_text(data.get("warranty_duration_text"))
    duration_months = to_int_or_none(data.get("warranty_duration_months"))
    duration_days = to_int_or_none(data.get("warranty_duration_days"))
    if duration_months is not None and duration_months <= 0:
        duration_months = None
    if duration_days is not None and duration_days <= 0:
        duration_days = None

    explicit_expiry = parse_iso_date(data.get("warranty_expiry_date"))
    expiry_date = compute_warranty_expiry(
        start_date_str=start_date,
        duration_months=duration_months,
        duration_days=duration_days,
        explicit_expiry_str=explicit_expiry,
    )

    now = _now_iso()
    with db_session(db_path) as db:
        new_id = db.insert_returning_id(
            """
            INSERT INTO receipt_items (
                receipt_id, product_name, quantity, unit_price, total_price,
                warranty_duration_text, warranty_duration_months,
                warranty_duration_days, warranty_start_date,
                warranty_expiry_date, warranty_notes,
                is_manual_warranty, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                receipt_id,
                product_name,
                to_float_or_none(data.get("quantity")),
                to_float_or_none(data.get("unit_price")),
                to_float_or_none(data.get("total_price")),
                duration_text,
                duration_months,
                duration_days,
                start_date,
                expiry_date,
                clean_text(data.get("warranty_notes")),
                now,
                now,
            ),
        )

    return get_warranty_item(new_id, db_path=db_path)  # type: ignore[return-value]


def get_warranty_item(item_id: int, db_path: Path | str = DB_PATH) -> dict[str, Any] | None:
    """Fetch a single receipt_items row enriched with receipt & status metadata."""
    ensure_db_initialized(db_path)
    with db_session(db_path) as db:
        row = db.execute(
            """
            SELECT
                ri.*,
                r.store_name,
                r.purchase_date AS receipt_purchase_date,
                r.file_name,
                r.file_type
            FROM receipt_items ri
            LEFT JOIN receipts r ON ri.receipt_id = r.id
            WHERE ri.id = ?
            """,
            (item_id,),
        ).fetchone()
    if not row:
        return None
    item = enrich_warranty_status(dict(row))
    item["purchase_date"] = item.get("warranty_start_date") or item.get("receipt_purchase_date")
    return item


def update_warranty_item(
    item_id: int,
    data: dict[str, Any],
    db_path: Path | str = DB_PATH,
) -> dict[str, Any] | None:
    """Update warranty details for a specific item."""
    ensure_db_initialized(db_path)
    existing = get_warranty_item(item_id, db_path=db_path)
    if not existing:
        return None

    product_name = clean_text(data.get("product_name")) or existing["product_name"]
    start_date = (
        parse_iso_date(data.get("purchase_date") or data.get("warranty_start_date"))
        if ("purchase_date" in data or "warranty_start_date" in data)
        else existing.get("warranty_start_date") or existing.get("receipt_purchase_date")
    )

    duration_text = (
        clean_text(data.get("warranty_duration_text"))
        if "warranty_duration_text" in data
        else existing.get("warranty_duration_text")
    )
    duration_months = (
        to_int_or_none(data.get("warranty_duration_months"))
        if "warranty_duration_months" in data
        else existing.get("warranty_duration_months")
    )
    duration_days = (
        to_int_or_none(data.get("warranty_duration_days"))
        if "warranty_duration_days" in data
        else existing.get("warranty_duration_days")
    )
    if duration_months is not None and duration_months <= 0:
        duration_months = None
    if duration_days is not None and duration_days <= 0:
        duration_days = None

    explicit_expiry = (
        parse_iso_date(data.get("warranty_expiry_date"))
        if "warranty_expiry_date" in data
        else None
    )

    expiry_date = compute_warranty_expiry(
        start_date_str=start_date,
        duration_months=duration_months,
        duration_days=duration_days,
        explicit_expiry_str=explicit_expiry,
    )

    warranty_notes = (
        clean_text(data.get("warranty_notes"))
        if "warranty_notes" in data
        else existing.get("warranty_notes")
    )

    now = _now_iso()
    with db_session(db_path) as db:
        db.execute(
            """
            UPDATE receipt_items
            SET product_name = ?,
                warranty_duration_text = ?,
                warranty_duration_months = ?,
                warranty_duration_days = ?,
                warranty_start_date = ?,
                warranty_expiry_date = ?,
                warranty_notes = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                product_name,
                duration_text,
                duration_months,
                duration_days,
                start_date,
                expiry_date,
                warranty_notes,
                now,
                item_id,
            ),
        )

    return get_warranty_item(item_id, db_path=db_path)


def delete_warranty_item(item_id: int, db_path: Path | str = DB_PATH) -> bool:
    """Delete a standalone manual warranty row, or clear warranty fields on a receipt item."""
    ensure_db_initialized(db_path)
    existing = get_warranty_item(item_id, db_path=db_path)
    if not existing:
        return False

    with db_session(db_path) as db:
        if existing.get("receipt_id") is None or existing.get("is_manual_warranty") == 1:
            db.execute("DELETE FROM receipt_items WHERE id = ?", (item_id,))
        else:
            db.execute(
                """
                UPDATE receipt_items
                SET warranty_duration_text = NULL,
                    warranty_duration_months = NULL,
                    warranty_duration_days = NULL,
                    warranty_start_date = NULL,
                    warranty_expiry_date = NULL,
                    warranty_notes = NULL,
                    updated_at = ?
                WHERE id = ?
                """,
                (_now_iso(), item_id),
            )
    return True


def get_dashboard_summary(db_path: Path | str = DB_PATH) -> dict[str, Any]:
    """Compute dashboard metrics, upcoming expirations, and recent receipts."""
    ensure_db_initialized(db_path)
    receipts = list_receipts(db_path=db_path)
    warranties = list_warranties(status_filter="all", db_path=db_path)

    total_receipts = len(receipts)
    total_spending = round(
        sum(float(r["total_amount"]) for r in receipts if r.get("total_amount") is not None),
        2,
    )

    active_warranties = sum(
        1 for w in warranties if w["warranty_status"] in ("active", "expiring_soon")
    )
    expiring_soon_list = [w for w in warranties if w["warranty_status"] == "expiring_soon"]
    upcoming_expirations = [
        w
        for w in warranties
        if w.get("days_remaining") is not None and 0 <= w["days_remaining"] <= UPCOMING_WINDOW_DAYS
    ]
    expired_count = sum(1 for w in warranties if w["warranty_status"] == "expired")
    undetermined_count = sum(1 for w in warranties if w["warranty_status"] == "undetermined")

    payment_breakdown: dict[str, float] = {}
    for r in receipts:
        pm = r.get("payment_method") or "Unspecified"
        amt = float(r["total_amount"]) if r.get("total_amount") is not None else 0.0
        payment_breakdown[pm] = round(payment_breakdown.get(pm, 0.0) + amt, 2)

    return {
        "total_receipts": total_receipts,
        "total_spending": total_spending,
        "active_warranties": active_warranties,
        "expiring_soon_count": len(expiring_soon_list),
        "upcoming_expirations_count": len(upcoming_expirations),
        "expired_warranties": expired_count,
        "undetermined_warranties": undetermined_count,
        "upcoming_expirations": upcoming_expirations[:8],
        "recent_receipts": receipts[:5],
        "payment_breakdown": [
            {"method": k, "amount": v}
            for k, v in sorted(payment_breakdown.items(), key=lambda kv: kv[1], reverse=True)
        ],
    }
