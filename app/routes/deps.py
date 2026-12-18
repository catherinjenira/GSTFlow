"""Shared route dependencies, Jinja2 templates, and navigation context helpers."""

from pathlib import Path
from typing import Any, Optional
from fastapi import Request
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.config import BASE_DIR, get_settings
from app.models.client import Client, FinancialYear
from app.models.invoice import Document, Invoice
from app.models.user import User
from app.services.auth_service import get_accessible_client_ids
from app.services.client_service import (
    get_default_financial_year,
    list_accessible_clients,
    list_financial_years,
)

templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))


def fmt_currency(value: Optional[float]) -> str:
    if value is None:
        return "0.00"
    return f"{value:,.2f}"


templates.env.filters["currency"] = fmt_currency


def resolve_context_selection(
    request: Request,
    db: Session,
    user: User,
    client_id_param: Optional[str] = None,
    fy_id_param: Optional[str] = None,
) -> tuple[Optional[int], Optional[int]]:
    """Resolve active client_id (None = All accessible) and financial_year_id from query/session."""
    allowed_ids = get_accessible_client_ids(db, user)

    selected_client_id: Optional[int] = None
    raw_cid = client_id_param if client_id_param is not None else request.session.get("selected_client_id")
    if raw_cid not in (None, "", "all", 0, "0"):
        try:
            cid = int(raw_cid)
            if allowed_ids is None or cid in allowed_ids:
                selected_client_id = cid
                request.session["selected_client_id"] = cid
        except (TypeError, ValueError):
            pass
    elif client_id_param == "all":
        request.session.pop("selected_client_id", None)
        selected_client_id = None

    selected_fy_id: Optional[int] = None
    raw_fy = fy_id_param if fy_id_param is not None else request.session.get("selected_fy_id")
    if raw_fy == "all":
        request.session["selected_fy_id"] = "all"
        selected_fy_id = None
    elif raw_fy not in (None, "", 0, "0"):
        try:
            fid = int(raw_fy)
            if db.query(FinancialYear).filter(FinancialYear.id == fid).first():
                selected_fy_id = fid
                request.session["selected_fy_id"] = fid
        except (TypeError, ValueError):
            pass
    else:
        default_fy = get_default_financial_year(db)
        if default_fy:
            selected_fy_id = default_fy.id
            request.session["selected_fy_id"] = default_fy.id

    return selected_client_id, selected_fy_id


def build_base_context(
    request: Request,
    db: Session,
    user: User,
    *,
    active_nav: str,
    page_title: str,
    client_id_param: Optional[str] = None,
    fy_id_param: Optional[str] = None,
    search_query: str = "",
) -> dict[str, Any]:
    """Assemble standard layout context (sidebar, topbar selectors, notifications)."""
    settings = get_settings()
    clients = list_accessible_clients(db, user)
    fys = list_financial_years(db)
    selected_client_id, selected_fy_id = resolve_context_selection(
        request, db, user, client_id_param=client_id_param, fy_id_param=fy_id_param
    )

    allowed_ids = get_accessible_client_ids(db, user)
    inv_q = db.query(Invoice).filter(Invoice.status == "Needs Review")
    doc_fail_q = db.query(Document).filter(Document.status == "Failed")
    if allowed_ids is not None:
        if allowed_ids:
            inv_q = inv_q.filter(Invoice.client_id.in_(allowed_ids))
            doc_fail_q = doc_fail_q.filter(Document.client_id.in_(allowed_ids))
        else:
            inv_q = inv_q.filter(False)
            doc_fail_q = doc_fail_q.filter(False)

    needs_review_count = inv_q.count()
    failed_count = doc_fail_q.count()
    recent_alerts = inv_q.order_by(Invoice.created_at.desc()).limit(5).all()

    return {
        "request": request,
        "app_name": settings.APP_NAME,
        "app_version": settings.APP_VERSION,
        "current_user": user,
        "active_nav": active_nav,
        "page_title": page_title,
        "clients": clients,
        "financial_years": fys,
        "selected_client_id": selected_client_id,
        "selected_fy_id": selected_fy_id,
        "search_query": search_query,
        "needs_review_count": needs_review_count,
        "failed_count": failed_count,
        "notification_count": needs_review_count + failed_count,
        "recent_alerts": recent_alerts,
        "theme": request.cookies.get("gstflow_theme", "light"),
    }
