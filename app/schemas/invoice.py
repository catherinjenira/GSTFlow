"""Strict Pydantic schemas for invoice extraction and editing."""

from typing import Any, Optional
from pydantic import BaseModel, Field


class ExtractedField(BaseModel):
    """Per-field extraction metadata with confidence and provenance."""
    value: Any = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    source: str = Field(default="missing")  # pdf_text, ocr, llm, manual, missing
    editable: bool = True


class ExtractedLineItem(BaseModel):
    line_number: int = 1
    description: Optional[str] = None
    hsn_sac: Optional[str] = None
    quantity: float = 1.0
    unit_price: float = 0.0
    taxable_amount: float = 0.0
    gst_rate: float = 0.0
    tax_amount: float = 0.0
    cgst_amount: float = 0.0
    sgst_amount: float = 0.0
    igst_amount: float = 0.0


class ExtractedInvoiceData(BaseModel):
    """Strict structured output from the extraction pipeline."""
    supplier_name: Optional[str] = None
    supplier_gstin: Optional[str] = None
    supplier_state: Optional[str] = None
    supplier_state_code: Optional[str] = None

    buyer_name: Optional[str] = None
    buyer_gstin: Optional[str] = None

    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None  # ISO YYYY-MM-DD when parseable
    invoice_date_raw: Optional[str] = None
    financial_year: Optional[str] = None
    place_of_supply: Optional[str] = None
    place_of_supply_code: Optional[str] = None

    taxable_value: Optional[float] = None
    cgst_amount: Optional[float] = 0.0
    sgst_amount: Optional[float] = 0.0
    igst_amount: Optional[float] = 0.0
    cess_amount: Optional[float] = 0.0
    discount_amount: Optional[float] = 0.0
    round_off: Optional[float] = 0.0
    total_amount: Optional[float] = None
    declared_gst_rate: Optional[float] = None

    line_items: list[ExtractedLineItem] = Field(default_factory=list)
    fields_meta: dict[str, ExtractedField] = Field(default_factory=dict)
    extraction_method: str = "pdf_text"
    overall_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    needs_manual_review_reason: Optional[str] = None


class InvoiceLineItemUpdate(BaseModel):
    line_number: int = 1
    description: Optional[str] = None
    hsn_sac: Optional[str] = None
    quantity: float = 1.0
    unit_price: float = 0.0
    taxable_amount: float = 0.0
    gst_rate: float = 0.0
    tax_amount: float = 0.0


class InvoiceUpdateRequest(BaseModel):
    supplier_name: Optional[str] = None
    supplier_gstin: Optional[str] = None
    supplier_state: Optional[str] = None
    supplier_state_code: Optional[str] = None
    buyer_name: Optional[str] = None
    buyer_gstin: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    place_of_supply: Optional[str] = None
    place_of_supply_code: Optional[str] = None
    taxable_value: Optional[float] = None
    cgst_amount: Optional[float] = 0.0
    sgst_amount: Optional[float] = 0.0
    igst_amount: Optional[float] = 0.0
    cess_amount: Optional[float] = 0.0
    discount_amount: Optional[float] = 0.0
    round_off: Optional[float] = 0.0
    total_amount: Optional[float] = None
    declared_gst_rate: Optional[float] = None
    review_comments: Optional[str] = None
    line_items: Optional[list[InvoiceLineItemUpdate]] = None
