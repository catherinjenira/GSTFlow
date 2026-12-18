"""Client and Financial Year management service."""

from sqlalchemy.orm import Session

from app.models.client import Client, FinancialYear
from app.models.user import User, UserClientAccess
from app.services.auth_service import get_accessible_client_ids
from app.services.gst_constants import GST_STATE_CODES


def list_accessible_clients(db: Session, user: User, include_inactive: bool = False) -> list[Client]:
    """Return clients visible to the given user."""
    query = db.query(Client)
    if not include_inactive:
        query = query.filter(Client.is_active.is_(True))
    allowed_ids = get_accessible_client_ids(db, user)
    if allowed_ids is not None:
        if not allowed_ids:
            return []
        query = query.filter(Client.id.in_(allowed_ids))
    return query.order_by(Client.name.asc()).all()


def list_financial_years(db: Session) -> list[FinancialYear]:
    """Return all financial years ordered newest first."""
    return db.query(FinancialYear).order_by(FinancialYear.start_date.desc()).all()


def get_default_financial_year(db: Session) -> FinancialYear | None:
    """Return default financial year or latest active one."""
    fy = db.query(FinancialYear).filter(FinancialYear.is_default.is_(True)).first()
    if fy:
        return fy
    return db.query(FinancialYear).order_by(FinancialYear.start_date.desc()).first()


def create_client(
    db: Session,
    *,
    name: str,
    gstin: str,
    address: str | None = None,
    email: str | None = None,
    phone: str | None = None,
    tally_ledger_name: str | None = None,
    creator: User | None = None,
) -> Client:
    """Create a client deriving PAN and state from its GSTIN."""
    clean_gstin = gstin.strip().upper()
    state_code = clean_gstin[:2]
    state_name = GST_STATE_CODES.get(state_code, "Unknown State")
    pan = clean_gstin[2:12] if len(clean_gstin) >= 12 else None

    client = Client(
        name=name.strip(),
        gstin=clean_gstin,
        pan=pan,
        state_code=state_code,
        state_name=state_name,
        address=address.strip() if address else None,
        email=email.strip() if email else None,
        phone=phone.strip() if phone else None,
        tally_ledger_name=(tally_ledger_name or name).strip(),
    )
    db.add(client)
    db.flush()

    if creator and creator.role != "admin":
        db.add(UserClientAccess(user_id=creator.id, client_id=client.id, access_level="editor"))

    db.commit()
    db.refresh(client)
    return client
