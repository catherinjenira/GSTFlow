# GSTFlow — Multi-Client GST Invoice Inbox & Validation System

**GSTFlow** is a production-quality, multi-client GST purchase invoice inbox, document extraction, rule-based GST validation, human review, and accounting export application built for Chartered Accountant firms.

> **Disclaimer:** All sample clients, GSTINs, supplier entities, and 160 generated invoices in this repository are **100% synthetic** and created strictly for testing and demonstration. Automated arithmetic and GSTIN checks assist CA staff during review and do not by themselves establish full statutory GST compliance (such as GSTR-2B reconciliation or Section 17(5) ITC eligibility).

---

## Features

- **Multi-Client & Financial Year Isolation**: Manage multiple GST-registered clients across financial years (`2024-25`, `2025-26`, `2026-27`). Staff accounts are strictly isolated at the backend via `UserClientAccess`; staff cannot view or mutate unassigned clients via URL or API tampering.
- **Document Upload & Ingestion**: Drag-and-drop single and bulk upload for `PDF`, `JPG`, `JPEG`, and `PNG` invoices with extension, MIME type, magic-byte signature, and file-size validation. Includes an optional background watched-folder scanner with SHA-256 deduplication.
- **Hybrid Extraction Engine (Offline-First)**:
  - **Digital PDFs**: Direct text extraction via PyMuPDF (`pymupdf`).
  - **Scanned PDFs & Images**: Page rendering, Pillow contrast/resolution preprocessing, and Tesseract OCR (`pytesseract`).
  - **Strict Pydantic Output**: Per-field extracted values, confidence scores, provenance (`pdf_text`, `ocr`, `llm`, `missing`), and tabular line items. Optional LLM adapter is disabled by default; core extraction requires no API keys.
- **Deterministic GST Validation Engine**:
  - GSTIN format, valid state code (`01-38, 97`), PAN segment, and Mod-36 checksum validation.
  - Supplier GSTIN state vs declared supplier state and Place of Supply (intrastate vs interstate) detection.
  - CGST + SGST 50/50 split validation, IGST vs CGST/SGST cross-check, declared GST rate checks, line-item/grand-total arithmetic, configurable rounding tolerance, duplicate invoice detection, and missing-field alerts.
- **Split-Pane Human Review Queue**: Side-by-side document preview (page navigation + zoom + raw text drawer) and editable invoice form with validation explanations, suggested corrections, approval blocking while critical errors remain unresolved, and field-level diff audit logging.
- **Exports & Purchase Register**:
  - **CSV Export**: Approved invoices by default via Pandas.
  - **Tally XML Export**: Tally-compatible Purchase Voucher XML with configurable ledger names, XML escaping, debit/credit balance checks, and XSD structural validation via `lxml`. Note: Tally company configurations vary across firms; verify ledger names before import.
  - **Monthly Purchase Register**: Filter by client, financial year, and month with supplier-wise totals and CSV download.
- **Audit Trail & Live Dashboard**: Database-backed Overview KPIs, monthly processing chart, validation error distribution, client statistics, and immutable audit logs.

---

## Technology Stack

- **Backend**: Python 3.10+, FastAPI, SQLAlchemy 2.0 ORM, SQLite (WAL mode), Pydantic v2
- **Frontend**: Jinja2, HTML5, CSS3, Vanilla JS, HTMX, Lucide Icons (bundled locally)
- **Document Processing**: PyMuPDF, Pillow, Tesseract OCR (`pytesseract`), ReportLab (synthetic generator)
- **Exports & Validation**: Pandas, `lxml` (XML generation & XSD validation)
- **Testing**: Pytest, HTTPX

---

## System Requirements

- **OS**: Windows 11 / Windows 10 or Linux (Ubuntu 22.04+ / Debian)
- **Python**: 3.10 or higher
- **Tesseract OCR**: 5.x (required for scanned PDFs and JPG/PNG invoice OCR)
- **RAM / Disk**: 2 GB+ RAM, 500 MB free disk space

