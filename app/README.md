# BillFlow AI — 100% Local AI Invoice Automation

An offline-first invoice extraction and accounts-payable automation dashboard built for Indian wholesale, retail, and accounting workflows.

## Key Features
- **100% Local Vision AI:** Powered by FastAPI, PyMuPDF, and Ollama (`qwen2.5vl:3b`) — sensitive financial bills never leave the local machine.
- **Automated Email Intake:** Background IMAP worker polls Gmail/Zoho inboxes for unread PDF/image bills, skips tiny email signatures, and imports attachments automatically.
- **GST & Math Validation:** Extracts Supplier/Buyer GSTIN, line items, taxable subtotal, and GST; flags math mismatches and falls back to GSTIN when invoice numbers are missing.
- **SHA-256 Deduplication:** Prevents duplicate bill uploads across both manual drag-and-drop and email ingestion.
- **Split-Screen Verification & Excel Export:** Side-by-side document viewer with one-click approval and multi-sheet `.xlsx` export (*Invoices Summary* + *Line Items*).
- **Month-End Summary:** Automated monthly spend breakdown and WhatsApp/summary generator.

## Setup & Run (Windows)
1. Install [Python 3.11+](https://www.python.org/) and [Ollama](https://ollama.com/).
2. Run `Install_BillFlow.bat` once to create the virtual environment, install dependencies, and pull `qwen2.5vl:3b`.
3. Double-click `Start_BillFlow.bat` to launch the local AI engine and open the dashboard at `http://127.0.0.1:8000`.