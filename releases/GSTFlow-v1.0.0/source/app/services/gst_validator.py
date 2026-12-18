"""Modular GST Validation Engine (deterministic, no LLM dependency)."""

from datetime import date
from typing import Optional
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.client import Client, FinancialYear
from app.models.invoice import Invoice
from app.schemas.validation import ValidationIssue, ValidationReport
from app.services.gst_constants import (
    GSTIN_FORMAT_RE,
    GST_STATE_CODES,
    PAN_FORMAT_RE,
    STANDARD_GST_RATES,
    compute_gstin_checksum,
    resolve_state_code,
)


def _fmt_money(val: Optional[float]) -> str:
    if val is None:
        return "None"
    return f"{val:.2f}"


def validate_gstin_string(gstin: Optional[str]) -> list[ValidationIssue]:
    """Validate a GSTIN string for presence, format, state code, PAN segment, and checksum."""
    issues: list[ValidationIssue] = []
    if not gstin or not str(gstin).strip():
        issues.append(
            ValidationIssue(
                rule_id="GSTIN_SUPPLIER_MISSING",
                category="GSTIN",
                field_name="supplier_gstin",
                severity="Critical",
                passed=False,
                actual_value="Missing",
                expected_value="15-character valid GSTIN",
                message="Supplier GSTIN is missing from the invoice.",
                suggested_correction="Enter the 15-character supplier GSTIN shown on the tax invoice.",
            )
        )
        return issues

    clean = str(gstin).strip().upper()
    if len(clean) != 15:
        issues.append(
            ValidationIssue(
                rule_id="GSTIN_LENGTH",
                category="GSTIN",
                field_name="supplier_gstin",
                severity="Critical",
                passed=False,
                actual_value=clean,
                expected_value="15 characters",
                message=f"Supplier GSTIN '{clean}' has length {len(clean)} instead of 15.",
                suggested_correction="Verify and correct the supplier GSTIN to 15 alphanumeric characters.",
            )
        )
        return issues

    state_code = clean[:2]
    if not state_code.isdigit() or state_code not in GST_STATE_CODES:
        issues.append(
            ValidationIssue(
                rule_id="GSTIN_STATE_CODE",
                category="GSTIN",
                field_name="supplier_gstin",
                severity="Critical",
                passed=False,
                actual_value=state_code,
                expected_value="Valid Indian GST state code (01-38, 97)",
                message=f"GSTIN prefix '{state_code}' is not a valid Indian GST state code.",
                suggested_correction="Correct the first 2 digits to a valid GST state code.",
            )
        )

    pan_part = clean[2:12]
    if not PAN_FORMAT_RE.match(pan_part):
        issues.append(
            ValidationIssue(
                rule_id="GSTIN_PAN_SEGMENT",
                category="GSTIN",
                field_name="supplier_gstin",
                severity="Critical",
                passed=False,
                actual_value=pan_part,
                expected_value="5 letters + 4 digits + 1 letter (e.g. AABCU9603R)",
                message=f"PAN segment '{pan_part}' inside GSTIN does not match Indian PAN format.",
                suggested_correction="Check characters 3-12 for OCR substitutions (e.g. 0 vs O, 1 vs I, 5 vs S).",
            )
        )

    if not GSTIN_FORMAT_RE.match(clean):
        issues.append(
            ValidationIssue(
                rule_id="GSTIN_FORMAT",
                category="GSTIN",
                field_name="supplier_gstin",
                severity="Critical",
                passed=False,
                actual_value=clean,
                expected_value="NNAAAAANNNNA1ZN",
                message=f"GSTIN '{clean}' fails structural GSTIN format validation.",
                suggested_correction="Ensure position 13 is 1-9/A-Z, position 14 is 'Z', and all segments match GSTIN format.",
            )
        )
        return issues

    # Checksum validation
    try:
        expected_check = compute_gstin_checksum(clean[:14])
        if clean[14] != expected_check:
            corrected = clean[:14] + expected_check
            issues.append(
                ValidationIssue(
                    rule_id="GSTIN_CHECKSUM",
                    category="GSTIN",
                    field_name="supplier_gstin",
                    severity="Critical",
                    passed=False,
                    actual_value=clean,
                    expected_value=corrected,
                    message=(
                        f"GSTIN checksum digit '{clean[14]}' is invalid; expected '{expected_check}' "
                        f"for prefix '{clean[:14]}'."
                    ),
                    suggested_correction=f"Verify original invoice; checksum-valid value would be {corrected}.",
                )
            )
        else:
            issues.append(
                ValidationIssue(
                    rule_id="GSTIN_VALID",
                    category="GSTIN",
                    field_name="supplier_gstin",
                    severity="Passed",
                    passed=True,
                    actual_value=clean,
                    expected_value=clean,
                    message=f"Supplier GSTIN '{clean}' passed format, state, PAN, and Mod-36 checksum checks.",
                )
            )
    except ValueError as exc:
        issues.append(
            ValidationIssue(
                rule_id="GSTIN_CHECKSUM",
                category="GSTIN",
                field_name="supplier_gstin",
                severity="Critical",
                passed=False,
                actual_value=clean,
                expected_value="Valid alphanumeric GSTIN",
                message=str(exc),
            )
        )

    return issues