---

## Tesseract Installation & Configuration

### Windows
1. Install via `winget`:
   ```powershell
   winget install --id UB-Mannheim.TesseractOCR --silent --accept-package-agreements --accept-source-agreements
   ```
   Or download the official installer from UB-Mannheim Tesseract GitHub releases and install to `C:\Program Files\Tesseract-OCR\`.
2. GSTFlow automatically detects `C:\Program Files\Tesseract-OCR\tesseract.exe`. If installed elsewhere, set `TESSERACT_CMD` in `.env`:
   ```env
   TESSERACT_CMD=C:\Custom\Path\tesseract.exe
   ```

### Linux (Ubuntu / Debian)
```bash
sudo apt-get update
sudo apt-get install -y tesseract-ocr tesseract-ocr-eng
```

---

## Installation

### Windows (One-Step Script)
If you extracted `GSTFlow-v1.0.0.zip`, open a terminal inside the `GSTFlow-v1.0.0\source` folder (or the cloned repository root):
```bat
cd GSTFlow-v1.0.0\source
install.bat
```
`install.bat` creates `venv\`, installs `requirements.txt`, copies `.env.example` to `.env`, initializes the SQLite database (`scripts\init_db.py`), generates 160 synthetic invoices if absent (`scripts\generate_samples.py`), and loads a 16-invoice starter batch (`scripts\seed_demo_invoices.py`) so the Dashboard, Review Queue, and Exports work immediately.

### Linux / Manual Setup
```bash
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
python scripts/init_db.py
python scripts/generate_samples.py --count 160 --seed 42
```

---

## Environment Configuration

Copy `.env.example` to `.env` and adjust as needed (never commit real secrets):

- `SECRET_KEY`: Random string used to sign session cookies.
- `DATABASE_URL`: SQLite path (default `sqlite:///./storage/gstflow.db`).
- `MAX_UPLOAD_SIZE_MB`: Maximum upload size per file (default `15`).
- `TESSERACT_CMD`: Optional explicit path to `tesseract` executable.
- `ROUNDING_TOLERANCE` / `TAX_TOLERANCE`: Configurable GST validation tolerances in INR.
- `WATCHED_FOLDER_ENABLED` / `WATCHED_FOLDER_PATH`: Optional background folder ingestion.
- `LLM_ENABLED`: Set `false` by default; optional OpenAI-compatible/Ollama fallback.

---

## Database Initialization & Sample Data Generation

Initialize or re-seed tables and demo users:
```bash
python scripts/init_db.py
```

Regenerate the reproducible 160-invoice synthetic dataset (`sample_data/invoices/`, `ground_truth.json`, `ground_truth.csv`):
```bash
python scripts/generate_samples.py --count 160 --seed 42
```

Evaluate extraction accuracy and error detection across all 160 synthetic invoices:
```bash
python scripts/evaluate_extraction.py
```

---

## Starting the Application

### Windows
```bat
run.bat
```

