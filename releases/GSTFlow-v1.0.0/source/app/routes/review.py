"""Review Queue and split-pane Invoice Review & Approval routes."""

import json
from typing import Optional
from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models.invoice import Document, Invoice, ReviewAction
from app.models.user import User
from app.routes.deps import build_base_context, templates
from app.schemas.invoice import InvoiceLineItemUpdate, InvoiceUpdateRequest
from app.services.auth_service import (
    get_accessible_client_ids,
    get_current_user,
    verify_client_access,
)
from app.services.invoice_service import revalidate_invoice
from app.services.review_service import approve_invoice, reject_invoice, update_invoice_from_review

router = APIRouter()


@router.get("/review")
def review_queue_page(
    request: Request,
    status_filter: str = "Needs Review",
    q: str = "",
    client_id: Optional[str] = None,
    fy_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ctx = build_base_context(
        request,
        db,
        current_user,
        active_nav="review",
        page_title="Review Queue",
        client_id_param=client_id,
        fy_id_param=fy_id,
        search_query=q,
    )
    allowed_ids = get_accessible_client_ids(db, current_user)
    sel_cid = ctx["selected_client_id"]
    sel_fy = ctx["selected_fy_id"]

    inv_q = db.query(Invoice).options(
        joinedload(Invoice.client),
        joinedload(Invoice.financial_year),
        joinedload(Invoice.document),
    )
    if allowed_ids is not None:
        if allowed_ids:
            inv_q = inv_q.filter(Invoice.client_id.in_(allowed_ids))
        else:
            inv_q = inv_q.filter(False)
    if sel_cid:
        inv_q = inv_q.filter(Invoice.client_id == sel_cid)
    if sel_fy:
        inv_q = inv_q.filter(Invoice.financial_year_id == sel_fy)
    if status_filter != "all":
        inv_q = inv_q.filter(Invoice.status == status_filter)
    if q.strip():
        like = f"%{q.strip()}%"
        inv_q = inv_q.filter(
            (Invoice.invoice_number.ilike(like))
            | (Invoice.supplier_name.ilike(like))
            | (Invoice.supplier_gstin.ilike(like))
        )

    invoices = inv_q.order_by(Invoice.critical_error_count.desc(), Invoice.created_at.desc()).limit(250).all()
    ctx.update({"invoices": invoices, "status_filter": status_filter})
    return templates.TemplateResponse(request=request, name="review_queue.html", context=ctx)


@router.get("/review/{invoice_id}")
def review_detail_page(
    request: Request,
    invoice_id: int,
    msg: Optional[str] = None,
    err: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    inv = (
        db.query(Invoice)
        .options(
            joinedload(Invoice.client),
            joinedload(Invoice.financial_year),
            joinedload(Invoice.document),
            joinedload(Invoice.line_items),
            joinedload(Invoice.validation_results),
            joinedload(Invoice.review_actions).joinedload(ReviewAction.user),
        )
        .filter(Invoice.id == invoice_id)
        .first()
    )
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    verify_client_access(db, current_user, inv.client_id)

    ctx = build_base_context(
        request,
        db,
        current_user,
        active_nav="review",
        page_title=f"Review {inv.invoice_number or f'Invoice #{inv.id}'}",
    )

    fields_meta = {}
    if inv.extraction_metadata_json:
        try:
            fields_meta = json.loads(inv.extraction_metadata_json)
        except Exception:
            fields_meta = {}

    ctx.update(
        {
            "invoice": inv,
            "doc": inv.document,
            "fields_meta": fields_meta,
            "flash_msg": msg,
            "flash_err": err,
        }
    )
    return templates.TemplateResponse(request=request, name="review_detail.html", context=ctx)


def _float_or_none(val: Optional[str]) -> Optional[float]:
    if val is None or not str(val).strip():
        return None
    return float(str(val).strip())


def _float_or_zero(val: Optional[str]) -> float:
    if val is None or not str(val).strip():
        return 0.0
    return float(str(val).strip())


@router.post("/review/{invoice_id}/save")
def save_review_form(
    request: Request,
    invoice_id: int,
    supplier_name: Optional[str] = Form(None),
    supplier_gstin: Optional[str] = Form(None),
    supplier_state: Optional[str] = Form(None),
    buyer_name: Optional[str] = Form(None),
    buyer_gstin: Optional[str] = Form(None),
    invoice_number: Optional[str] = Form(None),
    invoice_date: Optional[str] = Form(None),
    place_of_supply: Optional[str] = Form(None),
    taxable_value: Optional[str] = Form(None),
    cgst_amount: Optional[str] = Form("0"),
    sgst_amount: Optional[str] = Form("0"),
    igst_amount: Optional[str] = Form("0"),
    cess_amount: Optional[str] = Form("0"),
    discount_amount: Optional[str] = Form("0"),
    round_off: Optional[str] = Form("0"),
    total_amount: Optional[str] = Form(None),
    declared_gst_rate: Optional[str] = Form(None),
    review_comments: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    verify_client_access(db, current_user, inv.client_id)

    try:
        payload = InvoiceUpdateRequest(
            supplier_name=supplier_name,
            supplier_gstin=supplier_gstin,
            supplier_state=supplier_state,
            buyer_name=buyer_name,
            buyer_gstin=buyer_gstin,
            invoice_number=invoice_number,
            invoice_date=invoice_date,
            place_of_supply=place_of_supply,
            taxable_value=_float_or_none(taxable_value),
            cgst_amount=_float_or_zero(cgst_amount),
            sgst_amount=_float_or_zero(sgst_amount),
            igst_amount=_float_or_zero(igst_amount),
            cess_amount=_float_or_zero(cess_amount),
            discount_amount=_float_or_zero(discount_amount),
            round_off=_float_or_zero(round_off),
            total_amount=_float_or_none(total_amount),
            declared_gst_rate=_float_or_none(declared_gst_rate),
            review_comments=review_comments,
        )
        update_invoice_from_review(
            db,
            invoice=inv,
            payload=payload,
            user=current_user,
            ip_address=request.client.host if request.client else None,
        )
        return RedirectResponse(
            url=f"/review/{invoice_id}?msg=Changes saved and GST validation re-run.",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    except ValueError as exc:
        return RedirectResponse(
            url=f"/review/{invoice_id}?err={exc}",
            status_code=status.HTTP_303_SEE_OTHER,
        )


@router.post("/review/{invoice_id}/revalidate")
def revalidate_review_route(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    verify_client_access(db, current_user, inv.client_id)
    report = revalidate_invoice(db, inv)
    return RedirectResponse(
        url=f"/review/{invoice_id}?msg=Validation completed: {report.summary}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.post("/review/{invoice_id}/approve")
def approve_review_form(
    request: Request,
    invoice_id: int,
    comments: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    verify_client_access(db, current_user, inv.client_id)
    try:
        approve_invoice(
            db,
            invoice=inv,
            user=current_user,
            comments=comments,
            ip_address=request.client.host if request.client else None,
        )
        return RedirectResponse(
            url=f"/review/{invoice_id}?msg=Invoice approved.",
            status_code=status.HTTP_303_SEE_OTHER,
        )
    except ValueError as exc:
        return RedirectResponse(
            url=f"/review/{invoice_id}?err={exc}",
            status_code=status.HTTP_303_SEE_OTHER,
        )


@router.post("/review/{invoice_id}/reject")
def reject_review_form(
    request: Request,
    invoice_id: int,
    comments: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    verify_client_access(db, current_user, inv.client_id)
    reject_invoice(
        db,
        invoice=inv,
        user=current_user,
        comments=comments,
        ip_address=request.client.host if request.client else None,
    )
    return RedirectResponse(
        url=f"/review/{invoice_id}?msg=Invoice rejected.",
        status_code=status.HTTP_303_SEE_OTHER,
    )


# JSON API endpoints for review workflow
@router.post("/api/review/{invoice_id}/save")
def api_save_review(
    invoice_id: int,
    payload: InvoiceUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    verify_client_access(db, current_user, inv.client_id)
    try:
        updated = update_invoice_from_review(
            db,
            invoice=inv,
            payload=payload,
            user=current_user,
            ip_address=request.client.host if request.client else None,
        )
        return {
            "id": updated.id,
            "status": updated.status,
            "critical_error_count": updated.critical_error_count,
            "warning_count": updated.warning_count,
            "validation_summary": updated.validation_summary,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/review/{invoice_id}/approve")
def api_approve_review(
    invoice_id: int,
    request: Request,
    comments: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    verify_client_access(db, current_user, inv.client_id)
    try:
        approved = approve_invoice(
            db,
            invoice=inv,
            user=current_user,
            comments=comments,
            ip_address=request.client.host if request.client else None,
        )
        return {"id": approved.id, "status": approved.status}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/review/{invoice_id}/reject")
def api_reject_review(
    invoice_id: int,
    request: Request,
    comments: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    inv = db.query(Invoice).filter(Invoice.id == invoice_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    verify_client_access(db, current_user, inv.client_id)
    rejected = reject_invoice(
        db,
        invoice=inv,
        user=current_user,
        comments=comments,
        ip_address=request.client.host if request.client else None,
    )
    return {"id": rejected.id, "status": rejected.status}
