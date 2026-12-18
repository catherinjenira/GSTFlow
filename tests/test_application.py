"""End-to-end application integration tests (Auth, Isolation, Upload, OCR, Review, Exports, Watcher)."""

from pathlib import Path
from lxml import etree

from app.config import get_settings
from app.models.audit import AuditLog
from app.models.client import Client, FinancialYear
from app.services.export_service import validate_tally_xml
from app.services.gst_constants import make_valid_gstin
from app.services.ocr_processor import get_tesseract_status
from app.services.watcher_service import scan_watched_folder_once

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = ROOT / "sample_data" / "invoices"


def _login(client, username: str, password: str):
    return client.post("/login", data={"username": username, "password": password}, follow_redirects=False)


def test_health_and_unauthorized_access(client):
    h = client.get("/health")
    assert h.status_code == 200
    assert h.json()["database"] == "connected"

    # Unauthenticated API access returns 401
    r_api = client.get("/api/clients")
    assert r_api.status_code == 401

    # Unauthenticated HTML access redirects to /login
    r_html = client.get("/", headers={"accept": "text/html"}, follow_redirects=False)
    assert r_html.status_code == 303
    assert "/login" in r_html.headers["location"]


def test_login_and_logout_audit(client, db_session):
    bad = _login(client, "admin", "WrongPassword")
    assert bad.status_code == 401

    ok = _login(client, "admin", "Admin@1234")
    assert ok.status_code == 303

    dash = client.get("/")
    assert dash.status_code == 200
    assert "GSTFlow" in dash.text

    out = client.get("/logout", follow_redirects=False)
    assert out.status_code == 303

    actions = [a.action for a in db_session.query(AuditLog).all()]
    assert "login_failed" in actions
    assert "login" in actions
    assert "logout" in actions


def test_client_isolation_enforced(client, db_session):
    # Find MH client (accessible to staff_west) and KA client (accessible ONLY to staff_south)
    mh = db_session.query(Client).filter(Client.state_code == "27").first()
    ka = db_session.query(Client).filter(Client.state_code == "29").first()
    fy = db_session.query(FinancialYear).filter(FinancialYear.is_default.is_(True)).first()

    # Admin uploads an invoice to Karnataka client
    _login(client, "admin", "Admin@1234")
    pdf_path = next(SAMPLE_DIR.glob("SYN_*_29.pdf"))
    with pdf_path.open("rb") as f:
        up = client.post(
            "/api/invoices/upload",
            data={"client_id": str(ka.id), "financial_year_id": str(fy.id)},
            files=[("files", (pdf_path.name, f, "application/pdf"))],
        )
    assert up.status_code == 201
    ka_invoice_id = up.json()["results"][0]["invoice_id"]
    ka_doc_id = up.json()["results"][0]["document_id"]
    client.get("/logout")

    # Login as staff_west (NOT assigned to KA client)
    _login(client, "staff_west", "Staff@1234")
    # Allowed client works
    assert client.get(f"/api/clients/{mh.id}").status_code == 200
    # Forbidden client / invoice / document / export must return 403!
    assert client.get(f"/api/clients/{ka.id}").status_code == 403
    assert client.get(f"/clients/{ka.id}").status_code == 403
    assert client.get(f"/api/invoices/{ka_invoice_id}").status_code == 403
    assert client.get(f"/review/{ka_invoice_id}").status_code == 403
    assert client.get(f"/documents/{ka_doc_id}/file").status_code == 403
    assert client.get(f"/exports/csv?client_id={ka.id}").status_code == 403
    # Staff cannot access admin user creation
    assert client.post("/settings/tally", data={
        "purchase_ledger": "X", "cgst_ledger": "X", "sgst_ledger": "X",
        "igst_ledger": "X", "cess_ledger": "X", "roundoff_ledger": "X",
    }).status_code == 403


