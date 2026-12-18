"""
Reproducible Synthetic GST Purchase Invoice Generator (PDF + Image + Ground Truth).

Generates 160 synthetic invoices across multiple clients, financial years, tax slabs,
and layouts, planting all 11 required GST error types alongside clean valid invoices.
"""

import argparse
import csv
from datetime import date, timedelta
import json
from pathlib import Path
import random
import sys
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.services.gst_constants import GST_STATE_CODES, make_valid_gstin
from app.services.seed_service import SYNTHETIC_CLIENTS

SYNTHETIC_SUPPLIERS = [
    ("Apex Synthetic Components Pvt Ltd", "27", "AABCA1101C"),
    ("Vanguard Synthetic Logistics LLP", "27", "AAJFV2202D"),
    ("Deccan Synthetic Steel Works", "29", "AABCD3303E"),
    ("Narmada Synthetic Chemicals Ltd", "24", "AABCN4404F"),
    ("Yamuna Synthetic Packaging Pvt Ltd", "07", "AABCY5505G"),
    ("Marina Synthetic Electronics", "33", "AABCM6606H"),
    ("Ganges Synthetic Paper Mills", "09", "AABCG7707J"),
    ("Sabarmathi Synthetic Fabrics", "24", "AABCS8808K"),
    ("Cauvery Synthetic Cloud Tech", "29", "AABCC9909L"),
    ("Godavari Synthetic Pharma", "36", "AABCG1010M"),
]

LINE_ITEM_CATALOG = [
    ("Industrial CNC Bearings (Synthetic)", "8482", 18.0, 2450.00),
    ("Commercial Ledger Paper Reams (Synthetic)", "4802", 12.0, 420.00),
    ("Enterprise Network Switch 24P (Synthetic)", "8517", 18.0, 14500.00),
    ("Organic Cotton Packing Twine (Synthetic)", "5205", 5.0, 650.00),
    ("Server Rack UPS Battery Module (Synthetic)", "8507", 28.0, 8200.00),
    ("GST Compliance Software Subscription (Synthetic)", "9983", 18.0, 12000.00),
    ("Warehouse Freight & Handling (Synthetic)", "9965", 12.0, 5600.00),
    ("Corrugated Shipping Cartons (Synthetic)", "4819", 12.0, 180.00),
]

FY_RANGES = {
    "2024-25": (date(2024, 4, 5), date(2025, 3, 25)),
    "2025-26": (date(2025, 4, 5), date(2026, 3, 25)),
    "2026-27": (date(2026, 4, 5), date(2026, 12, 10)),
}

ERROR_TYPES = [
    "incorrect_gstin_checksum",
    "invalid_gstin_format",
    "state_code_mismatch",
    "incorrect_cgst_sgst_split",
    "incorrect_igst_application",
    "incorrect_taxable_value",
    "incorrect_invoice_total",
    "duplicate_invoice_number",
    "missing_invoice_date",
    "missing_gstin",
    "rounding_mismatch",
]


def _pick_date(rng: random.Random, fy: str) -> date:
    start_d, end_d = FY_RANGES[fy]
    delta_days = (end_d - start_d).days
    return start_d + timedelta(days=rng.randint(0, delta_days))


