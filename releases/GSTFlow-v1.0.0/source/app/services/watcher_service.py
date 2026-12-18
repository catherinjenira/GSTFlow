"""Optional watched-folder scanner for automated invoice ingestion."""

import hashlib
import logging
from pathlib import Path
import shutil
import threading
import time
from typing import Optional
import uuid

from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import SessionLocal
from app.models.audit import AppSetting
from app.models.client import Client, FinancialYear
from app.models.invoice import Document
from app.services.client_service import get_default_financial_year
from app.services.invoice_service import ALLOWED_EXTENSIONS, process_saved_document, validate_magic_bytes

logger = logging.getLogger(__name__)


def get_app_setting(db: Session, key: str, default: str = "") -> str:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    return row.value if row and row.value is not None else default


def set_app_setting(db: Session, key: str, value: str) -> None:
    row = db.query(AppSetting).filter(AppSetting.key == key).first()
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=key, value=value))
    db.commit()


def scan_watched_folder_once(db: Session, client_id: Optional[int] = None) -> dict:
    """
    Scan the configured watched folder for new supported documents,
    deduplicate by SHA-256 hash, ingest them, and move processed files to a 'processed/' subfolder.
    """
    settings = get_settings()
    folder_str = get_app_setting(db, "watched_folder_path", settings.WATCHED_FOLDER_PATH)
    folder = Path(folder_str)
    if not folder.exists():
        folder.mkdir(parents=True, exist_ok=True)

    target_client_id_str = get_app_setting(db, "watched_default_client_id", "")
    resolved_client_id = client_id or (int(target_client_id_str) if target_client_id_str.isdigit() else None)

    client = None
    if resolved_client_id:
        client = db.query(Client).filter(Client.id == resolved_client_id, Client.is_active.is_(True)).first()
    if not client:
        client = db.query(Client).filter(Client.is_active.is_(True)).order_by(Client.id.asc()).first()
    if not client:
        return {"processed": 0, "skipped": 0, "errors": ["No active client configured for watched folder."]}

    fy: Optional[FinancialYear] = get_default_financial_year(db)
    if not fy:
        return {"processed": 0, "skipped": 0, "errors": ["No financial year configured."]}

    processed_dir = folder / "processed"
    processed_dir.mkdir(parents=True, exist_ok=True)

    processed = 0
    skipped = 0
    errors: list[str] = []

    for item in sorted(folder.iterdir()):
        if not item.is_file():
            continue
        ext = item.suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            continue

        try:
            content = item.read_bytes()
            if not content or len(content) > settings.max_upload_bytes or not validate_magic_bytes(ext, content):
                skipped += 1
                continue

            file_hash = hashlib.sha256(content).hexdigest()
            existing = (
                db.query(Document)
                .filter(Document.client_id == client.id, Document.file_hash == file_hash)
                .first()
            )
            if existing:
                skipped += 1
                # Move duplicate out so it isn't scanned repeatedly
                dest = processed_dir / f"dup_{item.name}"
                shutil.move(str(item), str(dest))
                continue

            stored_filename = f"{uuid.uuid4().hex}{ext}"
            client_dir = Path(settings.UPLOAD_DIR) / f"client_{client.id}"
            client_dir.mkdir(parents=True, exist_ok=True)
            stored_path = client_dir / stored_filename
            stored_path.write_bytes(content)

            mime_map = {
                ".pdf": "application/pdf",
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".png": "image/png",
            }
            process_saved_document(
                db,
                client=client,
                financial_year=fy,
                stored_path=stored_path,
                original_filename=item.name,
                stored_filename=stored_filename,
                ext=ext,
                mime_type=mime_map.get(ext, "application/octet-stream"),
                file_size=len(content),
                file_hash=file_hash,
                user=None,
                source="watched_folder",
            )
            shutil.move(str(item), str(processed_dir / item.name))
            processed += 1
        except Exception as exc:
            logger.exception("Watched folder ingestion error for %s", item.name)
            errors.append(f"{item.name}: {exc}")

    return {"processed": processed, "skipped": skipped, "errors": errors}


class WatchedFolderThread:
    """Background daemon polling thread for watched folder when enabled."""

    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="gstflow-watcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3)

    def _run(self) -> None:
        settings = get_settings()
        interval = max(3, settings.WATCHED_POLL_INTERVAL_SECONDS)
        while not self._stop_event.is_set():
            try:
                db = SessionLocal()
                try:
                    enabled_val = get_app_setting(
                        db,
                        "watched_folder_enabled",
                        "true" if settings.WATCHED_FOLDER_ENABLED else "false",
                    )
                    if enabled_val.lower() == "true":
                        scan_watched_folder_once(db)
                finally:
                    db.close()
            except Exception as exc:
                logger.warning("Watched folder background tick error: %s", exc)
            self._stop_event.wait(interval)


watcher_runner = WatchedFolderThread()
