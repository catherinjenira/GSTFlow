"""Export service: CSV Export, Tally-compatible Purchase Voucher XML, and Monthly Purchase Register."""

from collections import defaultdict
from datetime import date
import io
from typing import Optional
from lxml import etree
import pandas as pd
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.models.client import Client, FinancialYear
from app.models.invoice import Invoice
from app.schemas.export import TallyLedgerConfig

# Structural XSD schema for validating generated Tally Purchase XML
TALLY_STRUCTURAL_XSD = """<?xml version="1.0" encoding="UTF-8"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
  <xs:element name="ENVELOPE">
    <xs:complexType>
      <xs:sequence>
        <xs:element name="HEADER">
          <xs:complexType>
            <xs:sequence>
              <xs:element name="TALLYREQUEST" type="xs:string"/>
            </xs:sequence>
          </xs:complexType>
        </xs:element>
        <xs:element name="BODY">
          <xs:complexType>
            <xs:sequence>
              <xs:element name="IMPORTDATA">
                <xs:complexType>
                  <xs:sequence>
                    <xs:element name="REQUESTDESC">
                      <xs:complexType>
                        <xs:sequence>
                          <xs:element name="REPORTNAME" type="xs:string"/>
                          <xs:element name="STATICVARIABLES" minOccurs="0">
                            <xs:complexType>
                              <xs:sequence>
                                <xs:element name="SVCURRENTCOMPANY" type="xs:string" minOccurs="0"/>
                              </xs:sequence>
                            </xs:complexType>
                          </xs:element>
                        </xs:sequence>
                      </xs:complexType>
                    </xs:element>
                    <xs:element name="REQUESTDATA">
                      <xs:complexType>
                        <xs:sequence>
                          <xs:element name="TALLYMESSAGE" maxOccurs="unbounded" minOccurs="0">
                            <xs:complexType>
                              <xs:sequence>
                                <xs:element name="VOUCHER">
                                  <xs:complexType>
                                    <xs:sequence>
                                      <xs:element name="DATE" type="xs:string"/>
                                      <xs:element name="VOUCHERTYPENAME" type="xs:string"/>
                                      <xs:element name="VOUCHERNUMBER" type="xs:string"/>
                                      <xs:element name="REFERENCE" type="xs:string" minOccurs="0"/>
                                      <xs:element name="PARTYLEDGERNAME" type="xs:string"/>
                                      <xs:element name="PERSISTEDVIEW" type="xs:string" minOccurs="0"/>
                                      <xs:element name="NARRATION" type="xs:string" minOccurs="0"/>
                                      <xs:element name="ALLLEDGERENTRIES.LIST" maxOccurs="unbounded" minOccurs="2">
                                        <xs:complexType>
                                          <xs:sequence>
                                            <xs:element name="LEDGERNAME" type="xs:string"/>
                                            <xs:element name="ISDEEMEDPOSITIVE" type="xs:string"/>
                                            <xs:element name="AMOUNT" type="xs:decimal"/>
                                          </xs:sequence>
                                        </xs:complexType>
                                      </xs:element>
                                    </xs:sequence>
                                    <xs:attribute name="VCHTYPE" type="xs:string" use="required"/>
                                    <xs:attribute name="ACTION" type="xs:string" use="required"/>
                                  </xs:complexType>
                                </xs:element>
                              </xs:sequence>
                              <xs:anyAttribute processContents="lax"/>
                            </xs:complexType>
                          </xs:element>
                        </xs:sequence>
                      </xs:complexType>
                    </xs:element>
                  </xs:sequence>
                </xs:complexType>
              </xs:element>
            </xs:sequence>
          </xs:complexType>
        </xs:element>
      </xs:sequence>
    </xs:complexType>
  </xs:element>
</xs:schema>
"""


def _query_export_invoices(
    db: Session,
    *,
    client_id: Optional[int] = None,
    financial_year_id: Optional[int] = None,
    accessible_client_ids: Optional[list[int]] = None,
    approved_only: bool = True,
) -> list[Invoice]:
    q = db.query(Invoice).options(joinedload(Invoice.client), joinedload(Invoice.financial_year))
    if accessible_client_ids is not None:
        if not accessible_client_ids:
            return []
        q = q.filter(Invoice.client_id.in_(accessible_client_ids))
    if client_id:
        q = q.filter(Invoice.client_id == client_id)
    if financial_year_id:
        q = q.filter(Invoice.financial_year_id == financial_year_id)
    if approved_only:
        q = q.filter(Invoice.status == "Approved")
    return q.order_by(Invoice.invoice_date.asc(), Invoice.id.asc()).all()


