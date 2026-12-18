"""Image preprocessing and Tesseract OCR processor."""

import logging
from pathlib import Path
from typing import Optional

import pytesseract
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from app.config import get_settings

logger = logging.getLogger(__name__)


class OCRUnavailableError(RuntimeError):
    """Raised when Tesseract OCR binary is not installed or unreachable."""


def get_tesseract_status() -> tuple[bool, Optional[str]]:
    """Check if Tesseract OCR binary is available on this system."""
    cmd = get_settings().resolved_tesseract_cmd
    if not cmd:
        return False, None
    pytesseract.pytesseract.tesseract_cmd = cmd
    try:
        version = str(pytesseract.get_tesseract_version())
        return True, f"{cmd} (v{version})"
    except Exception:
        return False, cmd


def preprocess_image_for_ocr(image: Image.Image) -> Image.Image:
    """Enhance contrast, upscale low-res scans, and sharpen text for OCR."""
    img = image.convert("L")
    w, h = img.size
    if w < 1400:
        scale = max(1.5, min(2.5, 1600.0 / max(w, 1)))
        img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
    img = ImageOps.autocontrast(img, cutoff=1)
    img = ImageEnhance.Contrast(img).enhance(1.6)
    img = img.filter(ImageFilter.SHARPEN)
    return img


def ocr_pil_image(image: Image.Image) -> tuple[str, float]:
    """Run Tesseract OCR on a PIL Image, returning (text, mean_confidence_0_to_1)."""
    available, cmd_info = get_tesseract_status()
    if not available:
        raise OCRUnavailableError(
            "Tesseract OCR is not installed or configured. Set TESSERACT_CMD in .env or install Tesseract-OCR."
        )

    processed = preprocess_image_for_ocr(image)
    config = "--oem 3 --psm 6"
    text = pytesseract.image_to_string(processed, config=config)

    confidence = 0.80
    try:
        data = pytesseract.image_to_data(processed, config=config, output_type=pytesseract.Output.DICT)
        confs = [
            float(c)
            for c, txt in zip(data.get("conf", []), data.get("text", []))
            if str(txt).strip() and str(c) not in ("-1", "")
        ]
        confs = [c for c in confs if c >= 0]
        if confs:
            confidence = round(max(0.1, min(0.99, (sum(confs) / len(confs)) / 100.0)), 3)
    except Exception as exc:
        logger.debug("Could not compute word-level OCR confidence: %s", exc)

    return text.strip(), confidence


def ocr_image_file(image_path: Path) -> tuple[str, float]:
    """Load an image file from disk and extract text via OCR."""
    with Image.open(image_path) as img:
        return ocr_pil_image(img)
