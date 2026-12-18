"""Authentication routes: login, logout, and active context switcher."""

from typing import Optional
from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.routes.deps import templates
from app.services.audit_service import log_audit
from app.services.auth_service import (
    authenticate_user,
    get_current_user,
    get_current_user_optional,
    verify_client_access,
)

router = APIRouter()


@router.get("/login")
def login_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    if user:
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"error": None, "next_url": request.query_params.get("next", "/")},
    )


@router.post("/login")
def login_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    next_url: str = Form("/"),
    db: Session = Depends(get_db),
):
    ip = request.client.host if request.client else None
    user = authenticate_user(db, username, password)
    if not user:
        log_audit(
            db,
            action="login_failed",
            entity_type="user",
            username=username,
            details="Invalid username or password",
            ip_address=ip,
            commit=True,
        )
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"error": "Invalid username or password.", "next_url": next_url},
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    request.session.clear()
    request.session["user_id"] = user.id
    request.session["role"] = user.role
    log_audit(
        db,
        action="login",
        entity_type="user",
        entity_id=user.id,
        user=user,
        details=f"User '{user.username}' signed in ({user.role})",
        ip_address=ip,
        commit=True,
    )
    target = next_url if next_url.startswith("/") and not next_url.startswith("//") else "/"
    return RedirectResponse(url=target, status_code=status.HTTP_303_SEE_OTHER)


@router.post("/api/auth/login")
def api_login(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    ip = request.client.host if request.client else None
    user = authenticate_user(db, username, password)
    if not user:
        return JSONResponse({"detail": "Invalid credentials"}, status_code=status.HTTP_401_UNAUTHORIZED)
    request.session.clear()
    request.session["user_id"] = user.id
    request.session["role"] = user.role
    log_audit(
        db,
        action="login",
        entity_type="user",
        entity_id=user.id,
        user=user,
        details="API login",
        ip_address=ip,
        commit=True,
    )
    return {"status": "ok", "username": user.username, "role": user.role}


@router.get("/logout")
@router.post("/logout")
def logout(request: Request, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else None
    user = get_current_user_optional(request, db)
    if user:
        log_audit(
            db,
            action="logout",
            entity_type="user",
            entity_id=user.id,
            user=user,
            details=f"User '{user.username}' signed out",
            ip_address=ip,
            commit=True,
        )
    request.session.clear()
    return RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/context/switch")
def switch_context(
    request: Request,
    client_id: Optional[str] = Form(None),
    fy_id: Optional[str] = Form(None),
    redirect_to: str = Form("/"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if client_id == "all" or not client_id:
        request.session.pop("selected_client_id", None)
    else:
        cid = int(client_id)
        verify_client_access(db, current_user, cid)
        request.session["selected_client_id"] = cid

    if fy_id == "all":
        request.session["selected_fy_id"] = "all"
    elif fy_id:
        request.session["selected_fy_id"] = int(fy_id)

    target = redirect_to if redirect_to.startswith("/") and not redirect_to.startswith("//") else "/"
    return RedirectResponse(url=target, status_code=status.HTTP_303_SEE_OTHER)
