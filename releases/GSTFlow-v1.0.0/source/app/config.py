"""Application configuration using Pydantic Settings."""

import os
import shutil
from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


def detect_tesseract_cmd(configured: str = "") -> str | None:
    """Resolve Tesseract binary path from config, PATH, or standard Windows/Linux locations."""
    if configured and Path(configured).exists():
        return configured
    env_cmd = os.environ.get("TESSERACT_CMD", "").strip()
    if env_cmd and Path(env_cmd).exists():
        return env_cmd
    in_path = shutil.which("tesseract")
    if in_path:
        return in_path
    candidates = [
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        "/usr/bin/tesseract",
        "/usr/local/bin/tesseract",
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            return candidate
    return None


class Settings(BaseSettings):
    APP_NAME: str = "GSTFlow"
    APP_VERSION: str = "1.0.0"
    APP_ENV: str = "development"
    SECRET_KEY: str = "gstflow-dev-secret-key-change-in-production-9f8e7d6c"
    DATABASE_URL: str = f"sqlite:///{(BASE_DIR / 'storage' / 'gstflow.db').as_posix()}"

    UPLOAD_DIR: str = str(BASE_DIR / "storage" / "uploads")
    GENERATED_DIR: str = str(BASE_DIR / "storage" / "generated")
    MAX_UPLOAD_SIZE_MB: int = 15

    TESSERACT_CMD: str = ""

    ROUNDING_TOLERANCE: float = 1.00
    TAX_TOLERANCE: float = 0.50

    LLM_ENABLED: bool = False
    LLM_PROVIDER: str = "none"
    LLM_API_URL: str = "http://localhost:11434/v1/chat/completions"
    LLM_API_KEY: str = ""
    LLM_MODEL: str = ""

    WATCHED_FOLDER_ENABLED: bool = False
    WATCHED_FOLDER_PATH: str = str(BASE_DIR / "storage" / "watched")
    WATCHED_POLL_INTERVAL_SECONDS: int = 10

    TALLY_PURCHASE_LEDGER: str = "Purchase Account"
    TALLY_CGST_LEDGER: str = "Input CGST"
    TALLY_SGST_LEDGER: str = "Input SGST"
    TALLY_IGST_LEDGER: str = "Input IGST"
    TALLY_CESS_LEDGER: str = "Input Cess"
    TALLY_ROUNDOFF_LEDGER: str = "Round Off"

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_SIZE_MB * 1024 * 1024

    @property
    def resolved_tesseract_cmd(self) -> str | None:
        return detect_tesseract_cmd(self.TESSERACT_CMD)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    Path(settings.UPLOAD_DIR).mkdir(parents=True, exist_ok=True)
    Path(settings.GENERATED_DIR).mkdir(parents=True, exist_ok=True)
    Path(settings.WATCHED_FOLDER_PATH).mkdir(parents=True, exist_ok=True)
    Path(BASE_DIR / "reports").mkdir(parents=True, exist_ok=True)
    return settings
