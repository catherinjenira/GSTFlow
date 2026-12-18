"""Settings, User Access Management, Tally Config, and Watched Folder routes."""

from typing import Optional
from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.database import get_db
from app.models.client import Client
from app.models.user import User, UserClientAccess
from app.routes.deps import build_base_context, templates
from app.services.audit_service import log_audit
from app.services.auth_service import get_current_user, hash_password, require_admin
from app.services.ocr_processor import get_tesseract_status
from app.services.watcher_service import get_app_setting, scan_watched_folder_once, set_app_setting

router = APIRouter()


@router.get("/settings")
def settings_page(
    request: Request,
    msg: Optional[str] = None,
    err: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ctx = build_base_context(
        request,
        db,
        current_user,
        active_nav="settings",
        page_title="Settings",
    )
    settings = get_settings()
    ocr_ok, ocr_info = get_tesseract_status()

    watched_enabled = get_app_setting(
        db, "watched_folder_enabled", "true" if settings.WATCHED_FOLDER_ENABLED else "false"
    ) == "true"
    watched_path = get_app_setting(db, "watched_folder_path", settings.WATCHED_FOLDER_PATH)
    watched_client_id = get_app_setting(db, "watched_default_client_id", "")

    tally_cfg = {
        "purchase_ledger": get_app_setting(db, "tally_purchase_ledger", settings.TALLY_PURCHASE_LEDGER),
        "cgst_ledger": get_app_setting(db, "tally_cgst_ledger", settings.TALLY_CGST_LEDGER),
        "sgst_ledger": get_app_setting(db, "tally_sgst_ledger", settings.TALLY_SGST_LEDGER),
        "igst_ledger": get_app_setting(db, "tally_igst_ledger", settings.TALLY_IGST_LEDGER),
        "cess_ledger": get_app_setting(db, "tally_cess_ledger", settings.TALLY_CESS_LEDGER),
        "roundoff_ledger": get_app_setting(db, "tally_roundoff_ledger", settings.TALLY_ROUNDOFF_LEDGER),
    }

    users = []
    all_clients = []
    if current_user.role == "admin":
        users = (
            db.query(User)
            .options(joinedload(User.client_access).joinedload(UserClientAccess.client))
            .order_by(User.id.asc())
            .all()
        )
        all_clients = db.query(Client).order_by(Client.name.asc()).all()

    ctx.update(
        {
            "ocr_ok": ocr_ok,
            "ocr_info": ocr_info,
            "rounding_tolerance": settings.ROUNDING_TOLERANCE,
            "tax_tolerance": settings.TAX_TOLERANCE,
            "llm_enabled": settings.LLM_ENABLED,
            "llm_provider": settings.LLM_PROVIDER,
            "watched_enabled": watched_enabled,
            "watched_path": watched_path,
            "watched_client_id": int(watched_client_id) if watched_client_id.isdigit() else None,
            "tally_cfg": tally_cfg,
            "users": users,
            "all_clients": all_clients,
            "flash_msg": msg,
            "flash_err": err,
        }
    )
    return templates.TemplateResponse(request=request, name="settings.html", context=ctx)


@router.post("/settings/theme")
def toggle_theme(request: Request, theme: str = Form("light"), redirect_to: str = Form("/settings")):
    chosen = "dark" if theme == "dark" else "light"
    target = redirect_to if redirect_to.startswith("/") and not redirect_to.startswith("//") else "/settings"
    resp = RedirectResponse(url=target, status_code=status.HTTP_303_SEE_OTHER)
    resp.set_cookie("gstflow_theme", chosen, max_age=86400 * 180, samesite="lax")
    return resp


@router.post("/settings/watched-folder")
def save_watched_folder(
    request: Request,
    watched_enabled: Optional[str] = Form(None),
    watched_path: str = Form(...),
    watched_client_id: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    set_app_setting(db, "watched_folder_enabled", "true" if watched_enabled == "on" else "false")
    set_app_setting(db, "watched_folder_path", watched_path.strip())
    set_app_setting(db, "watched_default_client_id", watched_client_id.strip() if watched_client_id else "")
    log_audit(
        db,
        action="settings_updated",
        entity_type="settings",
        user=current_user,
        details=f"Updated watched folder config (enabled={watched_enabled == 'on'})",
        ip_address=request.client.host if request.client else None,
        commit=True,
    )
    return RedirectResponse(url="/settings?msg=Watched folder settings saved.", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/settings/watched-folder/scan")
def trigger_watched_folder_scan(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    res = scan_watched_folder_once(db)
    log_audit(
        db,
        action="watched_folder_scan",
        entity_type="settings",
        user=current_user,
        details=f"Manual scan: processed={res['processed']}, skipped={res['skipped']}",
        ip_address=request.client.host if request.client else None,
        commit=True,
    )
    msg = f"Watched folder scan complete: {res['processed']} processed, {res['skipped']} skipped."
    return RedirectResponse(url=f"/settings?msg={msg}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/settings/tally")
def save_tally_settings(
    request: Request,
    purchase_ledger: str = Form(...),
    cgst_ledger: str = Form(...),
    sgst_ledger: str = Form(...),
    igst_ledger: str = Form(...),
    cess_ledger: str = Form(...),
    roundoff_ledger: str = Form(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    set_app_setting(db, "tally_purchase_ledger", purchase_ledger.strip())
    set_app_setting(db, "tally_cgst_ledger", cgst_ledger.strip())
    set_app_setting(db, "tally_sgst_ledger", sgst_ledger.strip())
    set_app_setting(db, "tally_igst_ledger", igst_ledger.strip())
    set_app_setting(db, "tally_cess_ledger", cess_ledger.strip())
    set_app_setting(db, "tally_roundoff_ledger", roundoff_ledger.strip())
    log_audit(
        db,
        action="settings_updated",
        entity_type="settings",
        user=current_user,
        details="Updated Tally XML ledger names",
        ip_address=request.client.host if request.client else None,
        commit=True,
    )
    return RedirectResponse(url="/settings?msg=Tally ledger configuration saved.", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/settings/users")
def create_user_route(
    request: Request,
    username: str = Form(...),
    email: str = Form(...),
    full_name: str = Form(...),
    password: str = Form(...),
    role: str = Form("staff"),
    client_ids: list[int] = Form(default=[]),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    uname = username.strip()
    if db.query(User).filter((User.username == uname) | (User.email == email.strip())).first():
        return RedirectResponse(
            url="/settings?err=Username or email already exists.",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    user = User(
        username=uname,
        email=email.strip(),
        full_name=full_name.strip(),
        password_hash=hash_password(password),
        role=role if role in {"admin", "staff"} else "staff",
        is_active=True,
    )
    db.add(user)
    db.flush()

    if user.role == "staff":
        for cid in client_ids:
            db.add(UserClientAccess(user_id=user.id, client_id=cid, access_level="editor"))
    db.commit()

    log_audit(
        db,
        action="user_created",
        entity_type="user",
        entity_id=user.id,
        user=current_user,
        details=f"Created user '{user.username}' (role={user.role}, clients={client_ids})",
        ip_address=request.client.host if request.client else None,
        commit=True,
    )
    return RedirectResponse(
        url=f"/settings?msg=User '{user.username}' created.",
        status_code=status.HTTP_303_SEE_OTHER,
    )
