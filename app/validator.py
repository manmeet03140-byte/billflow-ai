from typing import List, Tuple
from app.schemas import InvoiceData

PLACEHOLDERS = {"", "null", "none", "n/a", "na", "-"}


def _clean_str(val: str | None, upper: bool = False) -> str | None:
    if val is None:
        return None
    cleaned = val.strip()
    if cleaned.lower() in PLACEHOLDERS:
        return None
    return cleaned.upper() if upper else cleaned


def normalize_invoice(data: InvoiceData) -> InvoiceData:
    data.vendor_name = _clean_str(data.vendor_name)
    data.vendor_tax_id = _clean_str(data.vendor_tax_id, upper=True)
    data.buyer_tax_id = _clean_str(data.buyer_tax_id, upper=True)
    data.invoice_number = _clean_str(data.invoice_number)
    data.invoice_date = _clean_str(data.invoice_date)
    data.currency = _clean_str(data.currency, upper=True) or "INR"

    # Rule: If invoice number is missing, enter the GST number instead
    if not data.invoice_number:
        data.invoice_number = data.vendor_tax_id or data.buyer_tax_id

    # Recover missing summary totals when the other two figures are present
    if data.subtotal is None and data.total_amount is not None and data.tax_amount is not None:
        if data.total_amount >= data.tax_amount:
            data.subtotal = round(data.total_amount - data.tax_amount, 2)

    if data.tax_amount is None and data.subtotal is not None and data.total_amount is not None:
        if data.total_amount >= data.subtotal:
            data.tax_amount = round(data.total_amount - data.subtotal, 2)

    if data.total_amount is None and data.subtotal is not None and data.tax_amount is not None:
        data.total_amount = round(data.subtotal + data.tax_amount, 2)

    if data.total_amount is None and data.line_items:
        data.total_amount = round(sum(item.line_total for item in data.line_items), 2)

    return data


def validate_invoice(data: InvoiceData, tolerance: float = 2.0) -> Tuple[str, List[str]]:
    data = normalize_invoice(data)
    flags: List[str] = []

    if not data.vendor_name:
        flags.append("Missing vendor name")
    if not data.vendor_tax_id:
        flags.append("Missing supplier GSTIN")
    if not data.invoice_number:
        flags.append("Missing invoice number & GSTIN")
    if not data.invoice_date:
        flags.append("Missing invoice date")
    if data.total_amount is None:
        flags.append("Missing grand total")

    items_sum = round(sum(item.line_total for item in data.line_items), 2) if data.line_items else None

    if items_sum is not None and data.subtotal is not None:
        if abs(items_sum - data.subtotal) > tolerance and abs(items_sum - (data.total_amount or 0.0)) > tolerance:
            flags.append(f"Line items ({items_sum}) != subtotal ({data.subtotal}) or total ({data.total_amount})")

    if data.subtotal is not None and data.tax_amount is not None and data.total_amount is not None:
        calculated_total = round(data.subtotal + data.tax_amount, 2)
        if abs(calculated_total - data.total_amount) > tolerance:
            flags.append(f"Subtotal + tax ({calculated_total}) != total ({data.total_amount})")

    if items_sum is not None and data.subtotal is None and data.total_amount is not None:
        expected = round(items_sum + (data.tax_amount or 0.0), 2)
        if abs(expected - data.total_amount) > tolerance:
            flags.append(f"Line items ({items_sum}) != total ({data.total_amount}) — verify tax/GST")

    status = "approved" if not flags else "needs_review"
    return status, flags