# Changelog

All notable changes to **GSTFlow** will be documented in this file.

## [1.0.0] - 2026-12-15

### Added
- **Core Platform**: FastAPI backend with SQLAlchemy 2.0 ORM, SQLite WAL database, Pydantic v2 validation, and Jinja2 + HTMX + Lucide enterprise UI (Light default + Dark theme toggle).
- **Authentication & Multi-Client Isolation**: Bcrypt password hashing, signed session cookies, Admin and Staff roles, `UserClientAccess` mapping, and strict backend enforcement of client-level data isolation across all HTML and API routes.
- **Document Processing & Extraction Engine**:
  - Safe file upload with extension, MIME type, magic-byte signature, and file size validation (`.pdf`, `.jpg`, `.jpeg`, `.png`).
  - PyMuPDF text extraction for digital PDFs and page-to-image rendering for scanned PDFs.
  - Pillow preprocessing and Tesseract OCR extraction for scanned PDFs and image invoices.
  - Structured regex/layout extraction returning strict Pydantic `ExtractedInvoiceData` with per-field confidence scores and optional offline-safe LLM adapter.
- **GST Validation Engine**:
  - Deterministic GSTIN validation (format, Indian state code, PAN segment, Mod-36 checksum).
  - Supplier state vs GSTIN prefix matching and Place of Supply interstate/intrastate classification.
  - CGST + SGST 50/50 split check, IGST vs CGST/SGST cross-check, declared GST rate validation, line-item and grand-total arithmetic checks, configurable rounding tolerance, duplicate invoice detection, and missing-field flags.
- **Review Queue & Audit Trail**:
  - Split-pane review workspace with page navigation, zoom controls, raw extracted text drawer, editable invoice fields, validation issue list, and approval gating on unresolved critical errors.
  - Immutable audit log recording login/logout, uploads, extraction, field-level edit diffs, approvals, rejections, exports, and user management.
- **Exports & Purchase Register**:
  - Approved-only default accounting CSV export via Pandas.
  - Tally-compatible Purchase Voucher XML export with configurable ledger names, XML escaping, debit/credit balance checks, and XSD structural validation via `lxml`.
  - Monthly Purchase Register with client, financial year, and month filters, supplier-wise summary, and CSV export.
- **Synthetic Dataset & Testing**:
  - Reproducible synthetic invoice generator (`scripts/generate_samples.py`) producing 160 PDF/image invoices across 4 clients, 3 financial years, and all 11 planted GST error categories with ground-truth JSON/CSV.
  - Automated Pytest suite covering GST rules, client isolation, uploads, OCR, review workflow, exports, and watched folder deduplication.