def test_pdf_upload_extraction_review_audit_and_exports(client, db_session):
    mh = db_session.query(Client).filter(Client.state_code == "27").first()
    fy = db_session.query(FinancialYear).filter(FinancialYear.label == "2024-25").first()

    _login(client, "admin", "Admin@1234")

    # 1. Invalid file upload blocked
    bad_up = client.post(
        "/api/invoices/upload",
        data={"client_id": str(mh.id), "financial_year_id": str(fy.id)},
        files=[("files", ("evil.exe", b"MZ1234", "application/octet-stream"))],
    )
    assert bad_up.status_code == 400

    # 2. Upload clean synthetic PDF (SYN_001_2024-25_27.pdf)
    clean_pdf = SAMPLE_DIR / "SYN_001_2024-25_27.pdf"
    with clean_pdf.open("rb") as f:
        up1 = client.post(
            "/api/invoices/upload",
            data={"client_id": str(mh.id), "financial_year_id": str(fy.id)},
            files=[("files", (clean_pdf.name, f, "application/pdf"))],
        )
    assert up1.status_code == 201
    res1 = up1.json()["results"][0]
    inv1_id = res1["invoice_id"]
    doc1_id = res1["document_id"]

    # Check processing status endpoint
    st = client.get(f"/api/documents/{doc1_id}/status")
    assert st.status_code == 200
    assert st.json()["extraction_method"] == "pdf_text"

    # Check extracted details
    inv1_json = client.get(f"/api/invoices/{inv1_id}").json()
    assert inv1_json["invoice_number"] == "SYN/202425/0001"
    assert inv1_json["taxable_value"] == 98800.0
    assert inv1_json["total_amount"] == 116584.0
    assert inv1_json["critical_error_count"] == 0

    # 3. Upload a broken synthetic PDF with planted error -> ensure approval is BLOCKED until fixed
    # Find an invoice with incorrect_gstin_checksum from ground truth
    import json
    gt = json.loads((ROOT / "sample_data" / "ground_truth.json").read_text(encoding="utf-8"))
    err_rec = next(r for r in gt if r["planted_error"] == "incorrect_gstin_checksum" and r["file_format"] == "pdf")
    err_client = db_session.query(Client).filter(Client.gstin == err_rec["buyer_gstin"]).first()
    err_fy = db_session.query(FinancialYear).filter(FinancialYear.label == err_rec["financial_year"]).first()
    err_pdf = SAMPLE_DIR / err_rec["filename"]
    with err_pdf.open("rb") as f:
        up_err = client.post(
            "/api/invoices/upload",
            data={"client_id": str(err_client.id), "financial_year_id": str(err_fy.id)},
            files=[("files", (err_pdf.name, f, "application/pdf"))],
        )
    assert up_err.status_code == 201
    err_inv_id = up_err.json()["results"][0]["invoice_id"]
    err_inv_data = client.get(f"/api/invoices/{err_inv_id}").json()
    assert err_inv_data["status"] == "Needs Review"
    assert err_inv_data["critical_error_count"] >= 1

    # Approval MUST fail while critical error exists
    blocked_approve = client.post(f"/api/review/{err_inv_id}/approve")
    assert blocked_approve.status_code == 400

    # Staff edits GSTIN to valid checksummed GSTIN via Review workflow
    valid_sup_gstin = make_valid_gstin(
        err_rec["supplier_gstin"][:2],
        err_rec["supplier_gstin"][2:12],
        err_rec["supplier_gstin"][12],
    )
    save_resp = client.post(
        f"/review/{err_inv_id}/save",
        data={
            "supplier_name": err_rec["supplier_name"],
            "supplier_gstin": valid_sup_gstin,
            "supplier_state": err_rec["supplier_state"],
            "buyer_name": err_rec["buyer_name"],
            "buyer_gstin": err_rec["buyer_gstin"],
            "invoice_number": err_rec["invoice_number"],
            "invoice_date": err_rec["invoice_date"],
            "place_of_supply": err_rec["place_of_supply"],
            "taxable_value": str(err_rec["taxable_value"]),
            "cgst_amount": str(err_rec["cgst_amount"]),
            "sgst_amount": str(err_rec["sgst_amount"]),
            "igst_amount": str(err_rec["igst_amount"]),
            "cess_amount": "0",
            "discount_amount": "0",
            "round_off": "0",
            "total_amount": str(err_rec["total_amount"]),
            "declared_gst_rate": str(err_rec["declared_gst_rate"]),
            "review_comments": "Fixed GSTIN checksum digit",
        },
        follow_redirects=False,
    )
    assert save_resp.status_code == 303

    # Verify field edit recorded in AuditLog
    edit_logs = (
        db_session.query(AuditLog)
        .filter(AuditLog.entity_id == str(err_inv_id), AuditLog.field_name == "supplier_gstin")
        .all()
    )
    assert len(edit_logs) == 1
    assert edit_logs[0].new_value == valid_sup_gstin

    # Approve both clean invoice and fixed invoice
    assert client.post(f"/api/review/{inv1_id}/approve").status_code == 200
    assert client.post(f"/api/review/{err_inv_id}/approve").status_code == 200

    # 4. CSV Export (approved only)
    csv_resp = client.get(f"/exports/csv?client_id={mh.id}&fy_id={fy.id}")
    assert csv_resp.status_code == 200
    assert "SYN/202425/0001" in csv_resp.text
    assert "Approved" in csv_resp.text

    # 5. Tally XML Export & XSD/Balance validation
    xml_resp = client.post(
        f"/exports/tally-xml?client_id={mh.id}&fy_id={fy.id}",
        data={
            "purchase_ledger": "Purchase @ GST",
            "cgst_ledger": "Input CGST",
            "sgst_ledger": "Input SGST",
            "igst_ledger": "Input IGST",
            "cess_ledger": "Input Cess",
            "roundoff_ledger": "Round Off",
        },
    )
    assert xml_resp.status_code == 200
    is_valid, msg = validate_tally_xml(xml_resp.content)
    assert is_valid, msg
    doc_xml = etree.fromstring(xml_resp.content)
    assert len(doc_xml.xpath("//VOUCHER")) >= 1

    # 6. Monthly Purchase Register calculation verification
    reg_csv = client.get(f"/register/download.csv?client_id={mh.id}&fy_id={fy.id}")
    assert reg_csv.status_code == 200
    assert "98800.0" in reg_csv.text