def _render_pdf_invoice(record: dict[str, Any], out_path: Path, layout: int) -> None:
    """Render a crisp synthetic GST invoice PDF using ReportLab across 3 distinct layouts."""
    c = canvas.Canvas(str(out_path), pagesize=A4)
    w, h = A4

    # Subtle synthetic watermark banner
    c.saveState()
    c.setFillColor(colors.HexColor("#F1F5F9"))
    c.rect(0, h - 18 * mm, w, 18 * mm, fill=1, stroke=0)
    c.setFillColor(colors.HexColor("#475569"))
    c.setFont("Helvetica-Bold", 8)
    c.drawString(15 * mm, h - 11 * mm, "SYNTHETIC SAMPLE DATA - FOR GSTFLOW TESTING ONLY")
    c.drawRightString(w - 15 * mm, h - 11 * mm, f"TAX INVOICE | LAYOUT-{layout}")
    c.restoreState()

    y = h - 28 * mm
    header_color = ["#0F172A", "#1E3A5F", "#115E59"][layout % 3]

    c.setFillColor(colors.HexColor(header_color))
    c.setFont("Helvetica-Bold", 15)
    c.drawString(15 * mm, y, record["supplier_name"])
    c.setFillColor(colors.black)
    c.setFont("Helvetica", 9.5)
    y -= 6 * mm
    sup_gstin_disp = record["supplier_gstin"] if record["supplier_gstin"] else "MISSING"
    c.drawString(15 * mm, y, f"Supplier GSTIN: {sup_gstin_disp}")
    y -= 5 * mm
    c.drawString(15 * mm, y, f"Supplier State: {record['supplier_state']} ({record['supplier_state_code']})")

    # Invoice Meta Box on right
    c.setFont("Helvetica-Bold", 10)
    c.drawRightString(w - 15 * mm, h - 28 * mm, f"Invoice No: {record['invoice_number']}")
    c.setFont("Helvetica", 9.5)
    date_disp = record["invoice_date"] if record["invoice_date"] else "N/A"
    c.drawRightString(w - 15 * mm, h - 34 * mm, f"Invoice Date: {date_disp}")
    c.drawRightString(
        w - 15 * mm,
        h - 39 * mm,
        f"Place of Supply: {record['place_of_supply']} ({record['place_of_supply_code']})",
    )

    y -= 8 * mm
    c.setStrokeColor(colors.HexColor("#CBD5E1"))
    c.line(15 * mm, y, w - 15 * mm, y)
    y -= 7 * mm

    # Buyer Block
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(15 * mm, y, f"Buyer: {record['buyer_name']}")
    y -= 5 * mm
    c.setFont("Helvetica", 9.5)
    c.drawString(15 * mm, y, f"Buyer GSTIN: {record['buyer_gstin']}")
    c.drawRightString(w - 15 * mm, y, f"Financial Year: {record['financial_year']}")

    y -= 10 * mm
    # Line items header
    c.setFillColor(colors.HexColor("#E2E8F0"))
    c.rect(15 * mm, y - 2 * mm, w - 30 * mm, 7 * mm, fill=1, stroke=0)
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(17 * mm, y, "# | Description | HSN | Qty | Rate | Taxable | GST% | Tax")
    y -= 7 * mm

    c.setFont("Helvetica", 8.5)
    for item in record["line_items"]:
        row_str = (
            f"{item['line_number']} | {item['description'][:34]} | {item['hsn_sac']} | "
            f"{item['quantity']:.0f} | {item['unit_price']:.2f} | {item['taxable_amount']:.2f} | "
            f"{item['gst_rate']:.0f}% | {item['tax_amount']:.2f}"
        )
        c.drawString(17 * mm, y, row_str)
        y -= 6 * mm

    y -= 5 * mm
    c.line(15 * mm, y, w - 15 * mm, y)
    y -= 8 * mm

    # Tax & Totals Summary
    summary_x = 115 * mm
    c.setFont("Helvetica", 9.5)
    rows = [
        ("Taxable Value:", f"{record['taxable_value']:.2f}"),
        ("CGST Amount:", f"{record['cgst_amount']:.2f}"),
        ("SGST Amount:", f"{record['sgst_amount']:.2f}"),
        ("IGST Amount:", f"{record['igst_amount']:.2f}"),
        ("Cess Amount:", f"{record['cess_amount']:.2f}"),
        ("Round Off:", f"{record['round_off']:.2f}"),
    ]
    for label, val in rows:
        c.drawString(summary_x, y, label)
        c.drawRightString(w - 15 * mm, y, f"INR {val}")
        y -= 5.5 * mm

    y -= 2 * mm
    c.setFont("Helvetica-Bold", 11)
    c.drawString(summary_x, y, "Grand Total:")
    c.drawRightString(w - 15 * mm, y, f"INR {record['total_amount']:.2f}")

    c.setFont("Helvetica-Oblique", 8)
    c.setFillColor(colors.HexColor("#64748B"))
    c.drawString(
        15 * mm,
        20 * mm,
        f"Synthetic Invoice ID: {record['sample_id']} | GST Rate: {record['declared_gst_rate']:.0f}% | Synthetic Dataset",
    )
    c.save()


