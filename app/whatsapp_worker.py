import calendar
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from app.database import get_whatsapp_settings, list_invoices, save_whatsapp_settings

WHATSAPP_STATUS = {
    "last_sent_at": None,
    "last_error": None,
}


def normalize_phone(raw_phone: str) -> str:
    digits = "".join(ch for ch in (raw_phone or "") if ch.isdigit())
    if not digits:
        return ""
    if len(digits) == 10:
        return f"+91{digits}"
    if len(digits) == 11 and digits.startswith("0"):
        return f"+91{digits[1:]}"
    return f"+{digits}"


def build_monthly_summary(year: int | None = None, month: int | None = None) -> tuple[str, str]:
    now = datetime.now()
    y = year or now.year
    m = month or now.month
    month_key = f"{y}-{m:02d}"
    month_label = datetime(y, m, 1).strftime("%B %Y")

    all_invoices = list_invoices()
    monthly = [
        inv for inv in all_invoices
        if (inv.get("invoice_date") or "").startswith(month_key)
        or (inv.get("created_at") or "").startswith(month_key)
    ]

    approved = [i for i in monthly if i.get("status") == "approved"]
    review = [i for i in monthly if i.get("status") != "approved"]

    total_subtotal = sum(float(i.get("subtotal") or 0) for i in monthly)
    total_tax = sum(float(i.get("tax_amount") or 0) for i in monthly)
    total_grand = sum(float(i.get("total_amount") or 0) for i in monthly)

    # Group spend by vendor
    vendor_totals: dict[str, float] = {}
    for inv in monthly:
        v = (inv.get("vendor_name") or "Unknown Vendor").strip()
        vendor_totals[v] = vendor_totals.get(v, 0.0) + float(inv.get("total_amount") or 0)
    top_vendors = sorted(vendor_totals.items(), key=lambda x: x[1], reverse=True)[:8]

    lines = [
        f"*BillFlow AI — {month_label} Invoice Summary*",
        f"Generated: {now.strftime('%d %b %Y, %I:%M %p')}",
        "",
        f"*Total Bills:* {len(monthly)} ({len(approved)} Approved | {len(review)} Needs Review)",
        f"*Taxable Subtotal:* INR {total_subtotal:,.2f}",
        f"*Total GST:* INR {total_tax:,.2f}",
        f"*Grand Total:* INR {total_grand:,.2f}",
    ]

    if top_vendors:
        lines.append("")
        lines.append("*Vendor Breakdown:*")
        for vendor, amt in top_vendors:
            lines.append(f"• {vendor}: INR {amt:,.2f}")

    if monthly:
        lines.append("")
        lines.append("*Bills List:*")
        for inv in monthly[:15]:
            v = inv.get("vendor_name") or "Unknown"
            no = inv.get("invoice_number") or "N/A"
            dt = inv.get("invoice_date") or "—"
            amt = float(inv.get("total_amount") or 0)
            st = "OK" if inv.get("status") == "approved" else "REVIEW"
            lines.append(f"#{inv['id']} | {dt} | {v} ({no}) — INR {amt:,.2f} [{st}]")
        if len(monthly) > 15:
            lines.append(f"...and {len(monthly) - 15} more bill(s).")
    else:
        lines.append("")
        lines.append(f"No bills recorded for {month_label}.")

    return month_key, "\n".join(lines)


def send_whatsapp_summary(is_scheduled: bool = False) -> dict:
    cfg = get_whatsapp_settings()
    phone = normalize_phone(cfg.get("phone_number", ""))
    apikey = (cfg.get("api_key") or "").strip()

    if not phone:
        raise ValueError("WhatsApp phone number is not configured.")
    if not apikey:
        raise ValueError("CallMeBot API key is not configured.")

    month_key, message_text = build_monthly_summary()
    encoded_text = urllib.parse.quote(message_text)
    encoded_phone = urllib.parse.quote(phone)
    encoded_key = urllib.parse.quote(apikey)

    url = f"https://api.callmebot.com/whatsapp.php?phone={encoded_phone}&text={encoded_text}&apikey={encoded_key}"
    req = urllib.request.Request(url, headers={"User-Agent": "BillFlowAI/1.0"})

    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            if resp.status >= 400 or "error" in body.lower():
                raise RuntimeError(f"WhatsApp gateway response: {body[:200]}")

        WHATSAPP_STATUS["last_sent_at"] = datetime.now(timezone.utc).isoformat()
        WHATSAPP_STATUS["last_error"] = None
        if is_scheduled:
            save_whatsapp_settings({"last_sent_month": month_key})

        return {"ok": True, "month": month_key, "message": f"WhatsApp summary sent to {phone}!"}
    except Exception as exc:
        WHATSAPP_STATUS["last_error"] = str(exc)
        raise


def _scheduler_loop() -> None:
    while True:
        try:
            cfg = get_whatsapp_settings()
            if cfg.get("enabled") and cfg.get("phone_number") and cfg.get("api_key"):
                now = datetime.now()
                last_day = calendar.monthrange(now.year, now.month)[1]
                month_key = f"{now.year}-{now.month:02d}"
                send_hour = int(cfg.get("send_hour", 18))

                if (
                    now.day == last_day
                    and now.hour >= send_hour
                    and cfg.get("last_sent_month") != month_key
                ):
                    send_whatsapp_summary(is_scheduled=True)
        except Exception as exc:
            print(f"[WhatsApp Scheduler Error] {exc}")
        time.sleep(60)


def start_whatsapp_scheduler() -> None:
    t = threading.Thread(target=_scheduler_loop, daemon=True)
    t.start()