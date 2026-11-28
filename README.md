# BillFlow AI — 100% Local AI Invoice Automation

An offline-first invoice extraction and accounts-payable automation dashboard built with FastAPI, SQLite, PyMuPDF, and Ollama (qwen2.5vl:3b).

## Key Features
- **100% Local Vision AI:** Financial documents never leave the local machine.
- **Automated Email Intake:** Background IMAP worker polls Gmail/Zoho inboxes for unread PDF/image bills and imports attachments automatically.
- **GST & Math Validation:** Extracts Supplier/Buyer GSTIN, line items, taxable subtotal, and GST with math-mismatch flagging and GSTIN fallback.
- **Split-Screen Verification & Excel Export:** Side-by-side document viewer with multi-sheet .xlsx export (*Invoices Summary* + *Line Items*).
- **Month-End Summary:** Automated monthly spend breakdown and WhatsApp summary generator.

## Setup & Run (Windows)
1. Install Python 3.11+ and [Ollama](https://ollama.com/), then pull the vision model: ollama pull qwen2.5vl:3b
2. Create a virtual environment and install dependencies: pip install -r requirements.txt
3. Double-click Start_BillFlow.bat to launch the server and open http://127.0.0.1:8000.
