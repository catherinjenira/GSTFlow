"""Review workflow service: field editing, audit diff tracking, approval, and rejection."""

from datetime import datetime
from typing import Any, Optional
from sqlalchemy.orm import Session

from app.models.invoice import Invoice, InvoiceLineItem, ReviewAction
from app.models.user import User, utcnow
from app.schemas.invoice import InvoiceUpdateRequest
from app.services.audit_service import log_audit
from app.services.gst_constants import GST_STATE_CODES, resolve_state_code
from app.services.invoice_service import revalidate_invoice


EDITABLE_INVOICE_FIELDS = [
    "supplier_name",
    "supplier_gstin",
    "supplier_state",
    "supplier_state_code",
    "buyer_name",
    "buyer_gstin",
    "invoice_number",
    "place_of_supply",
    "place_of_supply_code",
    "taxable_value",
    "cgst_amount",
    "sgst_amount",
    "igst_amount",
    "cess_amount",
    "discount_amount",
    "round_off",
    "total_amount",
    "declared_gst_rate",
    "review_comments",
]


def _normalize_str(val: Optional[str]) -> Optional[str]:
    if val is None:
        return None
    s = val.strip()
    return s if s else None


def update_invoice_from_review(
    db: Session,
    *,
    invoice: Invoice,
    payload: InvoiceUpdateRequest,
    user: User,
    ip_address: Optional[str] = None,
) -> Invoice:
    """Apply manual edits to an invoice, log each changed field, and re-run validation."""
    prev_status = invoice.status
    changed_fields: list[str] = []

    # Handle invoice_date separately (string -> Date)
    old_date_str = invoice.invoice_date.isoformat() if invoice.invoice_date else None
    new_date_str = _normalize_str(payload.invoice_date)
    if new_date_str != old_date_str:
        if new_date_str:
            try:
                parsed = datetime.strptime(new_date_str, "%Y-%m-%d").date()
                invoice.invoice_date = parsed
                invoice.invoice_date_raw = new_date_str
            except ValueError as exc:
                raise ValueError("Invoice date must be in YYYY-MM-DD format.") from exc
        else:
            invoice.invoice_date = None
            invoice.invoice_date_raw = None

        log_audit(
            db,
            action="invoice_field_edit",
            entity_type="invoice",
            entity_id=invoice.id,
            user=user,
            client_id=invoice.client_id,
            field_name="invoice_date",
            old_value=old_date_str,
            new_value=new_date_str,
            ip_address=ip_address,
        )
        changed_fields.append("invoice_date")

    for field in EDITABLE_INVOICE_FIELDS:
        new_val: Any = getattr(payload, field)
        if isinstance(new_val, str):
            new_val = _normalize_str(new_val)
        if field in {"supplier_gstin", "buyer_gstin"} and new_val:
            new_val = new_val.upper()

        old_val = getattr(invoice, field)
        if isinstance(old_val, float) and new_val is not None:
            new_val = round(float(new_val), 2)
            if abs(old_val - new_val) < 1e-6:
                continue
        elif old_val == new_val:
            continue

        setattr(invoice, field, new_val)
        log_audit(
            db,
            action="invoice_field_edit",
            entity_type="invoice",
            entity_id=invoice.id,
            user=user,
            client_id=invoice.client_id,
            field_name=field,
            old_value=old_val,
            new_value=new_val,
            ip_address=ip_address,
        )
        changed_fields.append(field)

    # Auto-sync state codes if state names updated without explicit code
    if invoice.supplier_state and not payload.supplier_state_code:
        resolved = resolve_state_code(invoice.supplier_state)
        if resolved:
            invoice.supplier_state_code = resolved
    if invoice.place_of_supply and not payload.place_of_supply_code:
        resolved_pos = resolve_state_code(invoice.place_of_supply)
        if resolved_pos:
            invoice.place_of_supply_code = resolved_pos
            invoice.place_of_supply = GST_STATE_CODES.get(resolved_pos, invoice.place_of_supply)

    if payload.line_items is not None:
        db.query(InvoiceLineItem).filter(InvoiceLineItem.invoice_id == invoice.id).delete()
        for idx, item in enumerate(payload.line_items, start=1):
            db.add(
                InvoiceLineItem(
                    invoice_id=invoice.id,
                    line_number=item.line_number or idx,
                    description=item.description,
                    hsn_sac=item.hsn_sac,
                    quantity=item.quantity,
                    unit_price=item.unit_price,
                    taxable_amount=item.taxable_amount,
                    gst_rate=item.gst_rate,
                    tax_amount=item.tax_amount,
                )
            )
        log_audit(
            db,
            action="invoice_field_edit",
            entity_type="invoice",
            entity_id=invoice.id,
            user=user,
            client_id=invoice.client_id,
            field_name="line_items",
            new_value=f"{len(payload.line_items)} line item(s)",
            ip_address=ip_address,
        )
        changed_fields.append("line_items")

    db.commit()
    report = revalidate_invoice(db, invoice)

    db.add(
        ReviewAction(
            invoice_id=invoice.id,
            user_id=user.id,
            action="save_edits",
            previous_status=prev_status,
            new_status=invoice.status,
            comments=payload.review_comments or (f"Updated: {', '.join(changed_fields)}" if changed_fields else "Re-validated"),
        )
    )
    db.commit()
    db.refresh(invoice)
    return invoice


def approve_invoice(
    db: Session,
    *,
    invoice: Invoice,
    user: User,
    comments: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> Invoice:
    """Re-validate and approve invoice if zero critical validation errors remain."""
    prev_status = invoice.status
    report = revalidate_invoice(db, invoice)
    if report.critical_count > 0:
        raise ValueError(
            f"Cannot approve invoice while {report.critical_count} critical validation error(s) remain unresolved."
        )

    invoice.status = "Approved"
    invoice.reviewed_by = user.id
    invoice.reviewed_at = utcnow()
    if comments:
        invoice.review_comments = comments.strip()
    if invoice.document:
        invoice.document.status = "Approved"

    db.add(
        ReviewAction(
            invoice_id=invoice.id,
            user_id=user.id,
            action="approve",
            previous_status=prev_status,
            new_status="Approved",
            comments=comments,
        )
    )
    log_audit(
        db,
        action="invoice_approved",
        entity_type="invoice",
        entity_id=invoice.id,
        user=user,
        client_id=invoice.client_id,
        field_name="status",
        old_value=prev_status,
        new_value="Approved",
        details=comments or "Invoice approved after GST validation.",
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(invoice)
    return invoice


def reject_invoice(
    db: Session,
    *,
    invoice: Invoice,
    user: User,
    comments: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> Invoice:
    """Reject an invoice with optional review reason."""
    prev_status = invoice.status
    invoice.status = "Rejected"
    invoice.reviewed_by = user.id
    invoice.reviewed_at = utcnow()
    if comments:
        invoice.review_comments = comments.strip()
    if invoice.document:
        invoice.document.status = "Rejected"

    db.add(
        ReviewAction(
            invoice_id=invoice.id,
            user_id=user.id,
            action="reject",
            previous_status=prev_status,
            new_status="Rejected",
            comments=comments,
        )
    )
    log_audit(
        db,
        action="invoice_rejected",
        entity_type="invoice",
        entity_id=invoice.id,
        user=user,
        client_id=invoice.client_id,
        field_name="status",
        old_value=prev_status,
        new_value="Rejected",
        details=comments or "Invoice rejected during review.",
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(invoice)
    return invoice
