"""PDF text extraction and page rendering using PyMuPDF (fitz)."""

from pathlib import Path
import pymupdf as fitz
from PIL import Image


def extract_pdf_text(pdf_path: Path) -> tuple[str, int, bool]:
    """
    Extract embedded text from a PDF using PyMuPDF.
    Returns (text, page_count, is_scanned).
    """
    doc = fitz.open(str(pdf_path))
    try:
        page_count = len(doc)
        pages_text: list[str] = []
        for page in doc:
            pages_text.append(page.get_text("text") or "")
        combined = "\n".join(pages_text).strip()
        is_scanned = len(combined) < 40
        return combined, page_count, is_scanned
    finally:
        doc.close()


def render_pdf_pages_to_images(pdf_path: Path, dpi: int = 220) -> list[Image.Image]:
    """Render PDF pages to PIL Images for OCR or preview."""
    images: list[Image.Image] = []
    doc = fitz.open(str(pdf_path))
    try:
        for page in doc:
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            mode = "RGB" if pix.n < 4 else "RGBA"
            img = Image.frombytes(mode, [pix.width, pix.height], pix.samples)
            if img.mode != "RGB":
                img = img.convert("RGB")
            images.append(img)
    finally:
        doc.close()
    return images
