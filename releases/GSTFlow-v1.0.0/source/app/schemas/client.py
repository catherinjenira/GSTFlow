"""Client and Financial Year schemas."""

from typing import Optional
from pydantic import BaseModel, Field


class ClientCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=180)
    gstin: str = Field(..., min_length=15, max_length=15)
    address: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    tally_ledger_name: Optional[str] = None


class ClientUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=180)
    gstin: Optional[str] = Field(default=None, min_length=15, max_length=15)
    address: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    tally_ledger_name: Optional[str] = None
    is_active: Optional[bool] = None