### Linux / Direct Uvicorn
```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Docker (Recommended Portable Deployment)

GSTFlow includes a self-contained [Dockerfile](Dockerfile), `.dockerignore`, `docker-entrypoint.sh`, and [docker-compose.yml](docker-compose.yml) with Python 3.10, Tesseract OCR, SQLite initialization, and the 16-invoice starter dataset pre-configured.

**Option A — Docker Compose (Recommended):**
```bash
docker compose up --build
```

**Option B — Standalone `docker build` & `docker run`:**
```bash
docker build -t gstflow:1.0.0 .
docker run -d --name gstflow -p 8000:8000 -v gstflow_storage:/app/storage gstflow:1.0.0
```
On first startup, the container automatically runs `scripts/init_db.py` and `scripts/seed_demo_invoices.py`, then starts Uvicorn on port `8000` (with `/health` check). Open **http://127.0.0.1:8000** in your browser.

**Sharing the Built Image Offline (`.tar`):**
```bash
docker save -o gstflow-v1.0.0-docker.tar gstflow:1.0.0
# On another machine:
docker load -i gstflow-v1.0.0-docker.tar
docker run -d -p 8000:8000 -v gstflow_storage:/app/storage gstflow:1.0.0
```

### Cloud Hosting Note (Why Not Vercel)
GSTFlow cannot be deployed directly to **Vercel Serverless Functions** because:
1. **Bundle size**: Installed Python dependencies (`PyMuPDF`, `Pandas`, `NumPy`, `Pillow`, `lxml`, `ReportLab`, `FastAPI`) total ~250 MB unzipped, hitting/exceeding Vercel's 250 MB serverless function limit.
2. **System binaries**: Vercel's Python serverless runtime does not include `tesseract-ocr` for scanned PDF/image OCR.
3. **Storage**: Vercel serverless filesystems are read-only outside `/tmp`, preventing persistent SQLite (`storage/gstflow.db`) and uploaded invoice storage.

To host GSTFlow in the cloud, deploy the included `Dockerfile` on any container platform with persistent disk support (such as **Render**, **Railway**, **Fly.io**, or a VPS).

---

## Default Demo Credentials

| Username | Password | Role | Client Scope |
|---|---|---|---|
| `admin` | `Admin@1234` | `admin` | All clients + Settings & User Management |
| `staff_west` | `Staff@1234` | `staff` | Meridian Precision (MH) & Indraprastha Retail (DL) only |
| `staff_south` | `Staff@1234` | `staff` | Kaveri Cloud (KA) & Coromandel Traders (TN) only |

---

## Usage Guide

### Uploading Invoices
1. Navigate to **Invoice Inbox**.
2. Select the target **Client** and **Financial Year**.
3. Drag and drop PDF, JPG, JPEG, or PNG files (single or bulk) and click **Upload & Process Invoices**.

### Reviewing Invoices
1. Open **Review Queue** (red badge shows pending items).
2. Click **Open Review** on any invoice to view the document preview (with page navigation & zoom) on the left and editable fields + validation issues on the right.
3. Correct any flagged fields (GSTIN, dates, taxable value, CGST/SGST/IGST, total) and click **Save & Re-validate**.
4. Once `0` critical errors remain, click **Approve Invoice** (or **Reject** with a reason). Every field edit is recorded in **Audit Logs**.

### Exporting CSV, Tally XML & Purchase Register
- **CSV Export**: Go to **Exports** -> **Download Approved CSV** (exports approved invoices only by default).
- **Tally XML**: Go to **Exports** -> configure Purchase/Tax/Round-Off ledger names -> click **Generate & Download Tally XML**.
- **Monthly Purchase Register**: Go to **Purchase Register**, filter by Client, Financial Year, and Month, inspect supplier-wise totals, and download CSV.

---

## Running Tests

```bash
pytest -v tests
```

---

## Troubleshooting

- **OCR returns empty or fails with `OCRUnavailableError`**: Verify Tesseract is installed (`tesseract --version`) or set `TESSERACT_CMD` in `.env`. Check `/health` or **Settings** for live OCR detection status.
- **Approval button is disabled**: One or more `Critical` GST validation errors remain unresolved. Inspect the **GST Validation Results** table on the right side of the review screen.
- **403 Forbidden on client/invoice**: You are logged in as a `staff` user not assigned to that client. Sign in as `admin` or assign the client in **Settings**.

---

## Security Notes

- Passwords are hashed with `bcrypt`.
- Client isolation is enforced server-side on every client, invoice, document file/page, review, and export endpoint.
- Audit logs are append-only; staff users have no edit or delete endpoints for audit history.
- Change `SECRET_KEY` and demo user passwords before any non-local deployment.

---

## Uninstallation

1. Stop the GSTFlow server.
2. Delete the `GSTFlow` directory (or remove Docker containers/volumes via `docker compose down -v`).
