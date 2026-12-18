"""Database initialization and demo synthetic seed data."""

from datetime import date
from sqlalchemy.orm import Session

from app.database import Base, engine
from app.models.client import Client, FinancialYear
from app.models.user import User, UserClientAccess
from app.services.auth_service import hash_password
from app.services.gst_constants import make_valid_gstin


SYNTHETIC_CLIENTS = [
    {
        "name": "Meridian Precision Engineering Pvt Ltd (Synthetic)",
        "gstin": make_valid_gstin("27", "AABCM4821K", "1"),
        "pan": "AABCM4821K",
        "state_code": "27",
        "state_name": "Maharashtra",
        "address": "Plot 42, MIDC Bhosari, Pune, Maharashtra 411026",
        "email": "accounts@meridian-synthetic.example",
        "phone": "+91-20-40001100",
        "tally_ledger_name": "Meridian Precision Engineering Pvt Ltd",
    },
    {
        "name": "Kaveri Cloud & Systems LLP (Synthetic)",
        "gstin": make_valid_gstin("29", "AAKFK7392M", "1"),
        "pan": "AAKFK7392M",
        "state_code": "29",
        "state_name": "Karnataka",
        "address": "88 Outer Ring Road, Bellandur, Bengaluru, Karnataka 560103",
        "email": "finance@kaveri-synthetic.example",
        "phone": "+91-80-40002200",
        "tally_ledger_name": "Kaveri Cloud & Systems LLP",
    },
    {
        "name": "Indraprastha Retail Mart Pvt Ltd (Synthetic)",
        "gstin": make_valid_gstin("07", "AADCI9104P", "1"),
        "pan": "AADCI9104P",
        "state_code": "07",
        "state_name": "Delhi",
        "address": "14 Nehru Place Commercial Complex, New Delhi 110019",
        "email": "gst@indraprastha-synthetic.example",
        "phone": "+91-11-40003300",
        "tally_ledger_name": "Indraprastha Retail Mart Pvt Ltd",
    },
    {
        "name": "Coromandel Industrial Traders Pvt Ltd (Synthetic)",
        "gstin": make_valid_gstin("33", "AABCC6518R", "1"),
        "pan": "AABCC6518R",
        "state_code": "33",
        "state_name": "Tamil Nadu",
        "address": "205 Anna Salai, Guindy, Chennai, Tamil Nadu 600032",
        "email": "billing@coromandel-synthetic.example",
        "phone": "+91-44-40004400",
        "tally_ledger_name": "Coromandel Industrial Traders Pvt Ltd",
    },
]

FINANCIAL_YEARS = [
    ("2024-25", date(2024, 4, 1), date(2025, 3, 31), False),
    ("2025-26", date(2025, 4, 1), date(2026, 3, 31), False),
    ("2026-27", date(2026, 4, 1), date(2027, 3, 31), True),
]


def init_database_and_seed(db: Session) -> dict:
    """Create tables if needed and seed financial years, synthetic clients, and demo users."""
    Base.metadata.create_all(bind=engine)

    for label, start_d, end_d, is_def in FINANCIAL_YEARS:
        existing_fy = db.query(FinancialYear).filter(FinancialYear.label == label).first()
        if not existing_fy:
            db.add(
                FinancialYear(
                    label=label,
                    start_date=start_d,
                    end_date=end_d,
                    is_active=True,
                    is_default=is_def,
                )
            )
    db.commit()

    clients: list[Client] = []
    for cdata in SYNTHETIC_CLIENTS:
        client = db.query(Client).filter(Client.gstin == cdata["gstin"]).first()
        if not client:
            client = Client(**cdata)
            db.add(client)
            db.flush()
        clients.append(client)
    db.commit()

    # Demo Users
    demo_users = [
        ("admin", "admin@gstflow.local", "Aarav Mehta (CA Partner)", "Admin@1234", "admin"),
        ("staff_west", "west.staff@gstflow.local", "Priya Deshmukh (Audit Staff)", "Staff@1234", "staff"),
        ("staff_south", "south.staff@gstflow.local", "Karthik Nair (Audit Staff)", "Staff@1234", "staff"),
    ]
    created_users: dict[str, User] = {}
    for uname, email, full_name, pwd, role in demo_users:
        user = db.query(User).filter(User.username == uname).first()
        if not user:
            user = User(
                username=uname,
                email=email,
                full_name=full_name,
                password_hash=hash_password(pwd),
                role=role,
                is_active=True,
            )
            db.add(user)
            db.flush()
        created_users[uname] = user
    db.commit()

    # Assign isolated clients to staff users
    west_user = created_users["staff_west"]
    south_user = created_users["staff_south"]

    # West staff -> Maharashtra (index 0) and Delhi (index 2)
    for idx in (0, 2):
        cid = clients[idx].id
        exists = (
            db.query(UserClientAccess)
            .filter(UserClientAccess.user_id == west_user.id, UserClientAccess.client_id == cid)
            .first()
        )
        if not exists:
            db.add(UserClientAccess(user_id=west_user.id, client_id=cid, access_level="editor"))

    # South staff -> Karnataka (index 1) and Tamil Nadu (index 3)
    for idx in (1, 3):
        cid = clients[idx].id
        exists = (
            db.query(UserClientAccess)
            .filter(UserClientAccess.user_id == south_user.id, UserClientAccess.client_id == cid)
            .first()
        )
        if not exists:
            db.add(UserClientAccess(user_id=south_user.id, client_id=cid, access_level="editor"))

    db.commit()
    return {"clients": len(clients), "users": len(created_users), "financial_years": len(FINANCIAL_YEARS)}