def _render_image_invoice(record: dict[str, Any], out_path: Path, photo_style: bool = False, rng: random.Random | None = None) -> None:
    """Render a high-resolution PNG/JPG invoice image, optionally with photographed-style tilt and paper tone."""
    bg_color = (247, 246, 241) if photo_style else (255, 255, 255)
    img = Image.new("RGB", (1654, 2100), color=bg_color)
    draw = ImageDraw.Draw(img)

    try:
        font_title = ImageFont.truetype("arialbd.ttf", 34)
        font_bold = ImageFont.truetype("arialbd.ttf", 24)
        font_reg = ImageFont.truetype("arial.ttf", 22)
        font_sm = ImageFont.truetype("arial.ttf", 19)
    except OSError:
        font_title = ImageFont.load_default()
        font_bold = font_title
        font_reg = font_title
        font_sm = font_title

    draw.rectangle([0, 0, 1654, 72], fill=(241, 245, 249))
    draw.text((50, 22), "SYNTHETIC SAMPLE DATA - TAX INVOICE (IMAGE FORMAT)", fill=(51, 65, 85), font=font_bold)

    y = 110
    draw.text((50, y), record["supplier_name"], fill=(15, 23, 42), font=font_title)
    y += 52
    sup_gstin_disp = record["supplier_gstin"] if record["supplier_gstin"] else "MISSING"
    draw.text((50, y), f"Supplier GSTIN: {sup_gstin_disp}", fill=(15, 23, 42), font=font_reg)
    draw.text((980, y), f"Invoice No: {record['invoice_number']}", fill=(15, 23, 42), font=font_bold)
    y += 38
    draw.text(
        (50, y),
        f"Supplier State: {record['supplier_state']} ({record['supplier_state_code']})",
        fill=(15, 23, 42),
        font=font_reg,
    )
    date_disp = record["invoice_date"] if record["invoice_date"] else "N/A"
    draw.text((980, y), f"Invoice Date: {date_disp}", fill=(15, 23, 42), font=font_reg)
    y += 38
    draw.text(
        (980, y),
        f"Place of Supply: {record['place_of_supply']} ({record['place_of_supply_code']})",
        fill=(15, 23, 42),
        font=font_reg,
    )

    y += 50
    draw.line([50, y, 1600, y], fill=(148, 163, 184), width=2)
    y += 25
    draw.text((50, y), f"Buyer: {record['buyer_name']}", fill=(15, 23, 42), font=font_bold)
    y += 36
    draw.text((50, y), f"Buyer GSTIN: {record['buyer_gstin']}", fill=(15, 23, 42), font=font_reg)
    draw.text((980, y), f"GST Rate: {record['declared_gst_rate']:.0f}%", fill=(15, 23, 42), font=font_reg)

    y += 55
    draw.rectangle([50, y, 1600, y + 44], fill=(226, 232, 240))
    draw.text((65, y + 10), "# | Description | HSN | Qty | Rate | Taxable | GST% | Tax", fill=(15, 23, 42), font=font_sm)
    y += 58

    for item in record["line_items"]:
        line = (
            f"{item['line_number']} | {item['description'][:28]} | {item['hsn_sac']} | "
            f"{item['quantity']:.0f} | {item['unit_price']:.2f} | {item['taxable_amount']:.2f} | "
            f"{item['gst_rate']:.0f}% | {item['tax_amount']:.2f}"
        )
        draw.text((65, y), line, fill=(15, 23, 42), font=font_sm)
        y += 38

    y += 30
    draw.line([50, y, 1600, y], fill=(148, 163, 184), width=2)
    y += 35

    totals = [
        ("Taxable Value:", f"{record['taxable_value']:.2f}"),
        ("CGST Amount:", f"{record['cgst_amount']:.2f}"),
        ("SGST Amount:", f"{record['sgst_amount']:.2f}"),
        ("IGST Amount:", f"{record['igst_amount']:.2f}"),
        ("Cess Amount:", f"{record['cess_amount']:.2f}"),
        ("Round Off:", f"{record['round_off']:.2f}"),
        ("Grand Total:", f"{record['total_amount']:.2f}"),
    ]
    for idx, (lbl, val) in enumerate(totals):
        fnt = font_bold if idx == len(totals) - 1 else font_reg
        draw.text((920, y), lbl, fill=(15, 23, 42), font=fnt)
        draw.text((1260, y), f"INR {val}", fill=(15, 23, 42), font=fnt)
        y += 42

    if photo_style:
        angle = rng.uniform(-1.1, 1.1) if rng else 0.8
        img = img.rotate(angle, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=(236, 234, 228))
        img = img.filter(ImageFilter.GaussianBlur(radius=0.35))

    if out_path.suffix.lower() in {".jpg", ".jpeg"}:
        img.save(str(out_path), format="JPEG", quality=82 if photo_style else 92)
    else:
        img.save(str(out_path), format="PNG")


