"""Purchase Register and Export (CSV & Tally XML) routes."""

from typing import Optional
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models.user import User
from app.routes.deps import build_base_context, templates
from app.schemas.export import TallyLedgerConfig
from app.services.audit_service import log_audit
from app.services.auth_service import (
    get_accessible_client_ids,
    get_current_user,
    verify_client_access,
)
from app.services.export_service import (
    build_monthly_purchase_register,
    generate_invoices_csv,
    generate_purchase_register_csv,
    generate_tally_xml,
)
from app.services.watcher_service import get_app_setting

router = APIRouter()

MONTH_OPTIONS = [
    (4, "April"),
    (5, "May"),
    (6, "June"),
    (7, "July"),
    (8, "August"),
    (9, "September"),
    (10, "October"),
    (11, "November"),
    (12, "December"),
    (1, "January"),
    (2, "February"),
    (3, "March"),
]


@router.get("/register")
def purchase_register_page(
    request: Request,
    client_id: Optional[str] = None,
    fy_id: Optional[str] = None,
    month: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ctx = build_base_context(
        request,
        db,
        current_user,
        active_nav="register",
        page_title="Purchase Register",
        client_id_param=client_id,
        fy_id_param=fy_id,
    )
    allowed_ids = get_accessible_client_ids(db, current_user)
    selected_month = int(month) if month and month.isdigit() and 1 <= int(month) <= 12 else None

    reg = build_monthly_purchase_register(
        db,
        client_id=ctx["selected_client_id"],
        financial_year_id=ctx["selected_fy_id"],
        month=selected_month,
        accessible_client_ids=allowed_ids,
    )
    ctx.update(
        {
            "register": reg,
            "selected_month": selected_month,
            "month_options": MONTH_OPTIONS,
        }
    )
    return templates.TemplateResponse(request=request, name="register.html", context=ctx)


@router.get("/register/download.csv")
def download_purchase_register_csv(
    request: Request,
    client_id: Optional[int] = None,
    fy_id: Optional[int] = None,
    month: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if client_id:
        verify_client_access(db, current_user, client_id)
    allowed_ids = get_accessible_client_ids(db, current_user)
    reg = build_monthly_purchase_register(
        db,
        client_id=client_id,
        financial_year_id=fy_id,
        month=month,
        accessible_client_ids=allowed_ids,
    )
    csv_data = generate_purchase_register_csv(reg)
    log_audit(
        db,
        action="export_register_csv",
        entity_type="export",
        user=current_user,
        client_id=client_id,
        details=f"Downloaded Purchase Register CSV ({reg['totals']['invoice_count']} approved invoices)",
        ip_address=request.client.host if request.client else None,
        commit=True,
    )
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="gstflow_purchase_register.csv"'},
    )


@router.get("/exports")
def exports_page(
    request: Request,
    client_id: Optional[str] = None,
    fy_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ctx = build_base_context(
        request,
        db,
        current_user,
        active_nav="exports",
        page_title="Exports",
        client_id_param=client_id,
        fy_id_param=fy_id,
    )
    settings = get_settings()
    allowed_ids = get_accessible_client_ids(db, current_user)

    ledger_cfg = TallyLedgerConfig(
        purchase_ledger=get_app_setting(db, "tally_purchase_ledger", settings.TALLY_PURCHASE_LEDGER),
        cgst_ledger=get_app_setting(db, "tally_cgst_ledger", settings.TALLY_CGST_LEDGER),
        sgst_ledger=get_app_setting(db, "tally_sgst_ledger", settings.TALLY_SGST_LEDGER),
        igst_ledger=get_app_setting(db, "tally_igst_ledger", settings.TALLY_IGST_LEDGER),
        cess_ledger=get_app_setting(db, "tally_cess_ledger", settings.TALLY_CESS_LEDGER),
        roundoff_ledger=get_app_setting(db, "tally_roundoff_ledger", settings.TALLY_ROUNDOFF_LEDGER),
    )

    xml_preview, voucher_count, xml_valid, xml_msg = generate_tally_xml(
        db,
        client_id=ctx["selected_client_id"],
        financial_year_id=ctx["selected_fy_id"],
        accessible_client_ids=allowed_ids,
        ledger_config=ledger_cfg,
    )

    ctx.update(
        {
            "ledger_cfg": ledger_cfg,
            "voucher_count": voucher_count,
            "xml_valid": xml_valid,
            "xml_msg": xml_msg,
            "xml_preview": xml_preview[:4000],
        }
    )
    return templates.TemplateResponse(request=request, name="exports.html", context=ctx)


@router.get("/exports/csv")
def export_csv_download(
    request: Request,
    client_id: Optional[int] = None,
    fy_id: Optional[int] = None,
    approved_only: bool = True,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if client_id:
        verify_client_access(db, current_user, client_id)
    allowed_ids = get_accessible_client_ids(db, current_user)
    csv_text, count = generate_invoices_csv(
        db,
        client_id=client_id,
        financial_year_id=fy_id,
        accessible_client_ids=allowed_ids,
        approved_only=approved_only,
    )
    log_audit(
        db,
        action="export_csv",
        entity_type="export",
        user=current_user,
        client_id=client_id,
        details=f"Exported CSV ({count} invoices, approved_only={approved_only})",
        ip_address=request.client.host if request.client else None,
        commit=True,
    )
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="gstflow_invoices_export.csv"'},
    )


@router.get("/exports/tally-xml")
@router.post("/exports/tally-xml")
def export_tally_xml_download(
    request: Request,
    client_id: Optional[int] = None,
    fy_id: Optional[int] = None,
    purchase_ledger: Optional[str] = Form(None),
    cgst_ledger: Optional[str] = Form(None),
    sgst_ledger: Optional[str] = Form(None),
    igst_ledger: Optional[str] = Form(None),
    cess_ledger: Optional[str] = Form(None),
    roundoff_ledger: Optional[str] = Form(None),
    company_name: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if client_id:
        verify_client_access(db, current_user, client_id)
    settings = get_settings()
    allowed_ids = get_accessible_client_ids(db, current_user)

    cfg = TallyLedgerConfig(
        purchase_ledger=purchase_ledger or get_app_setting(db, "tally_purchase_ledger", settings.TALLY_PURCHASE_LEDGER),
        cgst_ledger=cgst_ledger or get_app_setting(db, "tally_cgst_ledger", settings.TALLY_CGST_LEDGER),
        sgst_ledger=sgst_ledger or get_app_setting(db, "tally_sgst_ledger", settings.TALLY_SGST_LEDGER),
        igst_ledger=igst_ledger or get_app_setting(db, "tally_igst_ledger", settings.TALLY_IGST_LEDGER),
        cess_ledger=cess_ledger or get_app_setting(db, "tally_cess_ledger", settings.TALLY_CESS_LEDGER),
        roundoff_ledger=roundoff_ledger or get_app_setting(db, "tally_roundoff_ledger", settings.TALLY_ROUNDOFF_LEDGER),
        company_name=company_name or None,
    )

    xml_text, count, is_valid, msg = generate_tally_xml(
        db,
        client_id=client_id,
        financial_year_id=fy_id,
        accessible_client_ids=allowed_ids,
        ledger_config=cfg,
    )
    log_audit(
        db,
        action="export_tally_xml",
        entity_type="export",
        user=current_user,
        client_id=client_id,
        details=f"Exported Tally XML ({count} vouchers, valid={is_valid})",
        ip_address=request.client.host if request.client else None,
        commit=True,
    )
    return Response(
        content=xml_text,
        media_type="application/xml",
        headers={"Content-Disposition": 'attachment; filename="gstflow_tally_vouchers.xml"'},
    )
