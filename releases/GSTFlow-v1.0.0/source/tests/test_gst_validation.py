"""Automated unit tests for GST Validation Engine."""

from datetime import date
from app.models.client import Client, FinancialYear
from app.models.invoice import Document, Invoice, InvoiceLineItem
from app.services.gst_constants import make_valid_gstin
from app.services.gst_validator import validate_gstin_string, validate_invoice_record


def _make_invoice(db, *, client, fy, **overrides) -> Invoice:
    doc = Document(
        client_id=client.id,
        financial_year_id=fy.id,
        original_filename="unit_test.pdf",
        stored_filename=f"unit_{overrides.get('invoice_number', 'x')}_{id(overrides)}.pdf",
        file_path="unit.pdf",
        file_extension=".pdf",
        mime_type="application/pdf",
        file_size=100,
        file_hash=f"hash_{id(overrides)}_{overrides.get('invoice_number', '0')}",
        status="Extracted",
    )
    db.add(doc)
    db.flush()

    defaults = {
        "document_id": doc.id,
        "client_id": client.id,
        "financial_year_id": fy.id,
        "supplier_name": "Apex Synthetic Suppliers",
        "supplier_gstin": make_valid_gstin("27", "AABCA1101C", "1"),
        "supplier_state": "Maharashtra",
        "supplier_state_code": "27",
        "buyer_name": client.name,
        "buyer_gstin": client.gstin,
        "invoice_number": "INV-UNIT-001",
        "invoice_date": date(2026, 5, 10),
        "place_of_supply": client.state_name,
        "place_of_supply_code": client.state_code,
        "taxable_value": 10000.0,
        "cgst_amount": 900.0,
        "sgst_amount": 900.0,
        "igst_amount": 0.0,
        "cess_amount": 0.0,
        "discount_amount": 0.0,
        "round_off": 0.0,
        "total_amount": 11800.0,
        "declared_gst_rate": 18.0,
    }
    defaults.update(overrides)
    inv = Invoice(**defaults)
    db.add(inv)
    db.flush()
    return inv


def test_valid_gstin():
    g = make_valid_gstin("27", "AABCU9603R", "1")
    issues = validate_gstin_string(g)
    assert any(i.rule_id == "GSTIN_VALID" and i.passed for i in issues)
    assert not any(not i.passed for i in issues)


def test_invalid_gstin_format():
    issues = validate_gstin_string("27ABC123456Z9")
    assert any(not i.passed and i.severity == "Critical" for i in issues)


def test_wrong_gstin_checksum():
    valid = make_valid_gstin("29", "AAKFK7392M", "1")
    bad_char = "X" if valid[-1] != "X" else "Y"
    bad = valid[:-1] + bad_char
    issues = validate_gstin_string(bad)
    chk = [i for i in issues if i.rule_id == "GSTIN_CHECKSUM"]
    assert len(chk) == 1
    assert chk[0].severity == "Critical"
    assert chk[0].expected_value == valid


def test_invalid_state_code():
    bad = "99AABCU9603R1Z5"
    issues = validate_gstin_string(bad)
    assert any(i.rule_id == "GSTIN_STATE_CODE" and not i.passed for i in issues)


def test_cgst_sgst_mismatch(db_session):
    client = db_session.query(Client).filter(Client.state_code == "27").first()
    fy = db_session.query(FinancialYear).filter(FinancialYear.is_default.is_(True)).first()
    inv = _make_invoice(db_session, client=client, fy=fy, cgst_amount=1200.0, sgst_amount=600.0)
    report = validate_invoice_record(db_session, inv)
    assert any(i.rule_id == "TAX_CGST_SGST_MISMATCH" and not i.passed for i in report.results)
    assert report.critical_count >= 1


