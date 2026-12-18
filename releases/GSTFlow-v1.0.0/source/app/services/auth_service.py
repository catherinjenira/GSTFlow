"""Authentication, password hashing, and session/RBAC dependencies."""

import bcrypt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User, UserClientAccess


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a bcrypt hash."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


def authenticate_user(db: Session, username: str, password: str) -> User | None:
    """Return active user if credentials match, else None."""
    user = db.query(User).filter(User.username == username.strip()).first()
    if not user or not user.is_active:
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def get_current_user_optional(request: Request, db: Session = Depends(get_db)) -> User | None:
    """Read current authenticated user from signed session cookie, or None."""
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    user = db.query(User).filter(User.id == user_id, User.is_active.is_(True)).first()
    if not user:
        request.session.clear()
        return None
    return user


class NotAuthenticatedRedirect(Exception):
    """Raised on HTML routes when the user must be redirected to /login."""


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """Require an authenticated user for API or HTML endpoints."""
    user = get_current_user_optional(request, db)
    if not user:
        accept = request.headers.get("accept", "")
        if "text/html" in accept and not request.url.path.startswith("/api/"):
            raise NotAuthenticatedRedirect()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return user


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """Require an admin role."""
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator privileges required",
        )
    return current_user


def get_accessible_client_ids(db: Session, user: User) -> list[int] | None:
    """Return None for admins (all clients) or explicit list of assigned client IDs for staff."""
    if user.role == "admin":
        return None
    rows = (
        db.query(UserClientAccess.client_id)
        .filter(UserClientAccess.user_id == user.id)
        .all()
    )
    return [row[0] for row in rows]


def verify_client_access(db: Session, user: User, client_id: int) -> None:
    """Enforce backend client-level data isolation. Raises 403 if unauthorized."""
    if user.role == "admin":
        return
    access = (
        db.query(UserClientAccess)
        .filter(
            UserClientAccess.user_id == user.id,
            UserClientAccess.client_id == client_id,
        )
        .first()
    )
    if not access:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: you are not assigned to this client",
        )
