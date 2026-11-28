import email
import hashlib
import imaplib
import threading
import time
from datetime import datetime, timezone
from email.header import decode_header
from pathlib import Path
from app.database import STORAGE_DIR, get_by_hash, get_email_settings, insert_invoice
from app.extractor import extract_invoice
from app.validator import validate_invoice

ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".webp"}
MIN_FILE_BYTES = 5 * 1024

EXTRACTION_LOCK = threading.Lock()
EMAIL_STATUS = {
    "last_checked": None,
    "last_error": None,
    "imported_count": 0,
}


def _decode_filename(raw_name: str | None) -> str:
    if not raw_name:
        return "email_bill.pdf"
    parts = decode_header(raw_name)
    decoded = []
    for text, charset in parts:
        if isinstance(text, bytes):
            decoded.append(text.decode(charset or "utf-8", errors="replace"))
        else:
            decoded.append(text)
    return "".join(decoded).strip()


def sync_inbox_once() -> dict:
    cfg = get_email_settings()
    if not cfg.get("email_user") or not cfg.get("email_password"):
        return {"imported": 0, "message": "Email credentials not configured."}

    imported = 0
    mail = imaplib.IMAP4_SSL(cfg["imap_host"], int(cfg["imap_port"]))
    try:
        mail.login(cfg["email_user"], cfg["email_password"])
        mail.select("INBOX")
        status, messages = mail.search(None, "UNSEEN")
        if status != "OK" or not messages[0]:
            EMAIL_STATUS["last_checked"] = datetime.now(timezone.utc).isoformat()
            EMAIL_STATUS["last_error"] = None
            return {"imported": 0, "message": "No new unread emails."}

        for msg_num in messages[0].split():
            _, msg_data = mail.fetch(msg_num, "(RFC822)")
            raw_email = msg_data[0][1]
            msg = email.message_from_bytes(raw_email)

            for part in msg.walk():
                if part.get_content_maintype() == "multipart":
                    continue
                filename = part.get_filename()
                if not filename:
                    continue

                clean_name = _decode_filename(filename)
                suffix = Path(clean_name).suffix.lower()
                if suffix not in ALLOWED_EXTENSIONS:
                    continue

                payload = part.get_payload(decode=True)
                if not payload or len(payload) < MIN_FILE_BYTES:
                    continue

                file_hash = hashlib.sha256(payload).hexdigest()
                if get_by_hash(file_hash):
                    continue

                stored_path = STORAGE_DIR / f"{file_hash}{suffix}"
                stored_path.write_bytes(payload)

                try:
                    with EXTRACTION_LOCK:
                        extracted = extract_invoice(str(stored_path))
                    inv_status, flags = validate_invoice(extracted)
                    data = extracted.model_dump()

                    insert_invoice({
                        "file_hash": file_hash,
                        "original_filename": clean_name,
                        "stored_path": f"storage/{file_hash}{suffix}",
                        **data,
                        "status": inv_status,
                        "flags": flags,
                        "source": "email",
                    })
                    imported += 1
                    EMAIL_STATUS["imported_count"] += 1
                except Exception:
                    stored_path.unlink(missing_ok=True)
                    raise

        EMAIL_STATUS["last_checked"] = datetime.now(timezone.utc).isoformat()
        EMAIL_STATUS["last_error"] = None
        return {"imported": imported, "message": f"Imported {imported} new bill(s) from email."}
    except Exception as exc:
        EMAIL_STATUS["last_error"] = str(exc)
        raise
    finally:
        try:
            mail.logout()
        except Exception:
            pass


def _background_loop() -> None:
    while True:
        cfg = get_email_settings()
        if cfg.get("enabled") and cfg.get("email_user") and cfg.get("email_password"):
            try:
                sync_inbox_once()
            except Exception as exc:
                print(f"[Email Watcher Error] {exc}")
        time.sleep(max(15, int(cfg.get("poll_seconds", 60))))


def start_email_watcher() -> None:
    t = threading.Thread(target=_background_loop, daemon=True)
    t.start()