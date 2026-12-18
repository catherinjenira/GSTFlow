"""
Evaluate GSTFlow extraction accuracy and GST validation error detection across all 160 synthetic invoices.
Generates reports/extraction_accuracy_report.md and reports/extraction_accuracy.json.
"""

import json
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models.client import Client, FinancialYear
from app.models.invoice import Document, Invoice
from app.services.extraction import extract_invoice_from_file
from app.services.gst_validator import validate_invoice_record
from app.services.seed_service import FINANCIAL_YEARS, SYNTHETIC_CLIENTS


def evaluate() -> dict:
    gt_path = ROOT / "sample_data" / "ground_truth.json"
    records = json.loads(gt_path.read_text(encoding="utf-8"))

    # Temporary in-memory/temp SQLite DB to test full validation including duplicate detection
    tmp_db = Path(tempfile.mkdtemp()) / "eval.db"
    engine = create_engine(f"sqlite:///{tmp_db.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    try:
        clients_by_gstin = {}
        for cdata in SYNTHETIC_CLIENTS:
            c = Client(**cdata)
            db.add(c)
            db.flush()
            clients_by_gstin[c.gstin] = c

        fys_by_label = {}
        for label, s, e, d in FINANCIAL_YEARS:
            fy = FinancialYear(label=label, start_date=s, end_date=e, is_active=True, is_default=d)
            db.add(fy)
            db.flush()
            fys_by_label[label] = fy
        db.commit()

        fields = [
            "supplier_gstin",
            "invoice_number",
            "invoice_date",
            "taxable_value",
            "cgst_amount",
            "sgst_amount",
            "igst_amount",
            "total_amount",
        ]
        field_correct = {f: 0 for f in fields}
        field_total = {f: 0 for f in fields}
        format_counts = {"pdf": 0, "image": 0}
        format_exact = {"pdf": 0, "image": 0}

        error_detection = {}
        clean_false_positives = 0
        clean_total = 0

        t0 = time.time()
        for idx, rec in enumerate(records, start=1):
            fpath = ROOT / rec["relative_path"]
            client = clients_by_gstin[rec["buyer_gstin"]]
            fy = fys_by_label[rec["financial_year"]]

            _, _, ext_data = extract_invoice_from_file(fpath, client_gstin=client.gstin)

            fmt_key = "pdf" if rec["file_format"] == "pdf" else "image"
            format_counts[fmt_key] += 1

            all_match = True
            for f in fields:
                field_total[f] += 1
                expected = rec[f]
                actual = getattr(ext_data, f)
                if f in {"taxable_value", "cgst_amount", "sgst_amount", "igst_amount", "total_amount"}:
                    ok = actual is not None and abs(float(actual) - float(expected)) <= 0.05
                elif f == "supplier_gstin":
                    ok = (actual or "") == (expected or "")
                elif f == "invoice_date":
                    ok = (actual or "") == (expected or "")
                else:
                    ok = (actual or "").strip() == (expected or "").strip()

                if ok:
                    field_correct[f] += 1
                else:
                    all_match = False

            if all_match:
                format_exact[fmt_key] += 1

            # Save to eval DB and validate
            doc = Document(
                client_id=client.id,
                financial_year_id=fy.id,
                original_filename=rec["filename"],
                stored_filename=f"eval_{idx}_{rec['filename']}",
                file_path=rec["filename"],
                file_extension=fpath.suffix.lower(),
                mime_type="application/pdf" if fmt_key == "pdf" else "image/png",
                file_size=fpath.stat().st_size,
                file_hash=f"eval_{idx}",
                extraction_method=ext_data.extraction_method,
                extraction_confidence=ext_data.overall_confidence,
                status="Extracted",
            )
            db.add(doc)
            db.flush()

            from datetime import datetime
            parsed_dt = None
            if ext_data.invoice_date:
                try:
                    parsed_dt = datetime.strptime(ext_data.invoice_date, "%Y-%m-%d").date()
                except ValueError:
                    parsed_dt = None

            inv = Invoice(
                document_id=doc.id,
                client_id=client.id,
                financial_year_id=fy.id,
                supplier_name=ext_data.supplier_name,
                supplier_gstin=ext_data.supplier_gstin,
                supplier_state=ext_data.supplier_state,
                supplier_state_code=ext_data.supplier_state_code,
                buyer_name=ext_data.buyer_name,
                buyer_gstin=ext_data.buyer_gstin,
                invoice_number=ext_data.invoice_number,
                invoice_date=parsed_dt,
                invoice_date_raw=ext_data.invoice_date_raw,
                place_of_supply=ext_data.place_of_supply,
                place_of_supply_code=ext_data.place_of_supply_code,
                taxable_value=ext_data.taxable_value,
                cgst_amount=ext_data.cgst_amount,
                sgst_amount=ext_data.sgst_amount,
                igst_amount=ext_data.igst_amount,
                cess_amount=ext_data.cess_amount,
                round_off=ext_data.round_off,
                total_amount=ext_data.total_amount,
                declared_gst_rate=ext_data.declared_gst_rate,
            )
            db.add(inv)
            db.flush()

            rep = validate_invoice_record(db, inv)
            planted = rec["planted_error"]
            if planted == "none":
                clean_total += 1
                if rep.critical_count > 0:
                    clean_false_positives += 1
            else:
                bucket = error_detection.setdefault(planted, {"total": 0, "caught": 0})
                bucket["total"] += 1
                if rep.critical_count > 0:
                    bucket["caught"] += 1

        elapsed = round(time.time() - t0, 2)
        field_accuracy = {
            f: round((field_correct[f] / field_total[f]) * 100.0, 2) for f in fields
        }
        overall_field_acc = round(
            sum(field_correct.values()) / sum(field_total.values()) * 100.0, 2
        )

        summary = {
            "total_invoices": len(records),
            "elapsed_seconds": elapsed,
            "pdf_invoices": format_counts["pdf"],
            "pdf_all_fields_exact": format_exact["pdf"],
            "image_invoices": format_counts["image"],
            "image_all_fields_exact": format_exact["image"],
            "overall_field_accuracy_pct": overall_field_acc,
            "field_accuracy_pct": field_accuracy,
            "clean_invoices_total": clean_total,
            "clean_false_positives": clean_false_positives,
            "error_detection": error_detection,
        }

        reports_dir = ROOT / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        (reports_dir / "extraction_accuracy.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

        md_lines = [
            "# GSTFlow Extraction & Validation Accuracy Report",
            "",
            f"- **Total Synthetic Invoices Evaluated:** {len(records)} ({format_counts['pdf']} PDF, {format_counts['image']} Image)",
            f"- **Execution Time:** {elapsed}s",
            f"- **Overall Field-Level Accuracy:** {overall_field_acc}%",
            f"- **PDF Exact Invoice Match:** {format_exact['pdf']} / {format_counts['pdf']}",
            f"- **Image (Tesseract OCR) Exact Invoice Match:** {format_exact['image']} / {format_counts['image']}",
            f"- **Clean Invoices Passing Without Critical Errors:** {clean_total - clean_false_positives} / {clean_total}",
            "",
            "## Per-Field Extraction Accuracy",
            "",
            "| Field | Accuracy (%) | Matched / Total |",
            "|---|---:|---:|",
        ]
        for f in fields:
            md_lines.append(f"| `{f}` | {field_accuracy[f]}% | {field_correct[f]} / {field_total[f]} |")

        md_lines.extend([
            "",
            "## Planted Error Detection Results",
            "",
            "| Planted Error Type | Caught / Total | Detection Rate |",
            "|---|---:|---:|",
        ])
        for err_type, stats in sorted(error_detection.items()):
            rate = round(stats["caught"] / stats["total"] * 100.0, 1) if stats["total"] else 0.0
            md_lines.append(f"| `{err_type}` | {stats['caught']} / {stats['total']} | {rate}% |")

        (reports_dir / "extraction_accuracy_report.md").write_text("\n".join(md_lines), encoding="utf-8")
        return summary
    finally:
        db.close()
        engine.dispose()


if __name__ == "__main__":
    res = evaluate()
    print(json.dumps(res, indent=2))
