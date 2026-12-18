"""Health-check endpoint."""

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.services.ocr_processor import get_tesseract_status

router = APIRouter()


@router.get("/health")
@router.get("/api/health")
def health_check(db: Session = Depends(get_db)):
    """Verify database connectivity and OCR availability without exposing secrets or internal paths."""
    settings = get_settings()
    db_ok = False
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    ocr_ok, _ = get_tesseract_status()
    return {
        "status": "healthy" if db_ok else "degraded",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "database": "connected" if db_ok else "error",
        "ocr_tesseract": "available" if ocr_ok else "unavailable",
    }
