"""Seed a balanced starter batch of synthetic invoices into the SQLite database (idempotent)."""

import hashlib
import json
from pathlib import Path
import sys
import uuid

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import get_settings
from app.database import SessionLocal
from app.models.client import Client, FinancialYear
from app.models.invoice import Invoice
from app.models.user import User
from app.services.invoice_service import process_saved_document
from app.services.review_service import approve_invoice
from app.services.seed_service import init_database_and_seed


def seed_starter_invoices() -> dict:
    db = SessionLocal()
    try:
        init_database_and_seed(db)
        existing_count = db.query(Invoice).count()
        if existing_count > 0:
            return {"skipped": True, "existing_invoices": existing_count}

        gt_path = ROOT / "sample_data" / "ground_truth.json"
        if not gt_path.exists():
            return {"skipped": True, "reason": "ground_truth.json not found"}

        records = json.loads(gt_path.read_text(encoding="utf-8"))
        admin_user = db.query(User).filter(User.username == "admin").first()
        settings = get_settings()

        # Pick 8 clean invoices (including 1 per client to approve) + 8 error-planted invoices
        clean_recs = [r for r in records if r["planted_error"] == "none"][:8]
        err_types_seen = set()
        err_recs = []
        for r in records:
            err = r["planted_error"]
            if err != "none" and err not in err_types_seen:
                err_types_seen.add(err)
                err_recs.append(r)
            if len(err_recs) >= 8:
                break

        starter = clean_recs + err_recs
        mime_map = {"pdf": "application/pdf", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png"}

        ingested = 0
        approved = 0
        for idx, rec in enumerate(starter):
            src_path = ROOT / rec["relative_path"]
            if not src_path.exists():
                continue
            client = db.query(Client).filter(Client.gstin == rec["buyer_gstin"]).first()
            fy = db.query(FinancialYear).filter(FinancialYear.label == rec["financial_year"]).first()
            if not client or not fy:
                continue

            content = src_path.read_bytes()
            ext = src_path.suffix.lower()
            stored_filename = f"{uuid.uuid4().hex}{ext}"
            client_dir = Path(settings.UPLOAD_DIR) / f"client_{client.id}"
            client_dir.mkdir(parents=True, exist_ok=True)
            dest_path = client_dir / stored_filename
            dest_path.write_bytes(content)

            doc = process_saved_document(
                db,
                client=client,
                financial_year=fy,
                stored_path=dest_path,
                original_filename=src_path.name,
                stored_filename=stored_filename,
                ext=ext,
                mime_type=mime_map.get(rec["file_format"], "application/pdf"),
                file_size=len(content),
                file_hash=hashlib.sha256(content).hexdigest(),
                user=admin_user,
                source="sample",
            )
            ingested += 1
            if idx < 4 and doc.invoice and doc.invoice.critical_error_count == 0:
                approve_invoice(
                    db,
                    invoice=doc.invoice,
                    user=admin_user,
                    comments="Initial starter batch approval",
                )
                approved += 1

        return {"ingested": ingested, "approved": approved}
    finally:
        db.close()


if __name__ == "__main__":
    print("Starter invoice seed:", seed_starter_invoices())