def test_image_ocr_upload(client, db_session):
    ocr_ok, _ = get_tesseract_status()
    if not ocr_ok:
        return

    _login(client, "admin", "Admin@1234")
    tn = db_session.query(Client).filter(Client.state_code == "33").first()
    fy = db_session.query(FinancialYear).filter(FinancialYear.label == "2024-25").first()

    img_path = SAMPLE_DIR / "SYN_004_2024-25_33.jpg"
    with img_path.open("rb") as f:
        resp = client.post(
            "/api/invoices/upload",
            data={"client_id": str(tn.id), "financial_year_id": str(fy.id)},
            files=[("files", (img_path.name, f, "image/jpeg"))],
        )
    assert resp.status_code == 201
    res = resp.json()["results"][0]
    assert res["extraction_method"] == "ocr"
    inv = client.get(f"/api/invoices/{res['invoice_id']}").json()
    assert inv["invoice_number"] == "SYN/202425/0004"


def test_watched_folder_deduplication(db_session):
    settings = get_settings()
    watched = Path(settings.WATCHED_FOLDER_PATH)
    watched.mkdir(parents=True, exist_ok=True)
    sample = SAMPLE_DIR / "SYN_001_2024-25_27.pdf"
    target = watched / "watch_test.pdf"
    target.write_bytes(sample.read_bytes())

    mh = db_session.query(Client).filter(Client.state_code == "27").first()
    r1 = scan_watched_folder_once(db_session, client_id=mh.id)
    assert r1["processed"] == 1

    # Drop exact same bytes again -> must skip duplicate
    target2 = watched / "watch_test_dup.pdf"
    target2.write_bytes(sample.read_bytes())
    r2 = scan_watched_folder_once(db_session, client_id=mh.id)
    assert r2["processed"] == 0
    assert r2["skipped"] == 1
