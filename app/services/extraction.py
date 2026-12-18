"""Structured GST invoice extraction pipeline (PyMuPDF + OCR + Regex + Optional LLM)."""

from datetime import datetime
import logging
from pathlib import Path
import re
from typing import Any, Optional

from app.schemas.invoice import ExtractedField, ExtractedInvoiceData, ExtractedLineItem
from app.services.gst_constants import GST_STATE_CODES, resolve_state_code
from app.services.llm_adapter import extract_with_optional_llm
from app.services.ocr_processor import OCRUnavailableError, ocr_image_file, ocr_pil_image
from app.services.pdf_processor import extract_pdf_text, render_pdf_pages_to_images

logger = logging.getLogger(__name__)

# Matches valid or near-valid 15-char GSTIN tokens (plus OCR/intentional variants)
GSTIN_TOKEN_RE = re.compile(r"\b[0-9]{2}[A-Z0-9]{10,13}\b")
LABELED_GSTIN_RE = re.compile(
    r"(?:Supplier\s+GSTIN|Seller\s+GSTIN|Vendor\s+GSTIN|GSTIN(?:\s*/\s*UIN)?|GST\s*No\.?)\s*[:\-]?\s*([A-Z0-9]{8,18})",
    re.IGNORECASE,
)
BUYER_GSTIN_RE = re.compile(
    r"(?:Buyer\s+GSTIN|Bill\s*To\s+GSTIN|Customer\s+GSTIN|Recipient\s+GSTIN|Client\s+GSTIN)\s*[:\-]?\s*([A-Z0-9]{8,18})",
    re.IGNORECASE,
)

DATE_FORMATS = [
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%d.%m.%Y",
    "%d-%b-%Y",
    "%d %b %Y",
    "%d-%B-%Y",
    "%d %B %Y",
    "%Y/%m/%d",
]


def _parse_number(raw: Optional[str]) -> Optional[float]:
    if not raw:
        return None
    cleaned = re.sub(r"[₹$,\s]", "", str(raw)).replace("Rs.", "").replace("INR", "").strip()
    # Handle trailing minus or leading +/-
    m = re.search(r"[-+]?\d+(?:\.\d+)?", cleaned)
    if not m:
        return None
    try:
        return round(float(m.group(0)), 2)
    except ValueError:
        return None


