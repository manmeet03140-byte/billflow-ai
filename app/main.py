import hashlib
import io
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional
import pymupdf
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Font
from app.database import (
    BASE_DIR,
    STORAGE_DIR,
    approve_invoice,
    delete_invoice,
    get_by_hash,
    get_email_settings,
    get_invoice,
    get_whatsapp_settings,
    init_db,
    insert_invoice,
    list_invoices,
    save_email_settings,
    save_whatsapp_settings,
)
from app.email_worker import EMAIL_STATUS, EXTRACTION_LOCK, start_email_watcher, sync_inbox_once
from app.extractor import extract_invoice
from app.validator import validate_invoice
from app.whatsapp_worker import (
    WHATSAPP_STATUS,
    build_monthly_summary,
    normalize_phone,
    send_whatsapp_summary,
    start_whatsapp_scheduler,
)

init_db()


@asynccontextmanager
async def lifespan(app: FastAPI):
    start_email_watcher()
    start_whatsapp_scheduler()
    yield


app = FastAPI(title="BillFlow AI — Local Invoice Automation API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def serve_dashboard():
    return FileResponse(Path(__file__).resolve().parent / "static" / "index.html")


@app.post("/api/v1/invoices/ingest")
async def ingest_invoice(file: UploadFile = File(...)):
    content = await file.read()
    file_hash = hashlib.sha256(content).hexdigest()

    if get_by_hash(file_hash):
        raise HTTPException(status_code=409, detail="Duplicate document already processed.")

    suffix = Path(file.filename or "bill.pdf").suffix.lower()
    stored_path = STORAGE_DIR / f"{file_hash}{suffix}"
    stored_path.write_bytes(content)

    try:
        with EXTRACTION_LOCK:
            extracted = extract_invoice(str(stored_path))
        status, flags = validate_invoice(extracted)
        data = extracted.model_dump()

        record = {
            "file_hash": file_hash,
            "original_filename": file.filename or f"{file_hash}{suffix}",
            "stored_path": f"storage/{file_hash}{suffix}",
            **data,
            "status": status,
            "flags": flags,
            "source": "upload",
        }
        return insert_invoice(record)
    except Exception as exc:
        stored_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/v1/invoices")
def get_all_invoices(status: Optional[str] = None):
    return list_invoices(status)


@app.get("/api/v1/invoices/{invoice_id}/file")
def get_invoice_file(invoice_id: int, preview: bool = False):
    inv = get_invoice(invoice_id)
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found.")

    file_path = Path(inv["stored_path"])
    if not file_path.is_absolute():
        file_path = BASE_DIR / file_path
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found on disk.")

    if preview and file_path.suffix.lower() != ".pdf":
        doc = pymupdf.open(str(file_path))
        try:
            pix = doc[0].get_pixmap()
            return Response(content=pix.tobytes("png"), media_type="image/png")
        finally:
            doc.close()

    return FileResponse(str(file_path))


@app.patch("/api/v1/invoices/{invoice_id}/approve")
def approve_invoice_endpoint(invoice_id: int, updates: dict):
    updated = approve_invoice(invoice_id, updates)
    if not updated:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    return updated


@app.delete("/api/v1/invoices/{invoice_id}")
def delete_invoice_endpoint(invoice_id: int):
    if not delete_invoice(invoice_id):
        raise HTTPException(status_code=404, detail="Invoice not found.")
    return {"deleted": True}


@app.get("/api/v1/email/settings")
def read_email_settings():
    cfg = get_email_settings()
    safe_cfg = {**cfg, "has_password": bool(cfg.get("email_password")), "email_password": ""}
    return {"settings": safe_cfg, "status": EMAIL_STATUS}


@app.post("/api/v1/email/settings")
def update_email_settings(payload: dict):
    if not payload.get("email_password"):
        payload.pop("email_password", None)
    saved = save_email_settings(payload)
    return {"ok": True, "enabled": saved["enabled"]}


@app.post("/api/v1/email/sync-now")
def trigger_email_sync():
    try:
        return sync_inbox_once()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Email sync failed: {exc}")


@app.get("/api/v1/whatsapp/settings")
def read_whatsapp_settings():
    cfg = get_whatsapp_settings()
    month_key, preview_text = build_monthly_summary()
    safe_cfg = {
        **cfg,
        "normalized_phone": normalize_phone(cfg.get("phone_number", "")),
        "has_api_key": bool(cfg.get("api_key")),
        "api_key": "",
    }
    return {
        "settings": safe_cfg,
        "status": WHATSAPP_STATUS,
        "month": month_key,
        "preview": preview_text,
    }


@app.post("/api/v1/whatsapp/settings")
def update_whatsapp_settings(payload: dict):
    if not payload.get("api_key"):
        payload.pop("api_key", None)
    if "phone_number" in payload:
        payload["phone_number"] = normalize_phone(payload["phone_number"])
    saved = save_whatsapp_settings(payload)
    return {"ok": True, "enabled": saved["enabled"]}


@app.post("/api/v1/whatsapp/send-now")
def trigger_whatsapp_send():
    try:
        return send_whatsapp_summary(is_scheduled=False)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"WhatsApp send failed: {exc}")


@app.get("/api/v1/invoices/export/excel")
def export_invoices_excel(only_approved: bool = False):
    invoices = list_invoices("approved" if only_approved else None)

    wb = Workbook()
    ws_summary = wb.active
    ws_summary.title = "Invoices Summary"

    headers = [
        "ID",
        "Source",
        "Date",
        "Vendor Name",
        "Supplier GSTIN",
        "Buyer GSTIN",
        "Invoice No",
        "Currency",
        "Subtotal",
        "Tax",
        "Total",
        "Status",
        "Flags",
    ]
    ws_summary.append(headers)
    for cell in ws_summary[1]:
        cell.font = Font(bold=True)

    ws_items = wb.create_sheet("Line Items")
    item_headers = ["Invoice ID", "Invoice No", "Vendor Name", "Description", "Qty", "Unit Price", "Line Total"]
    ws_items.append(item_headers)
    for cell in ws_items[1]:
        cell.font = Font(bold=True)

    for inv in invoices:
        ws_summary.append([
            inv["id"],
            inv.get("source", "upload"),
            inv["invoice_date"],
            inv["vendor_name"],
            inv["vendor_tax_id"],
            inv.get("buyer_tax_id"),
            inv["invoice_number"],
            inv["currency"],
            inv["subtotal"],
            inv["tax_amount"],
            inv["total_amount"],
            inv["status"],
            "; ".join(inv["flags"]),
        ])
        for item in inv["line_items"]:
            ws_items.append([
                inv["id"],
                inv["invoice_number"],
                inv["vendor_name"],
                item.get("description"),
                item.get("quantity"),
                item.get("unit_price"),
                item.get("line_total"),
            ])

    stream = io.BytesIO()
    wb.save(stream)
    stream.seek(0)

    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=invoices_export.xlsx"},
    )