def generate_invoices_csv(
    db: Session,
    *,
    client_id: Optional[int] = None,
    financial_year_id: Optional[int] = None,
    accessible_client_ids: Optional[list[int]] = None,
    approved_only: bool = True,
) -> tuple[str, int]:
    """Generate accounting CSV of invoices using Pandas. Returns (csv_text, row_count)."""
    invoices = _query_export_invoices(
        db,
        client_id=client_id,
        financial_year_id=financial_year_id,
        accessible_client_ids=accessible_client_ids,
        approved_only=approved_only,
    )
    columns = [
        "Client Name",
        "Supplier Name",
        "Supplier GSTIN",
        "Invoice Number",
        "Invoice Date",
        "Place of Supply",
        "Taxable Value",
        "CGST",
        "SGST",
        "IGST",
        "Cess",
        "Total Amount",
        "Approval Status",
    ]
    rows = [
        {
            "Client Name": inv.client.name if inv.client else "",
            "Supplier Name": inv.supplier_name or "",
            "Supplier GSTIN": inv.supplier_gstin or "",
            "Invoice Number": inv.invoice_number or "",
            "Invoice Date": inv.invoice_date.isoformat() if inv.invoice_date else "",
            "Place of Supply": inv.place_of_supply or "",
            "Taxable Value": round(float(inv.taxable_value or 0.0), 2),
            "CGST": round(float(inv.cgst_amount or 0.0), 2),
            "SGST": round(float(inv.sgst_amount or 0.0), 2),
            "IGST": round(float(inv.igst_amount or 0.0), 2),
            "Cess": round(float(inv.cess_amount or 0.0), 2),
            "Total Amount": round(float(inv.total_amount or 0.0), 2),
            "Approval Status": inv.status,
        }
        for inv in invoices
    ]
    df = pd.DataFrame(rows, columns=columns)
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    return buf.getvalue(), len(rows)


def _add_ledger_entry(voucher_el: etree._Element, ledger_name: str, is_deemed_positive: str, amount: float) -> None:
    entry = etree.SubElement(voucher_el, "ALLLEDGERENTRIES.LIST")
    etree.SubElement(entry, "LEDGERNAME").text = ledger_name
    etree.SubElement(entry, "ISDEEMEDPOSITIVE").text = is_deemed_positive
    etree.SubElement(entry, "AMOUNT").text = f"{amount:.2f}"


def validate_tally_xml(xml_bytes: bytes) -> tuple[bool, str]:
    """Validate XML well-formedness, XSD structural rules, and debit/credit balance per voucher."""
    try:
        doc = etree.fromstring(xml_bytes)
        schema_doc = etree.fromstring(TALLY_STRUCTURAL_XSD.encode("utf-8"))
        schema = etree.XMLSchema(schema_doc)
        schema.assertValid(doc)

        for voucher in doc.xpath("//VOUCHER"):
            amounts = [float(el.text or 0.0) for el in voucher.xpath("./ALLLEDGERENTRIES.LIST/AMOUNT")]
            balance = round(sum(amounts), 2)
            if abs(balance) > 0.01:
                vch_no = voucher.findtext("VOUCHERNUMBER") or "unknown"
                return False, f"Voucher '{vch_no}' debit/credit entries do not balance to 0 (net={balance:.2f})."
        return True, "Valid Tally XML (well-formed, XSD-compliant, balanced ledger entries)."
    except Exception as exc:
        return False, f"XML validation error: {exc}"