def _parse_date(raw: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    if not raw:
        return None, None
    cleaned = re.sub(r"\s+", " ", raw.strip()).rstrip(",.")
    if cleaned.lower() in {"na", "n/a", "none", "missing", "-", "--"}:
        return None, raw.strip()
    for fmt in DATE_FORMATS:
        try:
            dt = datetime.strptime(cleaned, fmt).date()
            return dt.isoformat(), cleaned
        except ValueError:
            continue
    return None, cleaned


def _derive_fy_from_iso(iso_date: Optional[str]) -> Optional[str]:
    if not iso_date:
        return None
    try:
        dt = datetime.strptime(iso_date, "%Y-%m-%d").date()
        start_year = dt.year if dt.month >= 4 else dt.year - 1
        return f"{start_year}-{str(start_year + 1)[-2:]}"
    except ValueError:
        return None


def _extract_labeled_money(text: str, label_patterns: list[str]) -> Optional[float]:
    for pat in label_patterns:
        regex = re.compile(
            rf"(?:^|\n|\s){pat}\s*(?:@?\s*\d+(?:\.\d+)?\s*%?)?\s*[:\-]?\s*(?:Rs\.?|INR|₹)?\s*([-+]?\s*\d[\d,]*\.?\d*)",
            re.IGNORECASE,
        )
        matches = regex.findall(text)
        if matches:
            val = _parse_number(matches[-1])
            if val is not None:
                return val
    return None


def _extract_line_items(text: str) -> list[ExtractedLineItem]:
    items: list[ExtractedLineItem] = []
    # Match rows like: "1 | Office Laptop Pro | 8471 | 2 | 45000.00 | 90000.00 | 18% | 16200.00"
    # Or whitespace-separated rows in PDF text
    pipe_row_re = re.compile(
        r"^\s*(\d{1,2})\s*\|\s*(.+?)\s*\|\s*(\d{4,8})\s*\|\s*([\d.]+)\s*\|\s*([\d,]+\.?\d*)\s*\|\s*([\d,]+\.?\d*)\s*\|\s*([\d.]+)%?\s*\|\s*([\d,]+\.?\d*)",
        re.MULTILINE,
    )
    for m in pipe_row_re.finditer(text):
        items.append(
            ExtractedLineItem(
                line_number=int(m.group(1)),
                description=m.group(2).strip(),
                hsn_sac=m.group(3).strip(),
                quantity=float(m.group(4)),
                unit_price=_parse_number(m.group(5)) or 0.0,
                taxable_amount=_parse_number(m.group(6)) or 0.0,
                gst_rate=float(m.group(7)),
                tax_amount=_parse_number(m.group(8)) or 0.0,
            )
        )
    if items:
        return items

    # Fallback: table rows formatted across lines or spaces with HSN (4-8 digits) followed by numbers
    space_row_re = re.compile(
        r"^\s*(\d{1,2})\s+([A-Za-z][A-Za-z0-9\s,&/\-()]{3,65}?)\s+(\d{4,8})\s+(\d+(?:\.\d+)?)\s+(?:Rs\.?|₹)?([\d,]+\.\d{2})\s+(?:Rs\.?|₹)?([\d,]+\.\d{2})\s+(\d+(?:\.\d+)?)%\s+(?:Rs\.?|₹)?([\d,]+\.\d{2})",
        re.MULTILINE,
    )
    for m in space_row_re.finditer(text):
        items.append(
            ExtractedLineItem(
                line_number=int(m.group(1)),
                description=re.sub(r"\s+", " ", m.group(2)).strip(),
                hsn_sac=m.group(3).strip(),
                quantity=float(m.group(4)),
                unit_price=_parse_number(m.group(5)) or 0.0,
                taxable_amount=_parse_number(m.group(6)) or 0.0,
                gst_rate=float(m.group(7)),
                tax_amount=_parse_number(m.group(8)) or 0.0,
            )
        )
    return items


def parse_invoice_text(
    raw_text: str,
    *,
    source_method: str = "pdf_text",
    base_confidence: float = 0.94,
    client_gstin: Optional[str] = None,
) -> ExtractedInvoiceData:
    """Parse extracted text into a strict ExtractedInvoiceData Pydantic object."""
    text = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]

    # 1. Supplier & Buyer GSTIN
    supplier_gstin: Optional[str] = None
    buyer_gstin: Optional[str] = None

    buyer_match = BUYER_GSTIN_RE.search(text)
    if buyer_match:
        cand = buyer_match.group(1).strip().upper()
        if cand not in {"MISSING", "NONE", "NA"}:
            buyer_gstin = cand

    sup_explicit = re.search(
        r"(?:Supplier\s+GSTIN|Seller\s+GSTIN|Vendor\s+GSTIN)\s*[:\-]?\s*([A-Z0-9\-]{6,20})",
        text,
        re.IGNORECASE,
    )
    if sup_explicit:
        cand = sup_explicit.group(1).strip().upper()
        if cand not in {"MISSING", "NONE", "NA", "NOT"} and not cand.startswith("MISSING"):
            supplier_gstin = cand
    else:
        # Look for all labeled GSTINs, excluding buyer GSTIN
        all_labeled = [m.group(1).strip().upper() for m in LABELED_GSTIN_RE.finditer(text)]
        for tok in all_labeled:
            if tok in {"MISSING", "NONE", "NA"}:
                continue
            if buyer_gstin and tok == buyer_gstin:
                continue
            if client_gstin and tok == client_gstin.upper() and len(all_labeled) > 1:
                buyer_gstin = buyer_gstin or tok
                continue
            supplier_gstin = tok
            break

        if not supplier_gstin:
            # Regex token scan in text
            tokens = GSTIN_TOKEN_RE.findall(text.upper())
            for tok in tokens:
                if len(tok) == 15:
                    if buyer_gstin and tok == buyer_gstin:
                        continue
                    if client_gstin and tok == client_gstin.upper() and not buyer_gstin:
                        buyer_gstin = tok
                        continue
                    supplier_gstin = tok
                    break

    # 2. Supplier Name & State
    supplier_name: Optional[str] = None
    m_sup_name = re.search(
        r"(?:Supplier\s*Name|Supplier|Sold\s*By|Vendor|From)\s*[:\-]\s*([A-Za-z0-9][A-Za-z0-9\s.&,()\-]{2,80})",
        text,
        re.IGNORECASE,
    )
    if m_sup_name:
        candidate = m_sup_name.group(1).split("\n")[0].strip()
        if not re.match(r"^(GSTIN|Address|State|Invoice)\b", candidate, re.I):
            supplier_name = candidate
    if not supplier_name:
        for ln in lines[:8]:
            if any(k in ln.lower() for k in ["tax invoice", "gstin", "synthetic", "original for", "invoice no", "date"]):
                continue
            if len(ln) >= 4:
                supplier_name = ln[:120]
                break

    buyer_name: Optional[str] = None
    m_buyer_name = re.search(
        r"(?:Buyer\s*Name|Buyer|Bill\s*To|Billed\s*To|Customer|Recipient)\s*[:\-]\s*([A-Za-z0-9][A-Za-z0-9\s.&,()\-]{2,80})",
        text,
        re.IGNORECASE,
    )
    if m_buyer_name:
        buyer_name = m_buyer_name.group(1).split("\n")[0].strip()

    supplier_state: Optional[str] = None
    supplier_state_code: Optional[str] = None
    m_sup_state = re.search(
        r"(?:Supplier\s+State|Seller\s+State|Vendor\s+State)\s*[:\-]\s*([A-Za-z0-9\s()\-]{2,60})",
        text,
        re.IGNORECASE,
    )
    if m_sup_state:
        raw_st = m_sup_state.group(1).split("\n")[0].strip()
        supplier_state_code = resolve_state_code(raw_st)
        supplier_state = (
            GST_STATE_CODES.get(supplier_state_code, raw_st) if supplier_state_code else raw_st
        )

    # 3. Invoice Number
    invoice_number: Optional[str] = None
    m_inv_no = re.search(
        r"(?:Tax\s+)?(?:Invoice\s*No\.?|Invoice\s*Number|Inv\.?\s*No\.?|Bill\s*No\.?|Invoice\s*#)\s*[:\-]?\s*([A-Za-z0-9][A-Za-z0-9\-/]{2,40})",
        text,
        re.IGNORECASE,
    )
    if m_inv_no:
        cand = m_inv_no.group(1).strip()
        if cand.upper() not in {"DATE", "MISSING", "NA", "NONE"}:
            invoice_number = cand

    # 4. Invoice Date
    invoice_date_iso: Optional[str] = None
    invoice_date_raw: Optional[str] = None
    m_date = re.search(
        r"(?:Invoice\s*Date|Inv\.?\s*Date|Date\s*of\s*Issue|Dated|Date)\s*[:\-]?\s*([0-9]{1,4}[-/.][0-9A-Za-z]{1,9}[-/.][0-9]{2,4}|[0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{4})",
        text,
        re.IGNORECASE,
    )
    if m_date:
        invoice_date_iso, invoice_date_raw = _parse_date(m_date.group(1))
    else:
        m_missing_date = re.search(r"(?:Invoice\s*Date|Date)\s*[:\-]\s*(MISSING|N/?A|NONE|--)", text, re.I)
        if m_missing_date:
            invoice_date_raw = m_missing_date.group(1)

    # 5. Place of Supply
    place_of_supply: Optional[str] = None
    place_of_supply_code: Optional[str] = None
    m_pos = re.search(
        r"(?:Place\s+of\s+Supply|P\.?O\.?S\.?)\s*[:\-]?\s*([A-Za-z0-9\s()\-]{2,60})",
        text,
        re.IGNORECASE,
    )
    if m_pos:
        raw_pos = m_pos.group(1).split("\n")[0].strip()
        # Strip trailing labels if on same line
        raw_pos = re.split(r"\b(?:State\s*Code|Invoice|Buyer|GSTIN)\b", raw_pos, flags=re.I)[0].strip()
        place_of_supply_code = resolve_state_code(raw_pos)
        place_of_supply = (
            GST_STATE_CODES.get(place_of_supply_code, raw_pos) if place_of_supply_code else raw_pos
        )

    # 6. Financial totals
    taxable_value = _extract_labeled_money(
        text,
        [r"Total\s+Taxable\s+Value", r"Taxable\s+Value", r"Taxable\s+Amount", r"Sub\s*Total"],
    )
    cgst_amount = _extract_labeled_money(text, [r"CGST(?:\s+Amount)?", r"Central\s+GST"]) or 0.0
    sgst_amount = _extract_labeled_money(text, [r"SGST(?:\s*/\s*UTGST)?(?:\s+Amount)?", r"State\s+GST"]) or 0.0
    igst_amount = _extract_labeled_money(text, [r"IGST(?:\s+Amount)?", r"Integrated\s+GST"]) or 0.0
    cess_amount = _extract_labeled_money(text, [r"GST\s+Cess", r"Cess(?:\s+Amount)?"]) or 0.0
    discount_amount = _extract_labeled_money(text, [r"Total\s+Discount", r"Discount"]) or 0.0
    round_off = _extract_labeled_money(text, [r"Round\s*Off", r"Rounding"]) or 0.0
    total_amount = _extract_labeled_money(
        text,
        [r"Grand\s+Total", r"Total\s+Invoice\s+(?:Value|Amount)", r"Net\s+Payable", r"Invoice\s+Total", r"Total\s+Amount"],
    )

    declared_gst_rate: Optional[float] = None
    m_rate = re.search(r"(?:GST\s*Rate|Tax\s*Rate)\s*[:\-]?\s*(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    if m_rate:
        declared_gst_rate = float(m_rate.group(1))

    line_items = _extract_line_items(text)
    if declared_gst_rate is None and line_items:
        rates = {li.gst_rate for li in line_items if li.gst_rate > 0}
        if len(rates) == 1:
            declared_gst_rate = next(iter(rates))

    # Optional LLM supplement for missing critical fields
    llm_data = extract_with_optional_llm(text)
    llm_used = False
    if llm_data:
        llm_used = True
        supplier_name = supplier_name or llm_data.get("supplier_name")
        supplier_gstin = supplier_gstin or llm_data.get("supplier_gstin")
        buyer_name = buyer_name or llm_data.get("buyer_name")
        buyer_gstin = buyer_gstin or llm_data.get("buyer_gstin")
        invoice_number = invoice_number or llm_data.get("invoice_number")
        if not invoice_date_iso and llm_data.get("invoice_date"):
            invoice_date_iso, invoice_date_raw = _parse_date(str(llm_data.get("invoice_date")))
        if taxable_value is None and llm_data.get("taxable_value") is not None:
            taxable_value = _parse_number(str(llm_data["taxable_value"]))
        if total_amount is None and llm_data.get("total_amount") is not None:
            total_amount = _parse_number(str(llm_data["total_amount"]))

    # Build per-field metadata (Requirement 7)
    def meta(val: Any, weight_conf: float = base_confidence, is_llm: bool = False) -> ExtractedField:
        if val is None or val == "":
            return ExtractedField(value=None, confidence=0.0, source="missing", editable=True)
        src = "llm" if is_llm else source_method
        return ExtractedField(value=val, confidence=round(weight_conf, 3), source=src, editable=True)

    fields_meta = {
        "supplier_name": meta(supplier_name, base_confidence * 0.96),
        "supplier_gstin": meta(supplier_gstin, base_confidence),
        "supplier_state": meta(supplier_state, base_confidence * 0.95),
        "buyer_name": meta(buyer_name, base_confidence * 0.92),
        "buyer_gstin": meta(buyer_gstin, base_confidence),
        "invoice_number": meta(invoice_number, base_confidence),
        "invoice_date": meta(invoice_date_iso, base_confidence * 0.98),
        "place_of_supply": meta(place_of_supply, base_confidence * 0.94),
        "taxable_value": meta(taxable_value, base_confidence),
        "cgst_amount": meta(cgst_amount, base_confidence * 0.97),
        "sgst_amount": meta(sgst_amount, base_confidence * 0.97),
        "igst_amount": meta(igst_amount, base_confidence * 0.97),
        "total_amount": meta(total_amount, base_confidence),
    }

    key_fields = [
        "supplier_gstin",
        "invoice_number",
        "invoice_date",
        "taxable_value",
        "total_amount",
    ]
    overall_conf = round(sum(fields_meta[k].confidence for k in key_fields) / len(key_fields), 3)

    missing_keys = [k for k in key_fields if fields_meta[k].value is None]
    reason = None
    if missing_keys:
        reason = f"Missing or unparsed key fields: {', '.join(missing_keys)}"
    elif overall_conf < 0.78:
        reason = f"Low extraction confidence ({overall_conf:.0%})"

    return ExtractedInvoiceData(
        supplier_name=supplier_name,
        supplier_gstin=supplier_gstin,
        supplier_state=supplier_state,
        supplier_state_code=supplier_state_code,
        buyer_name=buyer_name,
        buyer_gstin=buyer_gstin,
        invoice_number=invoice_number,
        invoice_date=invoice_date_iso,
        invoice_date_raw=invoice_date_raw,
        financial_year=_derive_fy_from_iso(invoice_date_iso),
        place_of_supply=place_of_supply,
        place_of_supply_code=place_of_supply_code,
        taxable_value=taxable_value,
        cgst_amount=cgst_amount,
        sgst_amount=sgst_amount,
        igst_amount=igst_amount,
        cess_amount=cess_amount,
        discount_amount=discount_amount,
        round_off=round_off,
        total_amount=total_amount,
        declared_gst_rate=declared_gst_rate,
        line_items=line_items,
        fields_meta=fields_meta,
        extraction_method="llm" if llm_used else source_method,
        overall_confidence=overall_conf,
        needs_manual_review_reason=reason,
    )


def extract_invoice_from_file(
    file_path: Path,
    *,
    client_gstin: Optional[str] = None,
) -> tuple[str, int, ExtractedInvoiceData]:
    """
    Full extraction pipeline for PDF or image files.
    Returns (raw_text, page_count, ExtractedInvoiceData).
    """
    ext = file_path.suffix.lower()
    if ext == ".pdf":
        text, page_count, is_scanned = extract_pdf_text(file_path)
        if not is_scanned:
            data = parse_invoice_text(
                text,
                source_method="pdf_text",
                base_confidence=0.96,
                client_gstin=client_gstin,
            )
            return text, page_count, data

        # Scanned PDF -> render pages and run Tesseract OCR
        images = render_pdf_pages_to_images(file_path)
        ocr_texts: list[str] = []
        confs: list[float] = []
        for img in images:
            t, c = ocr_pil_image(img)
            ocr_texts.append(t)
            confs.append(c)
        combined_ocr = "\n".join(ocr_texts).strip()
        avg_conf = sum(confs) / len(confs) if confs else 0.70
        data = parse_invoice_text(
            combined_ocr,
            source_method="ocr",
            base_confidence=avg_conf,
            client_gstin=client_gstin,
        )
        return combined_ocr, page_count, data

    if ext in {".jpg", ".jpeg", ".png"}:
        text, conf = ocr_image_file(file_path)
        data = parse_invoice_text(
            text,
            source_method="ocr",
            base_confidence=conf,
            client_gstin=client_gstin,
        )
        return text, 1, data

    raise ValueError(f"Unsupported file extension: {ext}")