def test_igst_mismatch_intrastate_and_interstate(db_session):
    mh_client = db_session.query(Client).filter(Client.state_code == "27").first()
    fy = db_session.query(FinancialYear).filter(FinancialYear.is_default.is_(True)).first()

    # Intrastate supplier (27) wrongly charging IGST
    inv_intra = _make_invoice(
        db_session,
        client=mh_client,
        fy=fy,
        invoice_number="INV-INTRA-ERR",
        cgst_amount=0.0,
        sgst_amount=0.0,
        igst_amount=1800.0,
    )
    rep1 = validate_invoice_record(db_session, inv_intra)
    assert any(i.rule_id == "TAX_IGST_ON_INTRASTATE" and not i.passed for i in rep1.results)

    # Interstate supplier (24) wrongly charging CGST + SGST
    inv_inter = _make_invoice(
        db_session,
        client=mh_client,
        fy=fy,
        invoice_number="INV-INTER-ERR",
        supplier_gstin=make_valid_gstin("24", "AABCN4404F", "1"),
        supplier_state="Gujarat",
        supplier_state_code="24",
        cgst_amount=900.0,
        sgst_amount=900.0,
        igst_amount=0.0,
    )
    rep2 = validate_invoice_record(db_session, inv_inter)
    assert any(i.rule_id == "TAX_CGST_SGST_ON_INTERSTATE" and not i.passed for i in rep2.results)


def test_state_code_mismatch(db_session):
    client = db_session.query(Client).filter(Client.state_code == "27").first()
    fy = db_session.query(FinancialYear).filter(FinancialYear.is_default.is_(True)).first()
    inv = _make_invoice(
        db_session,
        client=client,
        fy=fy,
        supplier_state="Gujarat",
        supplier_state_code="24",
    )
    rep = validate_invoice_record(db_session, inv)
    assert any(i.rule_id == "STATE_SUPPLIER_MISMATCH" and not i.passed for i in rep.results)


def test_incorrect_invoice_total(db_session):
    client = db_session.query(Client).filter(Client.state_code == "27").first()
    fy = db_session.query(FinancialYear).filter(FinancialYear.is_default.is_(True)).first()
    inv = _make_invoice(db_session, client=client, fy=fy, total_amount=12500.0)
    rep = validate_invoice_record(db_session, inv)
    assert any(i.rule_id == "ARITH_INVOICE_TOTAL" and not i.passed for i in rep.results)


def test_rounding_mismatch(db_session):
    client = db_session.query(Client).filter(Client.state_code == "27").first()
    fy = db_session.query(FinancialYear).filter(FinancialYear.is_default.is_(True)).first()
    inv = _make_invoice(db_session, client=client, fy=fy, total_amount=11800.65)
    rep = validate_invoice_record(db_session, inv)
    assert any(i.rule_id == "ARITH_ROUNDING_MISMATCH" and not i.passed for i in rep.results)


def test_duplicate_invoice(db_session):
    client = db_session.query(Client).filter(Client.state_code == "27").first()
    fy = db_session.query(FinancialYear).filter(FinancialYear.is_default.is_(True)).first()
    sup_gstin = make_valid_gstin("27", "AABCA1101C", "1")
    _make_invoice(db_session, client=client, fy=fy, supplier_gstin=sup_gstin, invoice_number="DUP-2026-01")
    inv2 = _make_invoice(db_session, client=client, fy=fy, supplier_gstin=sup_gstin, invoice_number="DUP-2026-01")
    db_session.commit()
    rep = validate_invoice_record(db_session, inv2)
    assert any(i.rule_id == "DUP_INVOICE_NUMBER" and not i.passed for i in rep.results)


def test_missing_fields(db_session):
    client = db_session.query(Client).filter(Client.state_code == "27").first()
    fy = db_session.query(FinancialYear).filter(FinancialYear.is_default.is_(True)).first()
    inv = _make_invoice(
        db_session,
        client=client,
        fy=fy,
        supplier_gstin=None,
        invoice_number=None,
        invoice_date=None,
        taxable_value=None,
        total_amount=None,
    )
    rep = validate_invoice_record(db_session, inv)
    failed_ids = {i.rule_id for i in rep.results if not i.passed}
    assert "GSTIN_SUPPLIER_MISSING" in failed_ids
    assert "MISSING_INVOICE_NUMBER" in failed_ids
    assert "MISSING_INVOICE_DATE" in failed_ids
    assert "MISSING_TAXABLE_VALUE" in failed_ids
    assert "MISSING_TOTAL_AMOUNT" in failed_ids