def generate_tally_xml(
    db: Session,
    *,
    client_id: Optional[int] = None,
    financial_year_id: Optional[int] = None,
    accessible_client_ids: Optional[list[int]] = None,
    ledger_config: Optional[TallyLedgerConfig] = None,
) -> tuple[str, int, bool, str]:
    """
    Generate Tally-compatible Purchase Voucher XML for approved invoices.
    Returns (xml_string, voucher_count, is_valid, validation_message).
    """
    settings = get_settings()
    cfg = ledger_config or TallyLedgerConfig(
        purchase_ledger=settings.TALLY_PURCHASE_LEDGER,
        cgst_ledger=settings.TALLY_CGST_LEDGER,
        sgst_ledger=settings.TALLY_SGST_LEDGER,
        igst_ledger=settings.TALLY_IGST_LEDGER,
        cess_ledger=settings.TALLY_CESS_LEDGER,
        roundoff_ledger=settings.TALLY_ROUNDOFF_LEDGER,
    )

    invoices = _query_export_invoices(
        db,
        client_id=client_id,
        financial_year_id=financial_year_id,
        accessible_client_ids=accessible_client_ids,
        approved_only=True,
    )

    envelope = etree.Element("ENVELOPE")
    header = etree.SubElement(envelope, "HEADER")
    etree.SubElement(header, "TALLYREQUEST").text = "Import Data"

    body = etree.SubElement(envelope, "BODY")
    import_data = etree.SubElement(body, "IMPORTDATA")
    req_desc = etree.SubElement(import_data, "REQUESTDESC")
    etree.SubElement(req_desc, "REPORTNAME").text = "Vouchers"
    if cfg.company_name:
        static_vars = etree.SubElement(req_desc, "STATICVARIABLES")
        etree.SubElement(static_vars, "SVCURRENTCOMPANY").text = cfg.company_name

    req_data = etree.SubElement(import_data, "REQUESTDATA")

    for inv in invoices:
        tally_msg = etree.SubElement(req_data, "TALLYMESSAGE", nsmap={"UDF": "TallyUDF"})
        voucher = etree.SubElement(
            tally_msg,
            "VOUCHER",
            {"VCHTYPE": cfg.voucher_type, "ACTION": "Create"},
        )

        vch_date = inv.invoice_date.strftime("%Y%m%d") if inv.invoice_date else date.today().strftime("%Y%m%d")
        supplier_ledger = inv.supplier_name or inv.supplier_gstin or "Sundry Creditor"
        inv_no = inv.invoice_number or f"INV-{inv.id}"

        etree.SubElement(voucher, "DATE").text = vch_date
        etree.SubElement(voucher, "VOUCHERTYPENAME").text = cfg.voucher_type
        etree.SubElement(voucher, "VOUCHERNUMBER").text = inv_no
        etree.SubElement(voucher, "REFERENCE").text = inv_no
        etree.SubElement(voucher, "PARTYLEDGERNAME").text = supplier_ledger
        etree.SubElement(voucher, "PERSISTEDVIEW").text = "Accounting Voucher View"
        etree.SubElement(voucher, "NARRATION").text = (
            f"Purchase Invoice {inv_no} | Supplier GSTIN: {inv.supplier_gstin or 'N/A'} | "
            f"POS: {inv.place_of_supply or 'N/A'}"
        )

        taxable = round(float(inv.taxable_value or 0.0), 2)
        cgst = round(float(inv.cgst_amount or 0.0), 2)
        sgst = round(float(inv.sgst_amount or 0.0), 2)
        igst = round(float(inv.igst_amount or 0.0), 2)
        cess = round(float(inv.cess_amount or 0.0), 2)
        total = round(float(inv.total_amount or (taxable + cgst + sgst + igst + cess)), 2)

        # Compute exact balancing round-off so debit == credit even if round_off had minor delta
        debit_sum = round(taxable + cgst + sgst + igst + cess, 2)
        round_adj = round(total - debit_sum, 2)

        # Party Ledger (Credit = positive in Tally XML, ISDEEMEDPOSITIVE = No)
        _add_ledger_entry(voucher, supplier_ledger, "No", total)

        # Purchase Ledger (Debit = negative in Tally XML, ISDEEMEDPOSITIVE = Yes)
        _add_ledger_entry(voucher, cfg.purchase_ledger, "Yes", -taxable)

        if cgst > 0:
            _add_ledger_entry(voucher, cfg.cgst_ledger, "Yes", -cgst)
        if sgst > 0:
            _add_ledger_entry(voucher, cfg.sgst_ledger, "Yes", -sgst)
        if igst > 0:
            _add_ledger_entry(voucher, cfg.igst_ledger, "Yes", -igst)
        if cess > 0:
            _add_ledger_entry(voucher, cfg.cess_ledger, "Yes", -cess)
        if abs(round_adj) >= 0.01:
            if round_adj > 0:
                _add_ledger_entry(voucher, cfg.roundoff_ledger, "Yes", -round_adj)
            else:
                _add_ledger_entry(voucher, cfg.roundoff_ledger, "No", abs(round_adj))

    xml_bytes = etree.tostring(envelope, pretty_print=True, xml_declaration=True, encoding="UTF-8")
    is_valid, msg = validate_tally_xml(xml_bytes)
    return xml_bytes.decode("utf-8"), len(invoices), is_valid, msg


