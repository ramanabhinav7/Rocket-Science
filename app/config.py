"""Settings from environment variables (LLD section 3)."""

import os


def _get(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


PROJECT = _get("GOOGLE_CLOUD_PROJECT", "sahayankjsm")
LOCATION = _get("GOOGLE_CLOUD_LOCATION", "asia-south1")
TRIAGE_MODEL = _get("TRIAGE_MODEL", "gemini-3.5-flash-lite")
AGENT_MODEL_FULL = _get("AGENT_MODEL_FULL", "gemini-3.5-flash")
AGENT_MODEL_LITE = _get("AGENT_MODEL_LITE", "gemini-3.5-flash-lite")

STORE = _get("STORE", "memory")
BASE_URL = _get("BASE_URL", "http://localhost:8080")
CONSOLE_KEY = _get("CONSOLE_KEY", "demo-console")
JOB_TOKEN = _get("JOB_TOKEN", "demo-job")

VAPID_PUBLIC_KEY = _get("VAPID_PUBLIC_KEY")
VAPID_PRIVATE_KEY = _get("VAPID_PRIVATE_KEY")
VAPID_SUBJECT = _get("VAPID_SUBJECT", "mailto:sahayak-demo@example.com")

GMAIL_USER = _get("GMAIL_USER")
GMAIL_APP_PASSWORD = _get("GMAIL_APP_PASSWORD").replace(" ", "")
BANK_INBOX = _get("BANK_INBOX")
CUSTOMER_EMAIL = _get("CUSTOMER_EMAIL")

FOLLOWUP_DEMO_MINUTES = int(_get("FOLLOWUP_DEMO_MINUTES", "1") or 0)
DEMO_MPIN = _get("DEMO_MPIN", "2580")

PUSH_ENABLED = bool(VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY)
EMAIL_ENABLED = bool(GMAIL_USER and GMAIL_APP_PASSWORD)
