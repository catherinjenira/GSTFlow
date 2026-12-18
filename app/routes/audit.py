"""Read-only Audit Logs viewer route."""

from typing import Optional
from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.audit import AuditLog
from app.models.user import User
from app.routes.deps import build_base_context, templates
from app.services.auth_service import get_accessible_client_ids, get_current_user

router = APIRouter()


@router.get("/audit")
def audit_logs_page(
    request: Request,
    action_filter: str = "all",
    q: str = "",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ctx = build_base_context(
        request,
        db,
        current_user,
        active_nav="audit",
        page_title="Audit Logs",
        search_query=q,
    )
    allowed_ids = get_accessible_client_ids(db, current_user)
    log_q = db.query(AuditLog)

    if allowed_ids is not None:
        if allowed_ids:
            log_q = log_q.filter(
                (AuditLog.client_id.in_(allowed_ids)) | (AuditLog.user_id == current_user.id)
            )
        else:
            log_q = log_q.filter(AuditLog.user_id == current_user.id)

    if action_filter != "all":
        log_q = log_q.filter(AuditLog.action == action_filter)
    if q.strip():
        like = f"%{q.strip()}%"
        log_q = log_q.filter(
            (AuditLog.username.ilike(like))
            | (AuditLog.action.ilike(like))
            | (AuditLog.details.ilike(like))
            | (AuditLog.field_name.ilike(like))
        )

    logs = log_q.order_by(AuditLog.created_at.desc()).limit(300).all()
    actions = [row[0] for row in db.query(AuditLog.action).distinct().order_by(AuditLog.action).all()]
    ctx.update({"logs": logs, "action_filter": action_filter, "actions": actions})
    return templates.TemplateResponse(request=request, name="audit.html", context=ctx)
