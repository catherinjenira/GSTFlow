"""Client and Financial Year models."""

from sqlalchemy import Boolean, Column, Date, Integer, String, Text, DateTime
from sqlalchemy.orm import relationship

from app.database import Base
from app.models.user import utcnow


class Client(Base):
    __tablename__ = "clients"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(180), nullable=False, index=True)
    gstin = Column(String(15), unique=True, nullable=False, index=True)
    pan = Column(String(10), nullable=True)
    state_code = Column(String(2), nullable=False)
    state_name = Column(String(80), nullable=False)
    address = Column(Text, nullable=True)
    email = Column(String(120), nullable=True)
    phone = Column(String(30), nullable=True)
    tally_ledger_name = Column(String(180), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    user_access = relationship(
        "UserClientAccess",
        back_populates="client",
        cascade="all, delete-orphan",
    )
    documents = relationship("Document", back_populates="client", cascade="all, delete-orphan")
    invoices = relationship("Invoice", back_populates="client", cascade="all, delete-orphan")


class FinancialYear(Base):
    __tablename__ = "financial_years"

    id = Column(Integer, primary_key=True, index=True)
    label = Column(String(16), unique=True, nullable=False, index=True)  # e.g. 2025-26
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    is_default = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    documents = relationship("Document", back_populates="financial_year")
    invoices = relationship("Invoice", back_populates="financial_year")