def build_monthly_purchase_register(
    db: Session,
    *,
    client_id: Optional[int] = None,
    financial_year_id: Optional[int] = None,
    month: Optional[int] = None,  # 1..12 or None for all months in FY
    accessible_client_ids: Optional[list[int]] = None,
) -> dict:
    """Compute Monthly Purchase Register strictly from Approved invoices."""
    invoices = _query_export_invoices(
        db,
        client_id=client_id,
        financial_year_id=financial_year_id,
        accessible_client_ids=accessible_client_ids,
        approved_only=True,
    )
    if month:
        invoices = [inv for inv in invoices if inv.invoice_date and inv.invoice_date.month == month]

    supplier_map: dict[tuple[str, str], dict] = {}
    totals = {
        "invoice_count": 0,
        "taxable_value": 0.0,
        "cgst_amount": 0.0,
        "sgst_amount": 0.0,
        "igst_amount": 0.0,
        "cess_amount": 0.0,
        "total_amount": 0.0,
    }

    for inv in invoices:
        taxable = round(float(inv.taxable_value or 0.0), 2)
        cgst = round(float(inv.cgst_amount or 0.0), 2)
        sgst = round(float(inv.sgst_amount or 0.0), 2)
        igst = round(float(inv.igst_amount or 0.0), 2)
        cess = round(float(inv.cess_amount or 0.0), 2)
        total = round(float(inv.total_amount or 0.0), 2)

        totals["invoice_count"] += 1
        totals["taxable_value"] = round(totals["taxable_value"] + taxable, 2)
        totals["cgst_amount"] = round(totals["cgst_amount"] + cgst, 2)
        totals["sgst_amount"] = round(totals["sgst_amount"] + sgst, 2)
        totals["igst_amount"] = round(totals["igst_amount"] + igst, 2)
        totals["cess_amount"] = round(totals["cess_amount"] + cess, 2)
        totals["total_amount"] = round(totals["total_amount"] + total, 2)

        key = (inv.supplier_gstin or "UNREGISTERED", inv.supplier_name or "Unknown Supplier")
        if key not in supplier_map:
            supplier_map[key] = {
                "supplier_gstin": key[0],
                "supplier_name": key[1],
                "invoice_count": 0,
                "taxable_value": 0.0,
                "cgst_amount": 0.0,
                "sgst_amount": 0.0,
                "igst_amount": 0.0,
                "cess_amount": 0.0,
                "total_amount": 0.0,
            }
        s = supplier_map[key]
        s["invoice_count"] += 1
        s["taxable_value"] = round(s["taxable_value"] + taxable, 2)
        s["cgst_amount"] = round(s["cgst_amount"] + cgst, 2)
        s["sgst_amount"] = round(s["sgst_amount"] + sgst, 2)
        s["igst_amount"] = round(s["igst_amount"] + igst, 2)
        s["cess_amount"] = round(s["cess_amount"] + cess, 2)
        s["total_amount"] = round(s["total_amount"] + total, 2)

    supplier_rows = sorted(supplier_map.values(), key=lambda x: x["supplier_name"])
    return {
        "invoices": invoices,
        "supplier_summary": supplier_rows,
        "totals": totals,
    }


def generate_purchase_register_csv(register_data: dict) -> str:
    """Export Monthly Purchase Register (supplier summary + invoice rows) to CSV."""
    rows = [
        {
            "Client Name": inv.client.name if inv.client else "",
            "Invoice Date": inv.invoice_date.isoformat() if inv.invoice_date else "",
            "Invoice Number": inv.invoice_number or "",
            "Supplier Name": inv.supplier_name or "",
            "Supplier GSTIN": inv.supplier_gstin or "",
            "Place of Supply": inv.place_of_supply or "",
            "Taxable Value": round(float(inv.taxable_value or 0.0), 2),
            "CGST": round(float(inv.cgst_amount or 0.0), 2),
            "SGST": round(float(inv.sgst_amount or 0.0), 2),
            "IGST": round(float(inv.igst_amount or 0.0), 2),
            "Cess": round(float(inv.cess_amount or 0.0), 2),
            "Total Amount": round(float(inv.total_amount or 0.0), 2),
        }
        for inv in register_data["invoices"]
    ]
    columns = [
        "Client Name",
        "Invoice Date",
        "Invoice Number",
        "Supplier Name",
        "Supplier GSTIN",
        "Place of Supply",
        "Taxable Value",
        "CGST",
        "SGST",
        "IGST",
        "Cess",
        "Total Amount",
    ]
    df = pd.DataFrame(rows, columns=columns)
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    return buf.getvalue()
