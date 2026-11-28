import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "invoices.db"
STORAGE_DIR = BASE_DIR / "storage"
STORAGE_DIR.mkdir(exist_ok=True)

DEFAULT_EMAIL_SETTINGS = {
    "enabled": False,
    "imap_host": "imap.gmail.com",
    "imap_port": 993,
    "email_user": "",
    "email_password": "",
    "poll_seconds": 60,
}

DEFAULT_WHATSAPP_SETTINGS = {
    "enabled": False,
    "phone_number": "",
    "api_key": "",
    "send_hour": 18,
    "last_sent_month": "",
}


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS invoices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_hash TEXT UNIQUE NOT NULL,
                original_filename TEXT NOT NULL,
                stored_path TEXT NOT NULL,
                vendor_name TEXT,
                vendor_tax_id TEXT,
                buyer_tax_id TEXT,
                invoice_number TEXT,
                invoice_date TEXT,
                currency TEXT DEFAULT 'INR',
                subtotal REAL,
                tax_amount REAL,
                total_amount REAL,
                status TEXT NOT NULL,
                flags TEXT NOT NULL,
                line_items TEXT NOT NULL,
                source TEXT DEFAULT 'upload',
                created_at TEXT NOT NULL
            )
        """)
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(invoices)").fetchall()]
        if "source" not in cols:
            conn.execute("ALTER TABLE invoices ADD COLUMN source TEXT DEFAULT 'upload'")
        if "buyer_tax_id" not in cols:
            conn.execute("ALTER TABLE invoices ADD COLUMN buyer_tax_id TEXT")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["flags"] = json.loads(d["flags"])
    d["line_items"] = json.loads(d["line_items"])
    return d


def get_by_hash(file_hash: str) -> Optional[dict]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM invoices WHERE file_hash = ?", (file_hash,)).fetchone()
        return _row_to_dict(row) if row else None


def insert_invoice(record: dict) -> dict:
    inv_no = (
        (record.get("invoice_number") or "").strip()
        or (record.get("vendor_tax_id") or "").strip()
        or (record.get("buyer_tax_id") or "").strip()
        or None
    )
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO invoices (
                file_hash, original_filename, stored_path, vendor_name, vendor_tax_id,
                buyer_tax_id, invoice_number, invoice_date, currency, subtotal, tax_amount,
                total_amount, status, flags, line_items, source, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record["file_hash"],
                record["original_filename"],
                record["stored_path"],
                record["vendor_name"],
                record["vendor_tax_id"],
                record.get("buyer_tax_id"),
                inv_no,
                record["invoice_date"],
                record["currency"],
                record["subtotal"],
                record["tax_amount"],
                record["total_amount"],
                record["status"],
                json.dumps(record["flags"]),
                json.dumps(record["line_items"]),
                record.get("source", "upload"),
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        row = conn.execute("SELECT * FROM invoices WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _row_to_dict(row)


def list_invoices(status: Optional[str] = None) -> list[dict]:
    with get_conn() as conn:
        if status:
            rows = conn.execute("SELECT * FROM invoices WHERE status = ? ORDER BY id DESC", (status,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM invoices ORDER BY id DESC").fetchall()
        return [_row_to_dict(r) for r in rows]


def get_invoice(invoice_id: int) -> Optional[dict]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
        return _row_to_dict(row) if row else None


def approve_invoice(invoice_id: int, updates: dict) -> Optional[dict]:
    allowed = [
        "vendor_name",
        "vendor_tax_id",
        "buyer_tax_id",
        "invoice_number",
        "invoice_date",
        "currency",
        "subtotal",
        "tax_amount",
        "total_amount",
    ]
    fields = {k: v for k, v in updates.items() if k in allowed}

    if not (fields.get("invoice_number") or "").strip():
        fallback_gst = (fields.get("vendor_tax_id") or fields.get("buyer_tax_id") or "").strip()
        fields["invoice_number"] = fallback_gst or None

    fields["status"] = "approved"
    fields["flags"] = "[]"

    set_clause = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [invoice_id]

    with get_conn() as conn:
        conn.execute(f"UPDATE invoices SET {set_clause} WHERE id = ?", values)
        row = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
        return _row_to_dict(row) if row else None


def delete_invoice(invoice_id: int) -> bool:
    inv = get_invoice(invoice_id)
    if not inv:
        return False
    file_path = Path(inv["stored_path"])
    if not file_path.is_absolute():
        file_path = BASE_DIR / file_path
    file_path.unlink(missing_ok=True)
    with get_conn() as conn:
        conn.execute("DELETE FROM invoices WHERE id = ?", (invoice_id,))
    return True


def get_email_settings() -> dict:
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = 'email'").fetchone()
        if not row:
            return dict(DEFAULT_EMAIL_SETTINGS)
        saved = json.loads(row["value"])
        return {**DEFAULT_EMAIL_SETTINGS, **saved}


def save_email_settings(cfg: dict) -> dict:
    merged = {**get_email_settings(), **cfg}
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES ('email', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (json.dumps(merged),),
        )
    return merged


def get_whatsapp_settings() -> dict:
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = 'whatsapp'").fetchone()
        if not row:
            return dict(DEFAULT_WHATSAPP_SETTINGS)
        saved = json.loads(row["value"])
        return {**DEFAULT_WHATSAPP_SETTINGS, **saved}


def save_whatsapp_settings(cfg: dict) -> dict:
    merged = {**get_whatsapp_settings(), **cfg}
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES ('whatsapp', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (json.dumps(merged),),
        )
    return merged