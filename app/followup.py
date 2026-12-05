"""Scheduled follow-up agent (LLD section 11.3).

Cloud Scheduler calls /jobs/followup every minute; the console's "Run follow-up now" calls the same code.
One process-wide lock serialises runs (Cloud Run runs a single instance).
"""

import asyncio
import email
import imaplib
import logging
import re
import ssl
from email import policy
from email.utils import parseaddr

from google.genai import types
from pydantic import BaseModel

from . import banks, config, gemini, notify, prompts
from .store import db, now
from .tickets import interval

log = logging.getLogger("sahayak.followup")

ACTIVE = {"open", "in_progress", "approved"}
SUBJECT_RE = re.compile(r"\[SAHAYAK (TKT-\d+)\]")
_lock = asyncio.Lock()


class Compose(BaseModel):
    title: str
    text: str


def keyword_status(text: str) -> str:
    t = text.lower()
    if any(w in t for w in ("reject", "declin", "not approved", "cannot approve")):
        return "rejected"
    if any(w in t for w in ("resolved", "fixed", "completed", "delivered", "done")):
        return "resolved"
    if any(w in t for w in ("approve", "dispatch", "issued", "sent")):
        return "approved"
    return "in_progress"


def strip_quoted(body: str) -> str:
    lines = body.replace("\r\n", "\n").split("\n")
    kept = []
    for i, line in enumerate(lines):
        s = line.strip()
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if s.startswith(">") or s.startswith("-----Original") or (
                s.startswith("On ") and ("wrote:" in s or "wrote:" in nxt)):
            break
        kept.append(line)
    return "\n".join(kept).strip()


def _mailbox(address: str) -> str:
    """An address in a form that can be compared: lower case, and for Gmail without the dots it ignores."""
    local, _, domain = address.strip().lower().partition("@")
    if domain in ("gmail.com", "googlemail.com"):
        local, domain = local.replace(".", ""), "gmail.com"
    return f"{local}@{domain}"


def parse_reply(raw: bytes) -> tuple[str, str, str] | None:
    """(ticket_id, status, text) for a reply from the bank's inbox, or None for anything else."""
    msg = email.message_from_bytes(raw, policy=policy.default)
    sender = _mailbox(parseaddr(msg.get("From", ""))[1])
    if sender == _mailbox(config.GMAIL_USER):
        return None
    match = SUBJECT_RE.search(msg.get("Subject", ""))
    if not match:
        return None
    if config.BANK_INBOX and sender != _mailbox(config.BANK_INBOX):  # anyone can write to this mailbox
        log.warning("ignored a reply about %s: it did not come from the bank's inbox", match.group(1))
        return None
    part = msg.get_body(preferencelist=("plain", "html"))
    text = part.get_content() if part else ""
    if part is not None and part.get_content_type() == "text/html":
        text = re.sub(r"<[^>]+>", " ", text)
    text = strip_quoted(text)[:1000]
    return (match.group(1), keyword_status(text), text) if text else None


def _read_bank_replies_sync() -> list[tuple[str, str, str]]:
    box = imaplib.IMAP4_SSL("imap.gmail.com", 993, ssl_context=ssl.create_default_context(), timeout=20)
    try:
        box.login(config.GMAIL_USER, config.GMAIL_APP_PASSWORD)
        box.select("INBOX")
        _, data = box.search(None, '(UNSEEN SUBJECT "SAHAYAK")')
        replies = []
        for num in data[0].split()[-20:]:
            _, fetched = box.fetch(num, "(RFC822)")  # marks the message seen
            parsed = parse_reply(fetched[0][1])
            if parsed:
                replies.append(parsed)
        return replies
    finally:
        try:
            box.logout()
        except Exception:
            pass


async def compose(t: dict, updates: list[dict]) -> Compose:
    cfg = types.GenerateContentConfig(
        response_mime_type="application/json", response_schema=Compose, max_output_tokens=1024,
        thinking_config=types.ThinkingConfig(thinking_level="low"))
    try:
        resp = await gemini.generate(config.AGENT_MODEL_LITE, prompts.compose_prompt(t, updates), cfg)
        return resp.parsed if isinstance(resp.parsed, Compose) else Compose.model_validate_json(resp.text or "")
    except Exception:
        log.exception("compose failed for %s", t["id"])
        return Compose(title=t["id"], text=updates[-1]["text_en"])


async def run() -> dict:
    async with _lock:
        emails_read = 0
        if config.EMAIL_ENABLED:
            try:
                replies = await asyncio.wait_for(asyncio.to_thread(_read_bank_replies_sync), 40)
            except Exception:
                log.exception("inbox read failed")
                replies = []
            for tid, status, text in replies:
                t = db.get("tickets", tid)
                if not t or "bank_updates" not in t:
                    continue
                t["bank_updates"].append({"at": now(), "source": "email", "status": status, "text_en": text})
                db.update("tickets", tid, {"bank_updates": t["bank_updates"], "status": status, "updated_at": now()})
                emails_read += 1

        processed = 0
        for t in db.list("tickets"):
            if "bank_updates" not in t:  # a stub left by a write that arrived after "Reset demo"
                continue
            new = t["bank_updates"][t.get("notified_count", 0):]
            due = t["status"] in ACTIVE and t["next_check_at"] <= now()
            if not new and not due:
                continue
            processed += 1
            fields = {}
            if new:
                msg = await compose(t, new)
                channels = await notify.deliver(
                    t, msg.title, msg.text, english_line=f"Update from {banks.of(t)}: {new[-1]['text_en']}")
                result = f"Bank update sent to customer (in-app, push {channels['push']}, email {channels['email']})"
                fields["notified_count"] = len(t["bank_updates"])
            else:
                result = "Checked with the bank: no change yet"
            fields["check_log"] = (t.get("check_log") or [])[-9:] + [{"at": now(), "result": result}]
            fields["next_check_at"] = now() + interval(t)
            fields["updated_at"] = now()
            if db.get("tickets", t["id"]) is not None:  # not deleted by "Reset demo" while this ran
                db.update("tickets", t["id"], fields)
        return {"processed": processed, "emails_read": emails_read}
