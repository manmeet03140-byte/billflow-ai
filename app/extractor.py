from pathlib import Path
import pymupdf
from ollama import chat
from app.schemas import InvoiceData

SYSTEM_PROMPT = """
Extract structured billing data from the attached Indian GST invoice or receipt image(s).
Follow these rules strictly:
1. vendor_name: The Seller / Supplier company name printed at the very top header (NEVER the Bill To / Ship To customer).
2. vendor_tax_id: The 15-character Supplier GSTIN printed at the top header near the seller name (NOT the Bill To customer GSTIN).
3. buyer_tax_id: The Customer / Bill To GSTIN if shown in the buyer section, otherwise null.
4. invoice_number: Check the top-right metadata box labeled "Inv. No.", "# Inv. No.", "Invoice No.", or "Bill No.". If no invoice number exists on the bill, return null.
5. invoice_date: Check the top-right metadata box labeled "Inv. Date", "Invoice Date", or "Dated". Convert DD-MM-YY or DD-MM-YYYY (e.g. 10-01-25 -> 2025-01-10) into YYYY-MM-DD.
6. line_items: Extract every item row. "line_total" MUST be the rightmost final row Total (including GST), NOT the Rate, Taxable, or GST Amt column.
7. subtotal: Look at the "Sub-Total" row or summary table for total Taxable Value / Sub-Total before GST (for example, 32898).
8. tax_amount: Look at the summary table for total GST amount (sum of CGST Amt + SGST Amt + IGST Amt, or total GST Amt).
9. total_amount: Look at the bottom-right summary box for "Total Amount" or "Grand Total" (after GST and round-off).
- Never guess missing values; return null if unreadable or absent.
"""


def _find_content_clip(page: pymupdf.Page) -> pymupdf.Rect:
    thumb = page.get_pixmap(dpi=72, alpha=False)
    w, h, n = thumb.width, thumb.height, thumb.n
    if w < 100 or h < 100 or n < 3:
        return page.rect

    samples = memoryview(thumb.samples)

    def px(x: int, y: int) -> tuple[int, int, int]:
        idx = (y * w + x) * n
        return samples[idx], samples[idx + 1], samples[idx + 2]

    corners = [px(0, 0), px(w - 1, 0), px(0, h - 1), px(w - 1, h - 1)]
    bg = corners[0]
    if any(max(abs(c[i] - bg[i]) for i in range(3)) > 15 for c in corners[1:]):
        return page.rect

    min_x, min_y, max_x, max_y = w, h, 0, 0
    found = False
    for y in range(0, h, 3):
        row_off = y * w * n
        for x in range(0, w, 3):
            idx = row_off + x * n
            if (
                abs(samples[idx] - bg[0]) > 20
                or abs(samples[idx + 1] - bg[1]) > 20
                or abs(samples[idx + 2] - bg[2]) > 20
            ):
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
                found = True

    if not found or (max_x - min_x) < w * 0.25 or (max_y - min_y) < h * 0.25:
        return page.rect

    pad = 12
    min_x = max(0, min_x - pad)
    min_y = max(0, min_y - pad)
    max_x = min(w, max_x + pad)
    max_y = min(h, max_y + pad)

    sx = page.rect.width / w
    sy = page.rect.height / h
    return pymupdf.Rect(min_x * sx, min_y * sy, max_x * sx, max_y * sy)


def _prepare_images(file_path: str) -> list[bytes]:
    path = Path(file_path)
    doc = pymupdf.open(file_path)
    images: list[bytes] = []
    try:
        is_pdf = path.suffix.lower() == ".pdf"
        for page in doc:
            if is_pdf:
                pix = page.get_pixmap(dpi=200)
            else:
                clip = _find_content_clip(page)
                max_side = max(clip.width, clip.height)
                scale = min(2.5, 2200 / max_side) if max_side > 0 else 1.0
                pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip)
            images.append(pix.tobytes("png"))
    finally:
        doc.close()
    return images


def extract_invoice(file_path: str) -> InvoiceData:
    images = _prepare_images(file_path)
    response = chat(
        model="qwen2.5vl:3b",
        messages=[
            {
                "role": "user",
                "content": SYSTEM_PROMPT,
                "images": images,
            }
        ],
        format=InvoiceData.model_json_schema(),
        options={
            "temperature": 0,
            "num_ctx": 12288,
        },
    )
    return InvoiceData.model_validate_json(response.message.content)