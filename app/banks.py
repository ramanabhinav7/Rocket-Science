"""Which bank's ATM is the customer standing at? Read from the OCR text of the screen, with no model call.

Sahayak speaks for the bank it sees on the ATM screen. When the screen names no bank it stays with the demo bank.
"""

import re

DEFAULT = "Navodaya Bank"

# Display name, and a pattern tried on the upper-cased screen text. OCR often drops the spaces between words.
_BANKS = [
    (DEFAULT, r"NAV[A-Z0]{2,4}YA(\s*BANK)?(\s*ATM)?"),  # also a misread such as NAVOOAYA
    ("SBI", r"STATE\s*BANK\s*OF\s*INDIA|O?SBI"),  # the round logo often reads as a leading O
    ("HDFC Bank", r"HDFC(\s*BANK)?"),
    ("ICICI Bank", r"ICICI(\s*BANK)?"),
    ("Axis Bank", r"AXIS\s*BANK"),
    ("Punjab National Bank", r"PUNJAB\s*NATIONAL(\s*BANK)?|PNB"),
    ("Bank of Baroda", r"BANK\s*OF\s*BARODA"),
    ("Canara Bank", r"CANARA(\s*BANK)?"),
    ("Union Bank of India", r"UNION\s*BANK"),
    ("Kotak Mahindra Bank", r"KOTAK(\s*MAHINDRA)?(\s*BANK)?"),
    ("IndusInd Bank", r"INDUSIND(\s*BANK)?"),
    ("IDBI Bank", r"IDBI(\s*BANK)?"),
    ("IDFC FIRST Bank", r"IDFC(\s*FIRST)?(\s*BANK)?"),
    ("Central Bank of India", r"CENTRAL\s*BANK"),
    ("Indian Overseas Bank", r"INDIAN\s*OVERSEAS(\s*BANK)?"),
    ("Indian Bank", r"INDIAN\s*BANK"),
    ("Bank of Maharashtra", r"BANK\s*OF\s*MAHARASHTRA"),
    ("Bank of India", r"BANK\s*OF\s*INDIA"),
    ("UCO Bank", r"UCO\s*BANK"),
    ("Yes Bank", r"YES\s*BANK"),
    ("Federal Bank", r"FEDERAL\s*BANK"),
    ("Bandhan Bank", r"BANDHAN(\s*BANK)?"),
]
# Whole words only: no letter may touch either end of a match.
_PATTERNS = [(name, re.compile(rf"(?<![A-Z])(?:{pattern})(?![A-Z])")) for name, pattern in _BANKS]


# "... of India" names break over two lines on some screens; without this the tail would read as Bank of India.
_RESERVE = re.compile(r"RESERVE[\s|]*BANK[\s|]*OF[\s|]*INDIA")
_WRAPPED = re.compile(r"(STATE|UNION|CENTRAL)[\s|]+BANK[\s|]+OF[\s|]+INDIA")


def detect(lines: list[str]) -> str | None:
    """The bank named first on the screen (top to bottom), or None when no known bank is named."""
    text = " | ".join(lines).upper()
    text = _RESERVE.sub(" ", text)  # the Reserve Bank has no ATMs
    text = _WRAPPED.sub(lambda m: f"{m.group(1)} BANK OF INDIA", text)
    found = [(m.start(), name) for name, pattern in _PATTERNS if (m := pattern.search(text))]
    return min(found)[1] if found else None


def of(doc: dict | None) -> str:
    """The bank a session or ticket belongs to."""
    return (doc or {}).get("bank_name") or DEFAULT
