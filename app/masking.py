"""Mask digits that could be a PIN, OTP, CVV or card number (HLD section 8, LLD section 8)."""

import re

# 12-19 digits, spaces or hyphens allowed between them: a card number.
_CARD = re.compile(r"(?<!\d)\d(?:[ -]?\d){11,18}(?!\d)")
# A standalone run of 4-6 digits: masked only when triage says a secret was spoken.
_SHORT = re.compile(r"(?<!\d)\d{4,6}(?!\d)")

MASK = "####"


def mask_transcript(text: str, spoke_secret: bool) -> str:
    text = _CARD.sub(MASK, text)
    if spoke_secret:
        text = _SHORT.sub(MASK, text)
    return text
