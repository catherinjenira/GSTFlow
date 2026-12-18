"""Document upload, storage, extraction orchestration, and validation persistence."""

from datetime import datetime
import hashlib
import json
import logging
from pathlib import Path
from typing import Optional
import uuid

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.client import Client, FinancialYear
from app.models.invoice import Document, Invoice, InvoiceLineItem, ValidationResult
from app.models.user import User
from app.schemas.validation import ValidationReport
from app.services.audit_service import log_audit
from app.services.extraction import extract_invoice_from_file
from app.services.gst_constants import GST_STATE_CODES
from app.services.gst_validator import validate_invoice_record

logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}
ALLOWED_MIMES = {
    ".pdf": {"application/pdf", "application/x-pdf", "application/octet-stream"},
    ".jpg": {"image/jpeg", "image/jpg", "image/pjpeg", "application/octet-stream"},
    ".jpeg": {"image/jpeg", "image/jpg", "image/pjpeg", "application/octet-stream"},
    ".png": {"image/png", "application/x-png", "application/octet-stream"},
}


def validate_magic_bytes(ext: str, content: bytes) -> bool:
    """Verify file signature matches declared extension."""
    if ext == ".pdf":
        return content.lstrip()[:5] == b"%PDF-"
    if ext in {".jpg", ".jpeg"}:
        return len(content) >= 3 and content[:3] == b"\xff\xd8\xff"
    if ext == ".png":
        return len(content) >= 8 and content[:8] == b"\x89PNG\r\n\x1a\n"
    return False


def persist_validation_results(db: Session, invoice: Invoice, report: ValidationReport) -> None:
    """Replace validation result rows for an invoice and update summary counts."""
    db.query(ValidationResult).filter(ValidationResult.invoice_id == invoice.id).delete()
    for issue in report.results:
        db.add(
            ValidationResult(
                invoice_id=invoice.id,
                rule_id=issue.rule_id,
                category=issue.category,
                field_name=issue.field_name,
                severity=issue.severity,
                passed=issue.passed,
                actual_value=issue.actual_value,
                expected_value=issue.expected_value,
                message=issue.message,
                suggested_correction=issue.suggested_correction,
            )
        )
    invoice.critical_error_count = report.critical_count
    invoice.warning_count = report.warning_count
    invoice.validation_summary = report.summary


def revalidate_invoice(db: Session, invoice: Invoice, *, preserve_final_status: bool = False) -> ValidationReport:
    """Run GST validation engine on an invoice and update its status."""
    report = validate_invoice_record(db, invoice)
    persist_validation_results(db, invoice, report)

    if not preserve_final_status or invoice.status not in {"Approved", "Rejected"}:
        low_conf = (
            invoice.document is not None
            and invoice.document.extraction_confidence is not None
            and invoice.document.extraction_confidence < 0.78
        )
        if report.critical_count > 0 or report.warning_count > 0 or low_conf:
            new_status = "Needs Review"
        else:
            new_status = "Extracted"
        invoice.status = new_status
        if invoice.document:
            invoice.document.status = new_status

    db.commit()
    db.refresh(invoice)
    return report


