"""Document, Invoice, LineItem, ValidationResult, and ReviewAction models."""

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from app.database import Base
from app.models.user import utcnow


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        Index("ix_documents_client_fy_status", "client_id", "financial_year_id", "status"),
    )

    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(Integer, ForeignKey("clients.id", ondelete="CASCADE"), nullable=False, index=True)
    financial_year_id = Column(Integer, ForeignKey("financial_years.id"), nullable=False, index=True)
    uploaded_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    original_filename = Column(String(255), nullable=False)
    stored_filename = Column(String(255), unique=True, nullable=False, index=True)
    file_path = Column(String(512), nullable=False)
    file_extension = Column(String(16), nullable=False)
    mime_type = Column(String(100), nullable=False)
    file_size = Column(Integer, nullable=False)
    file_hash = Column(String(64), nullable=False, index=True)
    page_count = Column(Integer, nullable=False, default=1)

    source = Column(String(32), nullable=False, default="upload")  # upload, watched_folder, sample
    status = Column(String(32), nullable=False, default="Uploaded", index=True)
    error_message = Column(Text, nullable=True)
    raw_text = Column(Text, nullable=True)
    extraction_method = Column(String(32), nullable=True)  # pdf_text, ocr, hybrid, llm
    extraction_confidence = Column(Float, nullable=True)

    created_at = Column(DateTime, nullable=False, default=utcnow, index=True)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    client = relationship("Client", back_populates="documents")
    financial_year = relationship("FinancialYear", back_populates="documents")
    uploader = relationship("User", back_populates="uploaded_documents")
    invoice = relationship("Invoice", back_populates="document", uselist=False, cascade="all, delete-orphan")


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        Index("ix_invoices_dup_lookup", "client_id", "financial_year_id", "supplier_gstin", "invoice_number"),
        Index("ix_invoices_client_fy_status", "client_id", "financial_year_id", "status"),
    )

    id = Column(Integer, primary_key=True, index=True)
    document_id = Column(Integer, ForeignKey("documents.id", ondelete="CASCADE"), unique=True, nullable=False)
    client_id = Column(Integer, ForeignKey("clients.id", ondelete="CASCADE"), nullable=False, index=True)
    financial_year_id = Column(Integer, ForeignKey("financial_years.id"), nullable=False, index=True)

    supplier_name = Column(String(255), nullable=True)
    supplier_gstin = Column(String(20), nullable=True, index=True)
    supplier_state = Column(String(80), nullable=True)
    supplier_state_code = Column(String(4), nullable=True)

    buyer_name = Column(String(255), nullable=True)
    buyer_gstin = Column(String(20), nullable=True)

    invoice_number = Column(String(100), nullable=True, index=True)
    invoice_date = Column(Date, nullable=True, index=True)
    invoice_date_raw = Column(String(40), nullable=True)
    financial_year_label = Column(String(16), nullable=True)

    place_of_supply = Column(String(100), nullable=True)
    place_of_supply_code = Column(String(4), nullable=True)

    taxable_value = Column(Float, nullable=True)
    cgst_amount = Column(Float, nullable=True, default=0.0)
    sgst_amount = Column(Float, nullable=True, default=0.0)
    igst_amount = Column(Float, nullable=True, default=0.0)
    cess_amount = Column(Float, nullable=True, default=0.0)
    discount_amount = Column(Float, nullable=True, default=0.0)
    round_off = Column(Float, nullable=True, default=0.0)
    total_amount = Column(Float, nullable=True)
    declared_gst_rate = Column(Float, nullable=True)

    extraction_metadata_json = Column(Text, nullable=True)

    status = Column(String(32), nullable=False, default="Needs Review", index=True)
    critical_error_count = Column(Integer, nullable=False, default=0)
    warning_count = Column(Integer, nullable=False, default=0)
    validation_summary = Column(Text, nullable=True)

    reviewed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    review_comments = Column(Text, nullable=True)

    created_at = Column(DateTime, nullable=False, default=utcnow, index=True)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    document = relationship("Document", back_populates="invoice")
    client = relationship("Client", back_populates="invoices")
    financial_year = relationship("FinancialYear", back_populates="invoices")
    reviewer = relationship("User", foreign_keys=[reviewed_by])
    line_items = relationship(
        "InvoiceLineItem",
        back_populates="invoice",
        cascade="all, delete-orphan",
        order_by="InvoiceLineItem.line_number",
    )
    validation_results = relationship(
        "ValidationResult",
        back_populates="invoice",
        cascade="all, delete-orphan",
        order_by="ValidationResult.id",
    )
    review_actions = relationship(
        "ReviewAction",
        back_populates="invoice",
        cascade="all, delete-orphan",
        order_by="ReviewAction.created_at.desc()",
    )


class InvoiceLineItem(Base):
    __tablename__ = "invoice_line_items"

    id = Column(Integer, primary_key=True, index=True)
    invoice_id = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    line_number = Column(Integer, nullable=False, default=1)
    description = Column(String(500), nullable=True)
    hsn_sac = Column(String(20), nullable=True)
    quantity = Column(Float, nullable=True, default=1.0)
    unit_price = Column(Float, nullable=True, default=0.0)
    taxable_amount = Column(Float, nullable=True, default=0.0)
    gst_rate = Column(Float, nullable=True, default=0.0)
    tax_amount = Column(Float, nullable=True, default=0.0)
    cgst_amount = Column(Float, nullable=True, default=0.0)
    sgst_amount = Column(Float, nullable=True, default=0.0)
    igst_amount = Column(Float, nullable=True, default=0.0)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    invoice = relationship("Invoice", back_populates="line_items")


class ValidationResult(Base):
    __tablename__ = "validation_results"

    id = Column(Integer, primary_key=True, index=True)
    invoice_id = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    rule_id = Column(String(64), nullable=False, index=True)
    category = Column(String(64), nullable=False)
    field_name = Column(String(64), nullable=False)
    severity = Column(String(24), nullable=False, index=True)  # Critical, Warning, Information, Passed
    passed = Column(Boolean, nullable=False, default=False)
    actual_value = Column(String(255), nullable=True)
    expected_value = Column(String(255), nullable=True)
    message = Column(Text, nullable=False)
    suggested_correction = Column(String(500), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    invoice = relationship("Invoice", back_populates="validation_results")


class ReviewAction(Base):
    __tablename__ = "review_actions"

    id = Column(Integer, primary_key=True, index=True)
    invoice_id = Column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    action = Column(String(32), nullable=False)  # save_edits, revalidate, approve, reject, comment
    previous_status = Column(String(32), nullable=True)
    new_status = Column(String(32), nullable=True)
    comments = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow, index=True)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    invoice = relationship("Invoice", back_populates="review_actions")
    user = relationship("User", back_populates="review_actions")