def generate_dataset(output_dir: Path, count: int = 160, seed: int = 42) -> list[dict[str, Any]]:
    """Generate `count` reproducible synthetic invoices + ground truth JSON & CSV."""
    rng = random.Random(seed)
    invoices_dir = output_dir / "invoices"
    invoices_dir.mkdir(parents=True, exist_ok=True)
    for old in invoices_dir.glob("*"):
        if old.is_file():
            old.unlink()

    fys = list(FY_RANGES.keys())
    records: list[dict[str, Any]] = []

    # First 55 invoices have planted errors (5 of each of the 11 error types = 55)
    # Remaining (count - 55) are clean valid invoices
    planted_schedule: list[str | None] = []
    for err in ERROR_TYPES:
        planted_schedule.extend([err] * 5)
    while len(planted_schedule) < count:
        planted_schedule.append(None)

    # Shuffle deterministically while keeping duplicate pairs grouped properly
    # Put clean invoices first so duplicate_invoice_number can reference an earlier clean invoice!
    error_indices_start = count - len(ERROR_TYPES) * 5
    ordered_errors: list[str | None] = [None] * error_indices_start
    err_pool = []
    for err in ERROR_TYPES:
        err_pool.extend([err] * 5)
    rng.shuffle(err_pool)
    ordered_errors.extend(err_pool)

    clean_pool_for_dups: list[dict[str, Any]] = []

    for idx in range(1, count + 1):
        client = SYNTHETIC_CLIENTS[(idx - 1) % len(SYNTHETIC_CLIENTS)]
        fy = fys[(idx - 1) % len(fys)]
        sup_name, sup_state_code, sup_pan = SYNTHETIC_SUPPLIERS[(idx - 1) % len(SYNTHETIC_SUPPLIERS)]
        sup_gstin = make_valid_gstin(sup_state_code, sup_pan, "1")
        sup_state_name = GST_STATE_CODES[sup_state_code]

        inv_date = _pick_date(rng, fy)
        inv_no = f"SYN/{fy.replace('-', '')}/{idx:04d}"

        # Pick 1-3 line items with matching GST rate for clean rate verification
        chosen_rate = rng.choice([5.0, 12.0, 18.0, 28.0])
        rate_items = [it for it in LINE_ITEM_CATALOG if it[2] == chosen_rate]
        num_lines = rng.randint(1, min(3, len(rate_items)))
        picked = rng.sample(rate_items, k=num_lines)

        line_items: list[dict[str, Any]] = []
        taxable_sum = 0.0
        for lno, (desc, hsn, rate, unit_price) in enumerate(picked, start=1):
            qty = float(rng.randint(1, 8))
            line_taxable = round(qty * unit_price, 2)
            line_tax = round(line_taxable * rate / 100.0, 2)
            taxable_sum = round(taxable_sum + line_taxable, 2)
            line_items.append(
                {
                    "line_number": lno,
                    "description": desc,
                    "hsn_sac": hsn,
                    "quantity": qty,
                    "unit_price": unit_price,
                    "taxable_amount": line_taxable,
                    "gst_rate": rate,
                    "tax_amount": line_tax,
                }
            )

        is_intrastate = sup_state_code == client["state_code"]
        total_tax = round(taxable_sum * chosen_rate / 100.0, 2)
        if is_intrastate:
            cgst = round(total_tax / 2.0, 2)
            sgst = round(total_tax - cgst, 2)
            igst = 0.0
        else:
            cgst = 0.0
            sgst = 0.0
            igst = total_tax

        cess = 0.0
        round_off = 0.0
        grand_total = round(taxable_sum + cgst + sgst + igst + cess + round_off, 2)

        planted_error = ordered_errors[idx - 1]
        expected_valid = planted_error is None

        # Plant specific GST errors
        if planted_error == "incorrect_gstin_checksum":
            wrong_char = "X" if sup_gstin[-1] != "X" else "Y"
            sup_gstin = sup_gstin[:-1] + wrong_char
        elif planted_error == "invalid_gstin_format":
            sup_gstin = f"{sup_state_code}ABC123456Z9"
        elif planted_error == "state_code_mismatch":
            alt_code = "24" if sup_state_code != "24" else "27"
            sup_state_name = GST_STATE_CODES[alt_code]
            sup_state_code = alt_code
        elif planted_error == "incorrect_cgst_sgst_split":
            # Force intrastate context if needed so CGST/SGST applies, then break 50/50 split
            sup_state_code = client["state_code"]
            sup_gstin = make_valid_gstin(sup_state_code, sup_pan, "1")
            sup_state_name = GST_STATE_CODES[sup_state_code]
            igst = 0.0
            cgst = round(total_tax * 0.70, 2)
            sgst = round(total_tax - cgst, 2)
        elif planted_error == "incorrect_igst_application":
            if is_intrastate:
                # Wrongly apply IGST on intrastate
                igst = total_tax
                cgst = 0.0
                sgst = 0.0
            else:
                # Wrongly apply CGST+SGST on interstate
                cgst = round(total_tax / 2.0, 2)
                sgst = round(total_tax - cgst, 2)
                igst = 0.0
        elif planted_error == "incorrect_taxable_value":
            taxable_sum = round(taxable_sum + 500.00, 2)
            grand_total = round(taxable_sum + cgst + sgst + igst + cess + round_off, 2)
        elif planted_error == "incorrect_invoice_total":
            grand_total = round(grand_total + 250.00, 2)
        elif planted_error == "duplicate_invoice_number":
            if clean_pool_for_dups:
                ref = clean_pool_for_dups[idx % len(clean_pool_for_dups)]
                client = next(c for c in SYNTHETIC_CLIENTS if c["gstin"] == ref["buyer_gstin"])
                fy = ref["financial_year"]
                sup_name = ref["supplier_name"]
                sup_gstin = ref["supplier_gstin"]
                sup_state_code = ref["supplier_state_code"]
                sup_state_name = ref["supplier_state"]
                inv_no = ref["invoice_number"]
                is_intrastate = sup_state_code == client["state_code"]
                if is_intrastate:
                    cgst = round(total_tax / 2.0, 2)
                    sgst = round(total_tax - cgst, 2)
                    igst = 0.0
                else:
                    cgst = 0.0
                    sgst = 0.0
                    igst = total_tax
                grand_total = round(taxable_sum + cgst + sgst + igst, 2)
        elif planted_error == "missing_invoice_date":
            inv_date = None
        elif planted_error == "missing_gstin":
            sup_gstin = ""
        elif planted_error == "rounding_mismatch":
            grand_total = round(grand_total + 0.65, 2)

        # File format distribution: ~75% PDF, ~25% PNG/JPG images
        if idx % 4 == 0:
            ext = ".png" if idx % 8 == 0 else ".jpg"
        else:
            ext = ".pdf"

        sample_id = f"SYN_{idx:03d}"
        filename = f"{sample_id}_{fy}_{client['state_code']}{ext}"
        file_path = invoices_dir / filename

        rec = {
            "sample_id": sample_id,
            "filename": filename,
            "file_format": ext.lstrip("."),
            "relative_path": f"sample_data/invoices/{filename}",
            "client_name": client["name"],
            "buyer_name": client["name"],
            "buyer_gstin": client["gstin"],
            "financial_year": fy,
            "supplier_name": sup_name,
            "supplier_gstin": sup_gstin,
            "supplier_state": sup_state_name,
            "supplier_state_code": sup_state_code,
            "place_of_supply": client["state_name"],
            "place_of_supply_code": client["state_code"],
            "invoice_number": inv_no,
            "invoice_date": inv_date.isoformat() if inv_date else "",
            "declared_gst_rate": chosen_rate,
            "taxable_value": taxable_sum,
            "cgst_amount": cgst,
            "sgst_amount": sgst,
            "igst_amount": igst,
            "cess_amount": cess,
            "round_off": round_off,
            "total_amount": grand_total,
            "line_items": line_items,
            "planted_error": planted_error or "none",
            "expected_valid": expected_valid,
        }

        if ext == ".pdf":
            _render_pdf_invoice(rec, file_path, layout=(idx % 3) + 1)
        else:
            _render_image_invoice(rec, file_path, photo_style=(ext == ".jpg"), rng=rng)

        records.append(rec)
        if planted_error is None:
            clean_pool_for_dups.append(rec)

    # Write Ground Truth JSON
    gt_json = output_dir / "ground_truth.json"
    gt_json.write_text(json.dumps(records, indent=2), encoding="utf-8")

    # Write Ground Truth CSV
    gt_csv = output_dir / "ground_truth.csv"
    fieldnames = [
        "sample_id",
        "filename",
        "file_format",
        "client_name",
        "buyer_gstin",
        "financial_year",
        "supplier_name",
        "supplier_gstin",
        "supplier_state_code",
        "place_of_supply_code",
        "invoice_number",
        "invoice_date",
        "declared_gst_rate",
        "taxable_value",
        "cgst_amount",
        "sgst_amount",
        "igst_amount",
        "total_amount",
        "planted_error",
        "expected_valid",
    ]
    with gt_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in records:
            writer.writerow({k: r[k] for k in fieldnames})

    return records


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic GST invoices and ground-truth files.")
    parser.add_argument("--count", type=int, default=160, help="Number of synthetic invoices (default: 160)")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for reproducibility")
    parser.add_argument("--output", type=str, default=str(ROOT / "sample_data"), help="Output directory")
    args = parser.parse_args()

    out_dir = Path(args.output)
    records = generate_dataset(out_dir, count=args.count, seed=args.seed)
    error_counts: dict[str, int] = {}
    for r in records:
        err = r["planted_error"]
        error_counts[err] = error_counts.get(err, 0) + 1
    print(f"Generated {len(records)} synthetic invoices in {out_dir}")
    print("Distribution:", json.dumps(error_counts, indent=2))


if __name__ == "__main__":
    main()
