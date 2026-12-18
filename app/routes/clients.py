"""Client management routes (HTML + JSON API with backend isolation)."""

from typing import Optional
from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.client import Client
from app.models.invoice import Invoice
from app.models.user import User
from app.routes.deps import build_base_context, templates
from app.schemas.client import ClientCreate, ClientUpdate
from app.services.audit_service import log_audit
from app.services.auth_service import get_current_user, verify_client_access
from app.services.client_service import create_client, list_accessible_clients
from app.services.gst_constants import GST_STATE_CODES
from app.services.gst_validator import validate_gstin_string

router = APIRouter()


@router.get("/clients")
def clients_page(
    request: Request,
    msg: Optional[str] = None,
    err: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ctx = build_base_context(request, db, current_user, active_nav="clients", page_title="Clients")
    clients = ctx["clients"]

    stats_rows = (
        db.query(
            Invoice.client_id,
            func.count(Invoice.id),
            func.coalesce(func.sum(Invoice.total_amount), 0.0),
        )
        .group_by(Invoice.client_id)
        .all()
    )
    stats_map = {cid: {"count": cnt, "total": tot} for cid, cnt, tot in stats_rows}

    ctx.update(
        {
            "client_stats": stats_map,
            "flash_msg": msg,
            "flash_err": err,
        }
    )
    return templates.TemplateResponse(request=request, name="clients.html", context=ctx)


@router.post("/clients")
def create_client_form(
    request: Request,
    name: str = Form(...),
    gstin: str = Form(...),
    address: str = Form(""),
    email: str = Form(""),
    phone: str = Form(""),
    tally_ledger_name: str = Form(""),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    clean_gstin = gstin.strip().upper()
    issues = validate_gstin_string(clean_gstin)
    critical = [i for i in issues if i.severity == "Critical" and not i.passed]
    if critical:
        return RedirectResponse(
            url=f"/clients?err={critical[0].message}",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    existing = db.query(Client).filter(Client.gstin == clean_gstin).first()
    if existing:
        return RedirectResponse(
            url=f"/clients?err=A client with GSTIN {clean_gstin} already exists.",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    client = create_client(
        db,
        name=name,
        gstin=clean_gstin,
        address=address,
        email=email,
        phone=phone,
        tally_ledger_name=tally_ledger_name,
        creator=current_user,
    )
    log_audit(
        db,
        action="client_created",
        entity_type="client",
        entity_id=client.id,
        user=current_user,
        client_id=client.id,
        details=f"Created client '{client.name}' ({client.gstin})",
        ip_address=request.client.host if request.client else None,
        commit=True,
    )
    return RedirectResponse(
        url=f"/clients?msg=Client '{client.name}' created.",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/clients/{client_id}")
def client_detail_page(
    request: Request,
    client_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    verify_client_access(db, current_user, client_id)
    client = db.query(Client).filter(Client.id == client_id).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")

    ctx = build_base_context(request, db, current_user, active_nav="clients", page_title=client.name)
    invoices = (
        db.query(Invoice)
        .filter(Invoice.client_id == client_id)
        .order_by(Invoice.created_at.desc())
        .limit(25)
        .all()
    )
    ctx.update({"client_obj": client, "client_invoices": invoices})
    return templates.TemplateResponse(request=request, name="client_detail.html", context=ctx)


@router.post("/clients/{client_id}/edit")
def edit_client_form(
    request: Request,
    client_id: int,
    name: str = Form(...),
    gstin: str = Form(...),
    address: str = Form(""),
    email: str = Form(""),
    phone: str = Form(""),
    tally_ledger_name: str = Form(""),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    verify_client_access(db, current_user, client_id)
    client = db.query(Client).filter(Client.id == client_id).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")

    clean_gstin = gstin.strip().upper()
    issues = validate_gstin_string(clean_gstin)
    critical = [i for i in issues if i.severity == "Critical" and not i.passed]
    if critical:
        return RedirectResponse(
            url=f"/clients?err={critical[0].message}",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    old_name = client.name
    client.name = name.strip()
    client.gstin = clean_gstin
    client.pan = clean_gstin[2:12]
    client.state_code = clean_gstin[:2]
    client.state_name = GST_STATE_CODES.get(clean_gstin[:2], client.state_name)
    client.address = address.strip() or None
    client.email = email.strip() or None
    client.phone = phone.strip() or None
    client.tally_ledger_name = tally_ledger_name.strip() or client.name
    db.commit()

    log_audit(
        db,
        action="client_updated",
        entity_type="client",
        entity_id=client.id,
        user=current_user,
        client_id=client.id,
        field_name="name",
        old_value=old_name,
        new_value=client.name,
        details=f"Updated client '{client.name}' ({client.gstin})",
        ip_address=request.client.host if request.client else None,
        commit=True,
    )
    return RedirectResponse(
        url=f"/clients/{client.id}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


# JSON API endpoints
@router.get("/api/clients")
def api_list_clients(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    clients = list_accessible_clients(db, current_user)
    return [
        {
            "id": c.id,
            "name": c.name,
            "gstin": c.gstin,
            "state_code": c.state_code,
            "state_name": c.state_name,
        }
        for c in clients
    ]


@router.post("/api/clients", status_code=status.HTTP_201_CREATED)
def api_create_client(
    payload: ClientCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    clean_gstin = payload.gstin.strip().upper()
    issues = validate_gstin_string(clean_gstin)
    critical = [i for i in issues if i.severity == "Critical" and not i.passed]
    if critical:
        raise HTTPException(status_code=400, detail=critical[0].message)
    if db.query(Client).filter(Client.gstin == clean_gstin).first():
        raise HTTPException(status_code=409, detail="Client GSTIN already exists")

    client = create_client(
        db,
        name=payload.name,
        gstin=clean_gstin,
        address=payload.address,
        email=payload.email,
        phone=payload.phone,
        tally_ledger_name=payload.tally_ledger_name,
        creator=current_user,
    )
    log_audit(
        db,
        action="client_created",
        entity_type="client",
        entity_id=client.id,
        user=current_user,
        client_id=client.id,
        details=f"API created client {client.name}",
        ip_address=request.client.host if request.client else None,
        commit=True,
    )
    return {"id": client.id, "name": client.name, "gstin": client.gstin, "state_code": client.state_code}


@router.get("/api/clients/{client_id}")
def api_get_client(
    client_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    verify_client_access(db, current_user, client_id)
    client = db.query(Client).filter(Client.id == client_id).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    return {
        "id": client.id,
        "name": client.name,
        "gstin": client.gstin,
        "state_code": client.state_code,
        "state_name": client.state_name,
        "address": client.address,
    }


@router.put("/api/clients/{client_id}")
def api_update_client(
    client_id: int,
    payload: ClientUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    verify_client_access(db, current_user, client_id)
    client = db.query(Client).filter(Client.id == client_id).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    if payload.name is not None:
        client.name = payload.name
    if payload.address is not None:
        client.address = payload.address
    if payload.email is not None:
        client.email = payload.email
    if payload.phone is not None:
        client.phone = payload.phone
    if payload.tally_ledger_name is not None:
        client.tally_ledger_name = payload.tally_ledger_name
    db.commit()
    log_audit(
        db,
        action="client_updated",
        entity_type="client",
        entity_id=client.id,
        user=current_user,
        client_id=client.id,
        details="API updated client",
        ip_address=request.client.host if request.client else None,
        commit=True,
    )
    return {"id": client.id, "name": client.name, "gstin": client.gstin}
