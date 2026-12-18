"""Export configuration and register schemas."""

from typing import Optional
from pydantic import BaseModel


class TallyLedgerConfig(BaseModel):
    purchase_ledger: str = "Purchase Account"
    cgst_ledger: str = "Input CGST"
    sgst_ledger: str = "Input SGST"
    igst_ledger: str = "Input IGST"
    cess_ledger: str = "Input Cess"
    roundoff_ledger: str = "Round Off"
    voucher_type: str = "Purchase"
    company_name: Optional[str] = None
