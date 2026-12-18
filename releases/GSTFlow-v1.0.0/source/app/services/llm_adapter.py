"""Optional LLM structured extraction adapter (disabled by default)."""

import json
import logging
from typing import Any, Optional
import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)


def extract_with_optional_llm(raw_text: str) -> Optional[dict[str, Any]]:
    """
    Query an optional OpenAI-compatible or local Ollama endpoint to supplement
    missing invoice fields. Returns None when disabled or unavailable.
    """
    settings = get_settings()
    if not settings.LLM_ENABLED or settings.LLM_PROVIDER == "none" or not settings.LLM_MODEL:
        return None

    prompt = (
        "Extract Indian GST invoice fields from the text below and return ONLY valid JSON with keys: "
        "supplier_name, supplier_gstin, supplier_state, buyer_name, buyer_gstin, invoice_number, "
        "invoice_date (YYYY-MM-DD), place_of_supply, taxable_value, cgst_amount, sgst_amount, "
        "igst_amount, cess_amount, round_off, total_amount. Use null for missing values.\n\n"
        f"INVOICE TEXT:\n{raw_text[:4500]}"
    )

    headers = {"Content-Type": "application/json"}
    if settings.LLM_API_KEY:
        headers["Authorization"] = f"Bearer {settings.LLM_API_KEY}"

    payload = {
        "model": settings.LLM_MODEL,
        "temperature": 0.0,
        "messages": [
            {"role": "system", "content": "You are a precise GST invoice data extractor returning JSON only."},
            {"role": "user", "content": prompt},
        ],
    }

    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(settings.LLM_API_URL, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"]["content"].strip()
            if content.startswith("```"):
                content = content.strip("`").lstrip("json").strip()
            return json.loads(content)
    except Exception as exc:
        logger.warning("Optional LLM adapter failed (falling back to rule-based extraction): %s", exc)
        return None
