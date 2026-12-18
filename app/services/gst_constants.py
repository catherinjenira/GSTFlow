"""Indian GST state codes, GSTIN checksum math, and tax constants."""

import re

GSTIN_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

GST_STATE_CODES: dict[str, str] = {
    "01": "Jammu and Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "25": "Daman and Diu",
    "26": "Dadra and Nagar Haveli and Daman and Diu",
    "27": "Maharashtra",
    "28": "Andhra Pradesh (Old)",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman and Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
    "97": "Other Territory",
}

STATE_NAME_TO_CODE: dict[str, str] = {
    name.lower(): code for code, name in GST_STATE_CODES.items()
}
STATE_NAME_TO_CODE.update({
    "delhi ncr": "07",
    "nct of delhi": "07",
    "new delhi": "07",
    "tamilnadu": "33",
    "orissa": "21",
    "pondicherry": "34",
    "uttaranchal": "05",
    "jammu & kashmir": "01",
    "andaman & nicobar": "35",
})

STANDARD_GST_RATES = {0.0, 0.25, 3.0, 5.0, 12.0, 18.0, 28.0}

GSTIN_FORMAT_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$")
PAN_FORMAT_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]{1}$")


def compute_gstin_checksum(first_14: str) -> str:
    """Compute the 15th checksum character for a 14-character GSTIN prefix."""
    prefix = first_14.strip().upper()
    if len(prefix) != 14:
        raise ValueError("GSTIN prefix must be exactly 14 characters")
    total = 0
    for idx, ch in enumerate(prefix):
        if ch not in GSTIN_CHARSET:
            raise ValueError(f"Invalid GSTIN character '{ch}' at position {idx + 1}")
        factor = 1 if idx % 2 == 0 else 2
        val = GSTIN_CHARSET.index(ch)
        product = val * factor
        total += (product // 36) + (product % 36)
    remainder = total % 36
    checksum_idx = (36 - remainder) % 36
    return GSTIN_CHARSET[checksum_idx]


def make_valid_gstin(state_code: str, pan: str, entity_code: str = "1") -> str:
    """Construct a valid 15-char GSTIN with exact Mod-36 checksum."""
    prefix = f"{state_code.zfill(2)}{pan.upper()}{entity_code.upper()}Z"
    return prefix + compute_gstin_checksum(prefix)


def resolve_state_code(state_str: str | None) -> str | None:
    """Resolve a state name or 2-digit code into a canonical 2-digit GST state code."""
    if not state_str:
        return None
    cleaned = state_str.strip()
    m = re.search(r"\b(\d{2})\b", cleaned)
    if m and m.group(1) in GST_STATE_CODES:
        return m.group(1)
    # Remove trailing code/parens like "Maharashtra (27)"
    name_only = re.sub(r"\([^)]*\)", "", cleaned).strip().lower()
    name_only = re.sub(r"^\d{2}\s*[-:]\s*", "", name_only).strip()
    if name_only in STATE_NAME_TO_CODE:
        return STATE_NAME_TO_CODE[name_only]
    for known_name, code in STATE_NAME_TO_CODE.items():
        if known_name in name_only or name_only in known_name:
            if len(name_only) >= 4:
                return code
    return None
