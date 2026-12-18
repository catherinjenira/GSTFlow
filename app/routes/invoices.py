"""Invoice Inbox, upload handling, document streaming, and processing status routes."""

import io
from pathlib import Path
from typing import Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.database import get_db
from app.models.client import Client, FinancialYear
from app.models.invoice import Document, Invoice
from app.models.user import User
from app.routes.deps import build_base_context, templates
from app.services.auth_service import (
    get_accessible_client_ids,
    get_current_user,
    verify_client_access,
)
from app.services.client_service import get_default_financial_year
from app.services.invoice_service import handle_uploaded_file
from app.services.pdf_processor import render_pdf_pages_to_images

router = APIRouter()


@router.get("/inbox")
def inbox_page(
    request: Request,
    status_filter: str = "all",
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
        active_nav="inbox",
        page_title="Invoice Inbox",
        client_id_param=client_id,
        fy_id_param=fy_id,
        search_query=q,
    )
    allowed_ids = get_accessible_client_ids(db, current_user)
    sel_cid = ctx["selected_client_id"]
    sel_fy = ctx["selected_fy_id"]

    doc_q = db.query(Document).options(
        joinedload(Document.client),
        joinedload(Document.financial_year),
        joinedload(Document.invoice),
    )
    if allowed_ids is not None:
        if allowed_ids:
            doc_q = doc_q.filter(Document.client_id.in_(allowed_ids))
        else:
            doc_q = doc_q.filter(False)
    if sel_cid:
        doc_q = doc_q.filter(Document.client_id == sel_cid)
    if sel_fy:
        doc_q = doc_q.filter(Document.financial_year_id == sel_fy)
    if status_filter != "all":
        doc_q = doc_q.filter(Document.status == status_filter)
    if q.strip():
        like = f"%{q.strip()}%"
        doc_q = doc_q.outerjoin(Invoice).filter(
            (Document.original_filename.ilike(like))
            | (Invoice.invoice_number.ilike(like))
            | (Invoice.supplier_name.ilike(like))
            | (Invoice.supplier_gstin.ilike(like))
        )

    documents = doc_q.order_by(Document.created_at.desc()).limit(250).all()
    ctx.update(
        {
            "documents": documents,
            "status_filter": status_filter,
        }
    )
    return templates.TemplateResponse(request=request, name="inbox.html", context=ctx)


