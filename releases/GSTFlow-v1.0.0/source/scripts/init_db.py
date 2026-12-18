"""Initialize GSTFlow SQLite database and seed default demo users, clients, and financial years."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.database import SessionLocal
from app.services.seed_service import init_database_and_seed


def main() -> None:
    db = SessionLocal()
    try:
        summary = init_database_and_seed(db)
        print(f"Database initialized successfully: {summary}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