def validate_invoice_record(
    db: Session,
    invoice: Invoice,
    *,
    rounding_tolerance: Optional[float] = None,
    tax_tolerance: Optional[float] = None,
) -> ValidationReport:
    """Run all modular GST validation rules against an Invoice ORM object."""
    settings = get_settings()
    r_tol = rounding_tolerance if rounding_tolerance is not None else settings.ROUNDING_TOLERANCE
    t_tol = tax_tolerance if tax_tolerance is not None else settings.TAX_TOLERANCE

    issues: list[ValidationIssue] = []

    client: Optional[Client] = (
        db.query(Client).filter(Client.id == invoice.client_id).first()
    )
    fy: Optional[FinancialYear] = (
        db.query(FinancialYear).filter(FinancialYear.id == invoice.financial_year_id).first()
    )

    # A. GSTIN Validation
    gstin_issues = validate_gstin_string(invoice.supplier_gstin)
    issues.extend(gstin_issues)

    supplier_gstin_clean = (invoice.supplier_gstin or "").strip().upper()
    gstin_state_code = (
        supplier_gstin_clean[:2]
        if len(supplier_gstin_clean) >= 2 and supplier_gstin_clean[:2] in GST_STATE_CODES
        else None
    )

    # Buyer GSTIN check against client
    if invoice.buyer_gstin:
        buyer_clean = invoice.buyer_gstin.strip().upper()
        if not GSTIN_FORMAT_RE.match(buyer_clean):
            issues.append(
                ValidationIssue(
                    rule_id="GSTIN_BUYER_FORMAT",
                    category="GSTIN",
                    field_name="buyer_gstin",
                    severity="Warning",
                    passed=False,
                    actual_value=buyer_clean,
                    expected_value=client.gstin if client else "Valid 15-char GSTIN",
                    message=f"Buyer GSTIN '{buyer_clean}' does not match standard GSTIN format.",
                    suggested_correction=f"Verify if buyer GSTIN should be {client.gstin}." if client else None,
                )
            )
        elif client and buyer_clean != client.gstin.upper():
            issues.append(
                ValidationIssue(
                    rule_id="GSTIN_BUYER_CLIENT_MISMATCH",
                    category="GSTIN",
                    field_name="buyer_gstin",
                    severity="Warning",
                    passed=False,
                    actual_value=buyer_clean,
                    expected_value=client.gstin,
                    message=(
                        f"Buyer GSTIN '{buyer_clean}' does not match selected client GSTIN '{client.gstin}'."
                    ),
                    suggested_correction="Confirm invoice belongs to this client before approving ITC.",
                )
            )

    # F. Missing Core Information
    if not invoice.invoice_number or not invoice.invoice_number.strip():
        issues.append(
            ValidationIssue(
                rule_id="MISSING_INVOICE_NUMBER",
                category="Completeness",
                field_name="invoice_number",
                severity="Critical",
                passed=False,
                actual_value="Missing",
                expected_value="Non-empty invoice number",
                message="Invoice number is missing.",
                suggested_correction="Enter the invoice number from the source document.",
            )
        )
    else:
        issues.append(
            ValidationIssue(
                rule_id="PRESENT_INVOICE_NUMBER",
                category="Completeness",
                field_name="invoice_number",
                severity="Passed",
                passed=True,
                actual_value=invoice.invoice_number,
                message="Invoice number is present.",
            )
        )

    if not invoice.invoice_date:
        issues.append(
            ValidationIssue(
                rule_id="MISSING_INVOICE_DATE",
                category="Completeness",
                field_name="invoice_date",
                severity="Critical",
                passed=False,
                actual_value=invoice.invoice_date_raw or "Missing",
                expected_value="Valid date (YYYY-MM-DD)",
                message="Invoice date is missing or could not be parsed.",
                suggested_correction="Enter the invoice date in YYYY-MM-DD format.",
            )
        )
    elif fy:
        if not (fy.start_date <= invoice.invoice_date <= fy.end_date):
            issues.append(
                ValidationIssue(
                    rule_id="DATE_FY_MISMATCH",
                    category="Completeness",
                    field_name="invoice_date",
                    severity="Warning",
                    passed=False,
                    actual_value=invoice.invoice_date.isoformat(),
                    expected_value=f"{fy.start_date.isoformat()} to {fy.end_date.isoformat()} (FY {fy.label})",
                    message=(
                        f"Invoice date {invoice.invoice_date.isoformat()} falls outside selected "
                        f"Financial Year {fy.label}."
                    ),
                    suggested_correction="Verify whether the invoice belongs to a different financial year.",
                )
            )
        else:
            issues.append(
                ValidationIssue(
                    rule_id="DATE_FY_VALID",
                    category="Completeness",
                    field_name="invoice_date",
                    severity="Passed",
                    passed=True,
                    actual_value=invoice.invoice_date.isoformat(),
                    message=f"Invoice date falls within FY {fy.label}.",
                )
            )

    # B. State & Place of Supply Validation
    declared_sup_state_code = (
        invoice.supplier_state_code
        if invoice.supplier_state_code in GST_STATE_CODES
        else resolve_state_code(invoice.supplier_state)
    )
    if gstin_state_code and declared_sup_state_code and gstin_state_code != declared_sup_state_code:
        issues.append(
            ValidationIssue(
                rule_id="STATE_SUPPLIER_MISMATCH",
                category="State & POS",
                field_name="supplier_state",
                severity="Critical",
                passed=False,
                actual_value=f"{declared_sup_state_code} ({GST_STATE_CODES.get(declared_sup_state_code, '')})",
                expected_value=f"{gstin_state_code} ({GST_STATE_CODES.get(gstin_state_code, '')})",
                message=(
                    f"Supplier GSTIN state code ({gstin_state_code} - {GST_STATE_CODES.get(gstin_state_code)}) "
                    f"does not match declared supplier state ({declared_sup_state_code} - "
                    f"{GST_STATE_CODES.get(declared_sup_state_code)})."
                ),
                suggested_correction=f"Verify supplier GSTIN or update supplier state to {GST_STATE_CODES.get(gstin_state_code)}.",
            )
        )

    pos_code = (
        invoice.place_of_supply_code
        if invoice.place_of_supply_code in GST_STATE_CODES
        else resolve_state_code(invoice.place_of_supply)
    )
    buyer_state_code = client.state_code if client else None
    effective_pos_code = pos_code or buyer_state_code

    if pos_code and buyer_state_code and pos_code != buyer_state_code:
        issues.append(
            ValidationIssue(
                rule_id="POS_CLIENT_DIFFERENCE",
                category="State & POS",
                field_name="place_of_supply",
                severity="Warning",
                passed=False,
                actual_value=f"{pos_code} ({GST_STATE_CODES.get(pos_code, '')})",
                expected_value=f"{buyer_state_code} ({GST_STATE_CODES.get(buyer_state_code, '')})",
                message=(
                    f"Place of supply ({pos_code}) differs from client registered state ({buyer_state_code}). "
                    "Verify ITC eligibility under Section 16."
                ),
                suggested_correction="Confirm whether goods/services were delivered to another state or if POS was misread.",
            )
        )

    supply_type: Optional[str] = None
    if gstin_state_code and effective_pos_code:
        supply_type = "intrastate" if gstin_state_code == effective_pos_code else "interstate"
        issues.append(
            ValidationIssue(
                rule_id="SUPPLY_TYPE_DETERMINED",
                category="State & POS",
                field_name="place_of_supply",
                severity="Information",
                passed=True,
                actual_value=supply_type.title(),
                message=(
                    f"Classified as {supply_type} supply (Supplier State: {gstin_state_code}, "
                    f"Place of Supply: {effective_pos_code})."
                ),
            )
        )

    # C. Tax Validation
    taxable = invoice.taxable_value
    cgst = float(invoice.cgst_amount or 0.0)
    sgst = float(invoice.sgst_amount or 0.0)
    igst = float(invoice.igst_amount or 0.0)
    cess = float(invoice.cess_amount or 0.0)
    discount = float(invoice.discount_amount or 0.0)
    round_off = float(invoice.round_off or 0.0)
    total = invoice.total_amount

    if taxable is None or taxable <= 0:
        issues.append(
            ValidationIssue(
                rule_id="MISSING_TAXABLE_VALUE",
                category="Arithmetic",
                field_name="taxable_value",
                severity="Critical",
                passed=False,
                actual_value=_fmt_money(taxable),
                expected_value="> 0.00",
                message="Taxable value is missing or non-positive.",
                suggested_correction="Enter the positive taxable value from the invoice.",
            )
        )

    if total is None or total <= 0:
        issues.append(
            ValidationIssue(
                rule_id="MISSING_TOTAL_AMOUNT",
                category="Arithmetic",
                field_name="total_amount",
                severity="Critical",
                passed=False,
                actual_value=_fmt_money(total),
                expected_value="> 0.00",
                message="Total invoice amount is missing or non-positive.",
                suggested_correction="Enter the grand total shown on the invoice.",
            )
        )

    total_gst = round(cgst + sgst + igst, 2)
    if taxable and taxable > 0 and total_gst == 0 and (invoice.declared_gst_rate or 0) > 0:
        issues.append(
            ValidationIssue(
                rule_id="MISSING_TAX_VALUES",
                category="Tax",
                field_name="cgst_amount",
                severity="Critical",
                passed=False,
                actual_value="0.00",
                expected_value=f"{taxable * invoice.declared_gst_rate / 100:.2f}",
                message="Tax amounts (CGST/SGST/IGST) are all zero despite positive declared GST rate.",
                suggested_correction="Enter the GST tax amounts shown on the invoice.",
            )
        )
    elif taxable and taxable > 0 and total_gst == 0 and invoice.declared_gst_rate is None:
        issues.append(
            ValidationIssue(
                rule_id="ZERO_TAX_REVIEW",
                category="Tax",
                field_name="cgst_amount",
                severity="Warning",
                passed=False,
                actual_value="0.00",
                message="All GST tax amounts are zero; verify if invoice is exempt, nil-rated, or missing tax extraction.",
            )
        )

    # Simultaneous CGST/SGST and IGST
    if (cgst > 0 or sgst > 0) and igst > 0:
        issues.append(
            ValidationIssue(
                rule_id="TAX_MIXED_INTRA_INTER",
                category="Tax",
                field_name="igst_amount",
                severity="Critical",
                passed=False,
                actual_value=f"CGST={cgst:.2f}, SGST={sgst:.2f}, IGST={igst:.2f}",
                expected_value="Either (CGST + SGST) or IGST, not both",
                message="Both CGST/SGST and IGST are present on the same invoice.",
                suggested_correction="Set IGST to 0 for intrastate supplies or CGST/SGST to 0 for interstate supplies.",
            )
        )

    # Supply type vs tax head
    if supply_type == "intrastate":
        if igst > 0.01:
            issues.append(
                ValidationIssue(
                    rule_id="TAX_IGST_ON_INTRASTATE",
                    category="Tax",
                    field_name="igst_amount",
                    severity="Critical",
                    passed=False,
                    actual_value=f"IGST={igst:.2f}",
                    expected_value=f"CGST={igst/2:.2f}, SGST={igst/2:.2f}, IGST=0.00",
                    message=(
                        f"IGST ({igst:.2f}) charged on an intrastate supply "
                        f"(State {gstin_state_code} to {effective_pos_code}). Intrastate requires CGST + SGST."
                    ),
                    suggested_correction="Split tax equally into CGST and SGST, or verify Place of Supply.",
                )
            )
        elif cgst > 0 or sgst > 0:
            if abs(cgst - sgst) > t_tol:
                half = round((cgst + sgst) / 2, 2)
                issues.append(
                    ValidationIssue(
                        rule_id="TAX_CGST_SGST_MISMATCH",
                        category="Tax",
                        field_name="cgst_amount",
                        severity="Critical",
                        passed=False,
                        actual_value=f"CGST={cgst:.2f}, SGST={sgst:.2f}",
                        expected_value=f"CGST={half:.2f}, SGST={half:.2f}",
                        message=(
                            f"CGST ({cgst:.2f}) and SGST ({sgst:.2f}) are unequal. "
                            "Under GST, CGST and SGST must be split 50/50."
                        ),
                        suggested_correction=f"Adjust CGST and SGST to {half:.2f} each (if total GST is {cgst+sgst:.2f}).",
                    )
                )
            else:
                issues.append(
                    ValidationIssue(
                        rule_id="TAX_INTRASTATE_VALID",
                        category="Tax",
                        field_name="cgst_amount",
                        severity="Passed",
                        passed=True,
                        actual_value=f"CGST={cgst:.2f}, SGST={sgst:.2f}",
                        message="Intrastate CGST + SGST split is balanced.",
                    )
                )

    elif supply_type == "interstate":
        if cgst > 0.01 or sgst > 0.01:
            issues.append(
                ValidationIssue(
                    rule_id="TAX_CGST_SGST_ON_INTERSTATE",
                    category="Tax",
                    field_name="cgst_amount",
                    severity="Critical",
                    passed=False,
                    actual_value=f"CGST={cgst:.2f}, SGST={sgst:.2f}",
                    expected_value=f"IGST={cgst + sgst:.2f}, CGST=0.00, SGST=0.00",
                    message=(
                        f"CGST/SGST ({cgst:.2f}/{sgst:.2f}) charged on an interstate supply "
                        f"(State {gstin_state_code} to {effective_pos_code}). Interstate requires IGST."
                    ),
                    suggested_correction=f"Move total tax ({cgst + sgst:.2f}) to IGST or verify supplier/POS states.",
                )
            )
        elif igst > 0:
            issues.append(
                ValidationIssue(
                    rule_id="TAX_INTERSTATE_VALID",
                    category="Tax",
                    field_name="igst_amount",
                    severity="Passed",
                    passed=True,
                    actual_value=f"IGST={igst:.2f}",
                    message="Interstate IGST application matches supplier and POS state codes.",
                )
            )

    # Check declared GST rate vs actual tax
    if taxable and taxable > 0 and invoice.declared_gst_rate is not None:
        expected_tax = round(taxable * invoice.declared_gst_rate / 100.0, 2)
        if abs(total_gst - expected_tax) > t_tol:
            issues.append(
                ValidationIssue(
                    rule_id="TAX_RATE_AMOUNT_MISMATCH",
                    category="Tax",
                    field_name="taxable_value",
                    severity="Critical",
                    passed=False,
                    actual_value=f"Total GST={total_gst:.2f}",
                    expected_value=f"{expected_tax:.2f} ({invoice.declared_gst_rate}% of {taxable:.2f})",
                    message=(
                        f"Tax amount {total_gst:.2f} does not match {invoice.declared_gst_rate}% "
                        f"of taxable value {taxable:.2f} (expected {expected_tax:.2f})."
                    ),
                    suggested_correction=f"Verify taxable value or recalculate GST at {invoice.declared_gst_rate}%.",
                )
            )
    elif taxable and taxable > 0 and total_gst > 0:
        eff_rate = round((total_gst / taxable) * 100.0, 2)
        closest_rate = min(STANDARD_GST_RATES, key=lambda r: abs(r - eff_rate))
        expected_at_closest = round(taxable * closest_rate / 100.0, 2)
        if abs(total_gst - expected_at_closest) > max(t_tol, taxable * 0.005):
            issues.append(
                ValidationIssue(
                    rule_id="TAX_NON_STANDARD_RATE",
                    category="Tax",
                    field_name="cgst_amount",
                    severity="Warning",
                    passed=False,
                    actual_value=f"{eff_rate:.2f}% ({total_gst:.2f})",
                    expected_value=f"Nearest standard slab {closest_rate}% ({expected_at_closest:.2f})",
                    message=(
                        f"Effective GST rate {eff_rate:.2f}% does not match standard GST slabs "
                        f"(nearest {closest_rate}% would be {expected_at_closest:.2f})."
                    ),
                    suggested_correction="Verify whether invoice mixes multiple tax-rate items or has a tax miscalculation.",
                )
            )

    # D. Arithmetic Validation
    if invoice.line_items:
        line_taxable_sum = round(sum(float(li.taxable_amount or 0.0) for li in invoice.line_items), 2)
        expected_taxable_after_discount = round(line_taxable_sum - discount, 2)
        if taxable is not None and abs(taxable - expected_taxable_after_discount) > t_tol and abs(taxable - line_taxable_sum) > t_tol:
            issues.append(
                ValidationIssue(
                    rule_id="ARITH_TAXABLE_VALUE_MISMATCH",
                    category="Arithmetic",
                    field_name="taxable_value",
                    severity="Critical",
                    passed=False,
                    actual_value=f"{taxable:.2f}",
                    expected_value=f"{expected_taxable_after_discount:.2f} (sum of line items)",
                    message=(
                        f"Invoice taxable value ({taxable:.2f}) does not match sum of line items "
                        f"({line_taxable_sum:.2f}, net of discount {discount:.2f}: {expected_taxable_after_discount:.2f})."
                    ),
                    suggested_correction=f"Update taxable value to {expected_taxable_after_discount:.2f} or fix line item amounts.",
                )
            )
        else:
            issues.append(
                ValidationIssue(
                    rule_id="ARITH_LINE_ITEMS_VALID",
                    category="Arithmetic",
                    field_name="taxable_value",
                    severity="Passed",
                    passed=True,
                    actual_value=f"{line_taxable_sum:.2f}",
                    message="Line-item taxable sum reconciles with invoice taxable value.",
                )
            )

        # Line-item individual arithmetic
        for li in invoice.line_items:
            if li.quantity and li.unit_price:
                calc_line = round(li.quantity * li.unit_price, 2)
                if abs(calc_line - float(li.taxable_amount or 0.0)) > t_tol:
                    issues.append(
                        ValidationIssue(
                            rule_id=f"ARITH_LINE_{li.line_number}",
                            category="Arithmetic",
                            field_name="line_items",
                            severity="Warning",
                            passed=False,
                            actual_value=f"{float(li.taxable_amount or 0.0):.2f}",
                            expected_value=f"{calc_line:.2f} ({li.quantity} x {li.unit_price:.2f})",
                            message=f"Line {li.line_number}: taxable amount does not equal quantity × unit price.",
                        )
                    )

    if taxable is not None and total is not None:
        pre_round_total = round(taxable + cgst + sgst + igst + cess, 2)
        expected_grand_total = round(pre_round_total + round_off, 2)
        diff = round(total - expected_grand_total, 2)

        if abs(round_off) > r_tol:
            issues.append(
                ValidationIssue(
                    rule_id="ARITH_ROUNDING_EXCESS",
                    category="Arithmetic",
                    field_name="round_off",
                    severity="Critical",
                    passed=False,
                    actual_value=f"{round_off:.2f}",
                    expected_value=f"Within ±{r_tol:.2f}",
                    message=(
                        f"Round-off ({round_off:.2f}) exceeds configured rounding tolerance (±{r_tol:.2f})."
                    ),
                    suggested_correction="Verify whether round-off hides a missing tax or arithmetic error.",
                )
            )

        if abs(diff) > 0.02:
            if abs(diff) <= r_tol:
                issues.append(
                    ValidationIssue(
                        rule_id="ARITH_ROUNDING_MISMATCH",
                        category="Arithmetic",
                        field_name="round_off",
                        severity="Critical",
                        passed=False,
                        actual_value=f"Total={total:.2f}, Round-off={round_off:.2f}",
                        expected_value=f"Expected total={expected_grand_total:.2f} (implied round-off diff {diff:+.2f})",
                        message=(
                            f"Rounding mismatch of {diff:+.2f}: invoice total ({total:.2f}) differs from "
                            f"computed sum ({expected_grand_total:.2f})."
                        ),
                        suggested_correction=f"Set round-off to {round(round_off + diff, 2):.2f} or verify total amount.",
                    )
                )
            else:
                issues.append(
                    ValidationIssue(
                        rule_id="ARITH_INVOICE_TOTAL",
                        category="Arithmetic",
                        field_name="total_amount",
                        severity="Critical",
                        passed=False,
                        actual_value=f"{total:.2f}",
                        expected_value=f"{expected_grand_total:.2f}",
                        message=(
                            f"Invoice grand total ({total:.2f}) does not match Taxable ({taxable:.2f}) + "
                            f"Taxes ({total_gst + cess:.2f}) + Round-off ({round_off:.2f}) = {expected_grand_total:.2f} "
                            f"(diff {diff:+.2f})."
                        ),
                        suggested_correction=f"Correct total amount to {expected_grand_total:.2f} or fix tax/taxable components.",
                    )
                )
        else:
            issues.append(
                ValidationIssue(
                    rule_id="ARITH_TOTAL_VALID",
                    category="Arithmetic",
                    field_name="total_amount",
                    severity="Passed",
                    passed=True,
                    actual_value=f"{total:.2f}",
                    message="Invoice total reconciles with taxable value, taxes, and round-off.",
                )
            )

    # E. Duplicate Detection
    if invoice.supplier_gstin and invoice.invoice_number:
        sup_g = invoice.supplier_gstin.strip().upper()
        inv_no = invoice.invoice_number.strip().upper()
        dup_query = db.query(Invoice).filter(
            Invoice.client_id == invoice.client_id,
            Invoice.financial_year_id == invoice.financial_year_id,
            func.upper(Invoice.supplier_gstin) == sup_g,
            func.upper(Invoice.invoice_number) == inv_no,
        )
        if invoice.id:
            dup_query = dup_query.filter(Invoice.id != invoice.id)
        duplicate = dup_query.first()
        if duplicate:
            issues.append(
                ValidationIssue(
                    rule_id="DUP_INVOICE_NUMBER",
                    category="Duplicate",
                    field_name="invoice_number",
                    severity="Critical",
                    passed=False,
                    actual_value=f"{inv_no} (Supplier {sup_g})",
                    expected_value="Unique invoice number per supplier/client/FY",
                    message=(
                        f"Duplicate invoice detected: Invoice '{inv_no}' from supplier '{sup_g}' "
                        f"already exists (Invoice ID #{duplicate.id}, status: {duplicate.status})."
                    ),
                    suggested_correction="Verify if this is a duplicate upload and reject if already accounted.",
                )
            )
        else:
            issues.append(
                ValidationIssue(
                    rule_id="DUP_UNIQUE_VALID",
                    category="Duplicate",
                    field_name="invoice_number",
                    severity="Passed",
                    passed=True,
                    actual_value=inv_no,
                    message="No duplicate invoice found for this supplier, client, and financial year.",
                )
            )

    # Extraction confidence advisory
    if invoice.document and invoice.document.extraction_confidence is not None:
        conf = invoice.document.extraction_confidence
        if conf < 0.78:
            issues.append(
                ValidationIssue(
                    rule_id="LOW_EXTRACTION_CONFIDENCE",
                    category="Extraction",
                    field_name="document",
                    severity="Warning",
                    passed=False,
                    actual_value=f"{conf * 100:.0f}%",
                    expected_value=">= 78%",
                    message=(
                        f"Document extraction confidence is {conf * 100:.0f}%. "
                        "Human verification against the source PDF/image is recommended."
                    ),
                )
            )

    # Compliance disclaimer (Requirement 9)
    issues.append(
        ValidationIssue(
            rule_id="COMPLIANCE_PROFESSIONAL_REVIEW",
            category="Compliance",
            field_name="status",
            severity="Information",
            passed=True,
            message=(
                "Automated GSTIN and arithmetic checks do not establish full statutory GST compliance "
                "(e.g., GSTR-2B matching, HSN eligibility, blocked credits u/s 17(5)). "
                "Chartered Accountant / staff verification is required prior to ITC claim."
            ),
        )
    )

    critical_count = sum(1 for i in issues if i.severity == "Critical" and not i.passed)
    warning_count = sum(1 for i in issues if i.severity == "Warning" and not i.passed)
    info_count = sum(1 for i in issues if i.severity == "Information")
    passed_count = sum(1 for i in issues if i.severity == "Passed" and i.passed)

    requires_review = critical_count > 0 or warning_count > 0
    if critical_count > 0:
        summary = f"{critical_count} critical error(s), {warning_count} warning(s) — requires review."
    elif warning_count > 0:
        summary = f"0 critical errors, {warning_count} warning(s) — human verification advised."
    else:
        summary = f"All {passed_count} automated checks passed; ready for review/approval."

    return ValidationReport(
        results=issues,
        critical_count=critical_count,
        warning_count=warning_count,
        info_count=info_count,
        passed_count=passed_count,
        requires_human_review=requires_review,
        summary=summary,
    )