@router.post("/api/invoices/upload")
async def upload_invoices(
    request: Request,
    client_id: int = Form(...),
    financial_year_id: Optional[int] = Form(None),
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    verify_client_access(db, current_user, client_id)
    client = db.query(Client).filter(Client.id == client_id, Client.is_active.is_(True)).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")

    if financial_year_id:
        fy = db.query(FinancialYear).filter(FinancialYear.id == financial_year_id).first()
    else:
        fy = get_default_financial_year(db)
    if not fy:
        raise HTTPException(status_code=400, detail="Financial year not found")

    ip = request.client.host if request.client else None
    results = []
    for f in files:
        try:
            doc = await handle_uploaded_file(
                db,
                upload=f,
                client=client,
                financial_year=fy,
                user=current_user,
                ip_address=ip,
            )
            results.append(
                {
                    "filename": doc.original_filename,
                    "document_id": doc.id,
                    "invoice_id": doc.invoice.id if doc.invoice else None,
                    "status": doc.status,
                    "extraction_method": doc.extraction_method,
                    "confidence": doc.extraction_confidence,
                    "error": doc.error_message,
                }
            )
        except ValueError as exc:
            results.append(
                {
                    "filename": f.filename,
                    "document_id": None,
                    "invoice_id": None,
                    "status": "RejectedUpload",
                    "error": str(exc),
                }
            )

    success_count = sum(1 for r in results if r["document_id"] is not None and r["status"] != "Failed")
    status_code = status.HTTP_201_CREATED if any(r["document_id"] for r in results) else status.HTTP_400_BAD_REQUEST
    return JSONResponse(
        content={"uploaded": len(results), "processed": success_count, "results": results},
        status_code=status_code,
    )


@router.get("/api/invoices/{invoice_id}")
def get_invoice_json(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    inv = (
        db.query(Invoice)
        .options(
            joinedload(Invoice.line_items),
            joinedload(Invoice.validation_results),
            joinedload(Invoice.document),
        )
        .filter(Invoice.id == invoice_id)
        .first()
    )
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    verify_client_access(db, current_user, inv.client_id)

    return {
        "id": inv.id,
        "document_id": inv.document_id,
        "client_id": inv.client_id,
        "financial_year_id": inv.financial_year_id,
        "status": inv.status,
        "supplier_name": inv.supplier_name,
        "supplier_gstin": inv.supplier_gstin,
        "supplier_state": inv.supplier_state,
        "buyer_name": inv.buyer_name,
        "buyer_gstin": inv.buyer_gstin,
        "invoice_number": inv.invoice_number,
        "invoice_date": inv.invoice_date.isoformat() if inv.invoice_date else None,
        "place_of_supply": inv.place_of_supply,
        "taxable_value": inv.taxable_value,
        "cgst_amount": inv.cgst_amount,
        "sgst_amount": inv.sgst_amount,
        "igst_amount": inv.igst_amount,
        "cess_amount": inv.cess_amount,
        "round_off": inv.round_off,
        "total_amount": inv.total_amount,
        "critical_error_count": inv.critical_error_count,
        "warning_count": inv.warning_count,
        "validation_summary": inv.validation_summary,
        "validation_results": [
            {
                "rule_id": v.rule_id,
                "severity": v.severity,
                "passed": v.passed,
                "field_name": v.field_name,
                "message": v.message,
                "actual_value": v.actual_value,
                "expected_value": v.expected_value,
            }
            for v in inv.validation_results
        ],
    }


@router.get("/api/documents/{document_id}/status")
def get_document_status(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    verify_client_access(db, current_user, doc.client_id)
    return {
        "document_id": doc.id,
        "status": doc.status,
        "extraction_method": doc.extraction_method,
        "extraction_confidence": doc.extraction_confidence,
        "page_count": doc.page_count,
        "error_message": doc.error_message,
        "invoice_id": doc.invoice.id if doc.invoice else None,
    }


@router.get("/documents/{document_id}/file")
def serve_document_file(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    verify_client_access(db, current_user, doc.client_id)

    settings = get_settings()
    full_path = (Path(settings.UPLOAD_DIR) / doc.file_path).resolve()
    upload_root = Path(settings.UPLOAD_DIR).resolve()
    if upload_root not in full_path.parents or not full_path.exists():
        raise HTTPException(status_code=404, detail="Stored file unavailable")

    return FileResponse(
        path=str(full_path),
        media_type=doc.mime_type,
        headers={"Content-Disposition": f'inline; filename="{doc.original_filename}"'},
    )


@router.get("/documents/{document_id}/page/{page_num}")
def serve_document_page_image(
    document_id: int,
    page_num: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Render PDF page as PNG or return image directly for universal browser preview + zoom."""
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    verify_client_access(db, current_user, doc.client_id)

    settings = get_settings()
    full_path = (Path(settings.UPLOAD_DIR) / doc.file_path).resolve()
    upload_root = Path(settings.UPLOAD_DIR).resolve()
    if upload_root not in full_path.parents or not full_path.exists():
        raise HTTPException(status_code=404, detail="Stored file unavailable")

    if doc.file_extension == ".pdf":
        images = render_pdf_pages_to_images(full_path, dpi=160)
        if not images:
            raise HTTPException(status_code=404, detail="No pages found")
        idx = max(0, min(page_num - 1, len(images) - 1))
        buf = io.BytesIO()
        images[idx].save(buf, format="PNG")
        return Response(content=buf.getvalue(), media_type="image/png")

    return FileResponse(path=str(full_path), media_type=doc.mime_type)
