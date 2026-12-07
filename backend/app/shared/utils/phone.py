"""
Phone numbers for WhatsApp: E.164 ("+905321234567") and a masked form for
screens ("+90532***67").

Turkish numbers are accepted the ways people type them ("0532 123 45 67",
"532 123 45 67", "+90 532 123 45 67", "905321234567", "0090...") and must be
mobile numbers (10 digits starting with 5). A number written with "+" and
another country code is kept if it has 8-15 digits. Digits are taken the same
way as the phone search (every non-digit dropped).
"""
import re

_NON_DIGIT = re.compile(r"\D")


def to_e164(raw: str | None) -> str | None:
    """E.164 with "+", or None when the number cannot be a WhatsApp mobile number."""
    if not raw or not raw.strip():
        return None
    text = raw.strip()
    digits = _NON_DIGIT.sub("", text)
    if text.startswith("+") and not digits.startswith("90"):
        return f"+{digits}" if 8 <= len(digits) <= 15 else None
    if digits.startswith("0090"):
        national = digits[4:]
    elif digits.startswith("90") and len(digits) == 12:
        national = digits[2:]
    elif digits.startswith("0") and len(digits) == 11:
        national = digits[1:]
    elif len(digits) == 10:
        national = digits
    else:
        return None
    if len(national) == 10 and national.startswith("5"):
        return f"+90{national}"
    return None


def mask_phone(e164: str | None) -> str | None:
    """'+905321234567' -> '+90532***67' (country code and operator prefix, last two digits)."""
    if not e164:
        return None
    if len(e164) <= 8:
        return e164[:3] + "***"
    return f"{e164[:6]}***{e164[-2:]}"
