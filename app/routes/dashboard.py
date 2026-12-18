"""Overview Dashboard route powered exclusively by real SQLite database records."""

from collections import defaultdict
from typing import Optional
from fastapi import APIRouter, Depends, Request
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models.client import Client
from app.models.invoice import Document, Invoice, ReviewAction, ValidationResult
from app.models.user import User
from app.routes.deps import build_base_context, templates
from app.services.auth_service import get_accessible_client_ids, get_current_user

router = APIRouter()


@router.get("/")
def dashboard_page(
    request: Request,
    client_id: Optional[str] = None,
    fy_id: Optional[str] = None,
    q: str = "",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ctx = build_base_context(
        request,
        db,
        current_user,
        active_nav="overview",
        page_title="Overview",
        client_id_param=client_id,
        fy_id_param=fy_id,
        search_query=q,
    )
    allowed_ids = get_accessible_client_ids(db, current_user)
    sel_cid = ctx["selected_client_id"]
    sel_fy = ctx["selected_fy_id"]

    # Base filters
    doc_q = db.query(Document)
    inv_q = db.query(Invoice)
    if allowed_ids is not None:
        if allowed_ids:
            doc_q = doc_q.filter(Document.client_id.in_(allowed_ids))
            inv_q = inv_q.filter(Invoice.client_id.in_(allowed_ids))
        else:
            doc_q = doc_q.filter(False)
            inv_q = inv_q.filter(False)

    if sel_cid:
        doc_q = doc_q.filter(Document.client_id == sel_cid)
        inv_q = inv_q.filter(Invoice.client_id == sel_cid)
    if sel_fy:
        doc_q = doc_q.filter(Document.financial_year_id == sel_fy)
        inv_q = inv_q.filter(Invoice.financial_year_id == sel_fy)

    if q.strip():
        like_pat = f"%{q.strip()}%"
        inv_q = inv_q.filter(
            (Invoice.invoice_number.ilike(like_pat))
            | (Invoice.supplier_name.ilike(like_pat))
            | (Invoice.supplier_gstin.ilike(like_pat))
        )

    total_clients = len(ctx["clients"])
    total_documents = doc_q.count()
    total_invoices = inv_q.count()

    doc_status_counts = dict(
        doc_q.with_entities(Document.status, func.count(Document.id))
        .group_by(Document.status)
        .all()
    )
    inv_status_counts = dict(
        inv_q.with_entities(Invoice.status, func.count(Invoice.id))
        .group_by(Invoice.status)
        .all()
    )

    kpis = {
        "total_clients": total_clients,
        "total_invoices": total_invoices,
        "uploaded": doc_status_counts.get("Uploaded", 0),
        "processing": doc_status_counts.get("Processing", 0),
        "extracted": inv_status_counts.get("Extracted", 0),
        "approved": inv_status_counts.get("Approved", 0),
        "needs_review": inv_status_counts.get("Needs Review", 0),
        "rejected": inv_status_counts.get("Rejected", 0),
        "failed": doc_status_counts.get("Failed", 0),
    }

    # Monthly invoice processing chart (grouped by invoice_date YYYY-MM or created_at YYYY-MM)
    all_invs = inv_q.all()
    monthly_map: dict[str, dict] = defaultdict(lambda: {"count": 0, "approved": 0, "amount": 0.0})
    for inv in all_invs:
        dt = inv.invoice_date or inv.created_at.date()
        ym = dt.strftime("%Y-%m")
        monthly_map[ym]["count"] += 1
        if inv.status == "Approved":
            monthly_map[ym]["approved"] += 1
        monthly_map[ym]["amount"] = round(monthly_map[ym]["amount"] + float(inv.total_amount or 0.0), 2)

    monthly_series = [
        {"month": k, **monthly_map[k]}
        for k in sorted(monthly_map.keys())[-12:]
    ]
    max_month_count = max((m["count"] for m in monthly_series), default=1)

    # Validation error distribution (top failed rules)
    inv_ids = [inv.id for inv in all_invs]
    error_dist: list[dict] = []
    if inv_ids:
        err_rows = (
            db.query(
                ValidationResult.rule_id,
                ValidationResult.severity,
                func.count(ValidationResult.id),
            )
            .filter(
                ValidationResult.invoice_id.in_(inv_ids),
                ValidationResult.passed.is_(False),
                ValidationResult.severity.in_(["Critical", "Warning"]),
            )
            .group_by(ValidationResult.rule_id, ValidationResult.severity)
            .order_by(func.count(ValidationResult.id).desc())
            .limit(8)
            .all()
        )
        max_err = max((r[2] for r in err_rows), default=1)
        error_dist = [
            {
                "rule_id": rule_id,
                "severity": sev,
                "count": cnt,
                "pct": round((cnt / max_err) * 100),
            }
            for rule_id, sev, cnt in err_rows
        ]

    # Client-wise invoice statistics
    client_stats_q = db.query(
        Client.id,
        Client.name,
        Client.gstin,
        func.count(Invoice.id),
        func.coalesce(func.sum(Invoice.taxable_value), 0.0),
        func.coalesce(func.sum(Invoice.total_amount), 0.0),
    ).outerjoin(Invoice, Invoice.client_id == Client.id)
    if allowed_ids is not None:
        if allowed_ids:
            client_stats_q = client_stats_q.filter(Client.id.in_(allowed_ids))
        else:
            client_stats_q = client_stats_q.filter(False)
    if sel_fy:
        client_stats_q = client_stats_q.filter((Invoice.financial_year_id == sel_fy) | (Invoice.id.is_(None)))

    client_stats_raw = client_stats_q.group_by(Client.id, Client.name, Client.gstin).order_by(Client.name).all()
    # Compute status breakdown per client
    client_breakdown = []
    for cid, cname, cgstin, cnt, taxable_s, total_s in client_stats_raw:
        c_invs = [i for i in all_invs if i.client_id == cid]
        client_breakdown.append(
            {
                "id": cid,
                "name": cname,
                "gstin": cgstin,
                "total_count": len(c_invs) if sel_cid is None else cnt,
                "approved_count": sum(1 for i in c_invs if i.status == "Approved"),
                "review_count": sum(1 for i in c_invs if i.status == "Needs Review"),
                "taxable_sum": round(sum(float(i.taxable_value or 0.0) for i in c_invs), 2),
                "total_sum": round(sum(float(i.total_amount or 0.0) for i in c_invs), 2),
            }
        )

    recent_uploads = (
        doc_q.options(joinedload(Document.client), joinedload(Document.invoice))
        .order_by(Document.created_at.desc())
        .limit(8)
        .all()
    )

    review_q = db.query(ReviewAction).options(
        joinedload(ReviewAction.invoice).joinedload(Invoice.client),
        joinedload(ReviewAction.user),
    ).join(Invoice)
    if allowed_ids is not None:
        if allowed_ids:
            review_q = review_q.filter(Invoice.client_id.in_(allowed_ids))
        else:
            review_q = review_q.filter(False)
    if sel_cid:
        review_q = review_q.filter(Invoice.client_id == sel_cid)
    recent_reviews = review_q.order_by(ReviewAction.created_at.desc()).limit(8).all()

    ctx.update(
        {
            "kpis": kpis,
            "total_documents": total_documents,
            "monthly_series": monthly_series,
            "max_month_count": max_month_count,
            "error_dist": error_dist,
            "client_breakdown": client_breakdown,
            "recent_uploads": recent_uploads,
            "recent_reviews": recent_reviews,
        }
    )
    return templates.TemplateResponse(request=request, name="dashboard.html", context=ctx)