def process_saved_document(
    db: Session,
    *,
    client: Client,
    financial_year: FinancialYear,
    stored_path: Path,
    original_filename: str,
    stored_filename: str,
    ext: str,
    mime_type: str,
    file_size: int,
    file_hash: str,
    user: Optional[User] = None,
    source: str = "upload",
    ip_address: Optional[str] = None,
) -> Document:
    """Create Document record, run extraction, persist Invoice + line items, and validate."""
    settings = get_settings()
    try:
        rel_path = stored_path.relative_to(Path(settings.UPLOAD_DIR)).as_posix()
    except ValueError:
        rel_path = stored_path.name

    doc = Document(
        client_id=client.id,
        financial_year_id=financial_year.id,
        uploaded_by=user.id if user else None,
        original_filename=original_filename,
        stored_filename=stored_filename,
        file_path=rel_path,
        file_extension=ext,
        mime_type=mime_type,
        file_size=file_size,
        file_hash=file_hash,
        source=source,
        status="Uploaded",
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    log_audit(
        db,
        action="document_upload",
        entity_type="document",
        entity_id=doc.id,
        user=user,
        client_id=client.id,
        details=f"Uploaded '{original_filename}' ({file_size} bytes, source={source})",
        ip_address=ip_address,
        commit=True,
    )

    doc.status = "Processing"
    db.commit()

    try:
        raw_text, page_count, extracted = extract_invoice_from_file(
            stored_path, client_gstin=client.gstin
        )
        doc.raw_text = raw_text
        doc.page_count = page_count
        doc.extraction_method = extracted.extraction_method
        doc.extraction_confidence = extracted.overall_confidence

        parsed_date = None
        if extracted.invoice_date:
            try:
                parsed_date = datetime.strptime(extracted.invoice_date, "%Y-%m-%d").date()
            except ValueError:
                parsed_date = None

        sup_state_code = extracted.supplier_state_code
        if not sup_state_code and extracted.supplier_gstin and len(extracted.supplier_gstin) >= 2:
            prefix = extracted.supplier_gstin[:2]
            if prefix in GST_STATE_CODES and not extracted.supplier_state:
                sup_state_code = prefix

        invoice = Invoice(
            document_id=doc.id,
            client_id=client.id,
            financial_year_id=financial_year.id,
            supplier_name=extracted.supplier_name,
            supplier_gstin=extracted.supplier_gstin,
            supplier_state=extracted.supplier_state,
            supplier_state_code=sup_state_code,
            buyer_name=extracted.buyer_name or client.name,
            buyer_gstin=extracted.buyer_gstin,
            invoice_number=extracted.invoice_number,
            invoice_date=parsed_date,
            invoice_date_raw=extracted.invoice_date_raw,
            financial_year_label=extracted.financial_year or financial_year.label,
            place_of_supply=extracted.place_of_supply,
            place_of_supply_code=extracted.place_of_supply_code,
            taxable_value=extracted.taxable_value,
            cgst_amount=extracted.cgst_amount or 0.0,
            sgst_amount=extracted.sgst_amount or 0.0,
            igst_amount=extracted.igst_amount or 0.0,
            cess_amount=extracted.cess_amount or 0.0,
            discount_amount=extracted.discount_amount or 0.0,
            round_off=extracted.round_off or 0.0,
            total_amount=extracted.total_amount,
            declared_gst_rate=extracted.declared_gst_rate,
            extraction_metadata_json=json.dumps(
                {k: v.model_dump() for k, v in extracted.fields_meta.items()}
            ),
            status="Extracted",
        )
        db.add(invoice)
        db.flush()

        for item in extracted.line_items:
            db.add(
                InvoiceLineItem(
                    invoice_id=invoice.id,
                    line_number=item.line_number,
                    description=item.description,
                    hsn_sac=item.hsn_sac,
                    quantity=item.quantity,
                    unit_price=item.unit_price,
                    taxable_amount=item.taxable_amount,
                    gst_rate=item.gst_rate,
                    tax_amount=item.tax_amount,
                    cgst_amount=item.cgst_amount,
                    sgst_amount=item.sgst_amount,
                    igst_amount=item.igst_amount,
                )
            )

        doc.status = "Extracted"
        db.commit()
        db.refresh(invoice)

        log_audit(
            db,
            action="document_extracted",
            entity_type="invoice",
            entity_id=invoice.id,
            user=user,
            client_id=client.id,
            details=(
                f"Extracted invoice '{invoice.invoice_number or 'N/A'}' via {extracted.extraction_method} "
                f"(confidence={extracted.overall_confidence:.0%})"
            ),
            ip_address=ip_address,
            commit=True,
        )

        report = revalidate_invoice(db, invoice)
        log_audit(
            db,
            action="invoice_validated",
            entity_type="invoice",
            entity_id=invoice.id,
            user=user,
            client_id=client.id,
            details=report.summary,
            ip_address=ip_address,
            commit=True,
        )

    except Exception as exc:
        logger.exception("Document processing failed for doc_id=%s", doc.id)
        doc.status = "Failed"
        doc.error_message = str(exc)[:1000]
        db.commit()
        log_audit(
            db,
            action="document_failed",
            entity_type="document",
            entity_id=doc.id,
            user=user,
            client_id=client.id,
            details=f"Processing failed: {str(exc)[:300]}",
            ip_address=ip_address,
            commit=True,
        )

    db.refresh(doc)
    return doc


async def handle_uploaded_file(
    db: Session,
    *,
    upload: UploadFile,
    client: Client,
    financial_year: FinancialYear,
    user: User,
    ip_address: Optional[str] = None,
) -> Document:
    """Validate uploaded file (extension, MIME, magic bytes, size), save safely, and process."""
    settings = get_settings()
    orig_name = Path(upload.filename or "invoice").name
    ext = Path(orig_name).suffix.lower()

    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(f"Unsupported file type '{ext}'. Allowed: PDF, JPG, JPEG, PNG.")

    declared_mime = (upload.content_type or "application/octet-stream").lower().split(";")[0].strip()
    if declared_mime not in ALLOWED_MIMES[ext]:
        raise ValueError(f"Invalid MIME type '{declared_mime}' for extension '{ext}'.")

    content = await upload.read()
    if not content:
        raise ValueError("Uploaded file is empty.")
    if len(content) > settings.max_upload_bytes:
        raise ValueError(f"File exceeds maximum limit of {settings.MAX_UPLOAD_SIZE_MB} MB.")
    if not validate_magic_bytes(ext, content):
        raise ValueError(f"File signature does not match {ext.upper()} format.")

    file_hash = hashlib.sha256(content).hexdigest()
    stored_filename = f"{uuid.uuid4().hex}{ext}"
    client_dir = Path(settings.UPLOAD_DIR) / f"client_{client.id}"
    client_dir.mkdir(parents=True, exist_ok=True)
    stored_path = client_dir / stored_filename
    stored_path.write_bytes(content)

    return process_saved_document(
        db,
        client=client,
        financial_year=financial_year,
        stored_path=stored_path,
        original_filename=orig_name,
        stored_filename=stored_filename,
        ext=ext,
        mime_type=declared_mime,
        file_size=len(content),
        file_hash=file_hash,
        user=user,
        source="upload",
        ip_address=ip_address,
    )
