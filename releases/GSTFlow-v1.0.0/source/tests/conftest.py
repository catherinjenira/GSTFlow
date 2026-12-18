"""Pytest fixtures providing isolated temporary SQLite database and FastAPI TestClient."""

import os
from pathlib import Path
import sys
import tempfile

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Configure isolated test environment BEFORE importing app modules
_TEST_TMP = Path(tempfile.mkdtemp(prefix="gstflow_test_"))
os.environ["DATABASE_URL"] = f"sqlite:///{(_TEST_TMP / 'test.db').as_posix()}"
os.environ["UPLOAD_DIR"] = str(_TEST_TMP / "uploads")
os.environ["GENERATED_DIR"] = str(_TEST_TMP / "generated")
os.environ["WATCHED_FOLDER_PATH"] = str(_TEST_TMP / "watched")
os.environ["WATCHED_FOLDER_ENABLED"] = "false"

from app.config import get_settings
get_settings.cache_clear()

from app.database import Base, SessionLocal, engine
from app.main import app
from app.services.seed_service import init_database_and_seed


@pytest.fixture(autouse=True)
def reset_db():
    """Rebuild clean database and seed data for each test."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        init_database_and_seed(db)
    finally:
        db.close()
    yield


@pytest.fixture
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
