"""Delivery (LLD section 11.4): in-app notification, web push, email. Every channel can be off."""

import asyncio
import json
import logging
import smtplib
import ssl
import uuid
from email.message import EmailMessage

from pywebpush import WebPushException, webpush

from . import banks, config
from .store import db, now

log = logging.getLogger("sahayak.notify")


def _send_email_sync(to: str, subject: str, body: str, reply_to: str | None, jpeg: bytes | None,
                     bank_name: str) -> None:
    msg = EmailMessage()
    msg["From"] = f"Sahayak for {bank_name} <{config.GMAIL_USER}>"
    msg["To"] = to
    msg["Subject"] = subject
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(body)
    if jpeg:
        msg.add_attachment(jpeg, maintype="image", subtype="jpeg", filename="atm-screen.jpg")
    with smtplib.SMTP("smtp.gmail.com", 587, timeout=15) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        smtp.login(config.GMAIL_USER, config.GMAIL_APP_PASSWORD)
        smtp.send_message(msg)


async def send_email(to: str, subject: str, body: str, reply_to: str | None = None,
                     jpeg: bytes | None = None, bank_name: str = banks.DEFAULT) -> str:
    if not (config.EMAIL_ENABLED and to):
        return "skipped"
    try:
        await asyncio.wait_for(
            asyncio.to_thread(_send_email_sync, to, subject, body, reply_to, jpeg, bank_name), 25)
        return "sent"
    except Exception:
        log.exception("email to %s failed", to)
        return "failed"


async def email_bank_new_ticket(t: dict, customer: dict, jpeg: bytes | None) -> str:
    name = t.get("customer_name") or customer["name"]
    subject = f"[SAHAYAK {t['id']}] {t['category'].replace('_', ' ').capitalize()} - {name}"
    body = (
        f"New customer ticket from Sahayak.\n\n"
        f"Ticket: {t['id']}\nCustomer: {name} ({banks.of(t)})\n"
        f"Category: {t['category'].replace('_', ' ')}\nSeverity: {t['severity']}\n"
        f"Customer language: {t['language']}\nCustomer mood: {t['sentiment']}\n\n"
        f"Summary (English): {t['summary_en']}\n"
        f"Summary (customer's language): {t['summary_user']}\n"
        f"ATM screen read by the camera: {t['screen_text'] or '-'}\n\n"
        f"Staff console: {config.BASE_URL}/console.html\n\n"
        f"Reply to this email with your update, for example \"Approved, replacement card dispatched\".\n"
        f"Sahayak's follow-up agent reads replies and tells the customer in their language."
    )
    return await send_email(config.BANK_INBOX, subject, body, reply_to=config.GMAIL_USER, jpeg=jpeg,
                            bank_name=banks.of(t))


def _push_sync(subscription: dict, payload: dict) -> str:
    try:
        webpush(subscription_info=subscription, data=json.dumps(payload),
                vapid_private_key=config.VAPID_PRIVATE_KEY,
                vapid_claims={"sub": config.VAPID_SUBJECT},  # fresh dict: the library mutates it
                ttl=300, timeout=10)
        return "sent"
    except WebPushException as e:
        code = getattr(e.response, "status_code", None)
        log.warning("push failed with %s", code)
        return "gone" if code in (404, 410) else "failed"
    except Exception:
        log.exception("push failed")
        return "failed"


async def deliver(ticket: dict, title: str, text: str, english_line: str) -> dict:
    sid = ticket["session_id"]
    nid = uuid.uuid4().hex[:12]
    db.set("notifications", nid, {"id": nid, "session_id": sid, "ticket_id": ticket["id"],
                                  "lang": ticket.get("language", "en"), "title": title, "text": text,
                                  "created_at": now(), "channels": {}})
    channels = {}
    sub = (db.get("sessions", sid) or {}).get("push_subscription")
    if config.PUSH_ENABLED and sub:
        result = await asyncio.to_thread(_push_sync, sub, {"title": title, "body": text, "url": config.BASE_URL})
        if result == "gone":
            db.update("sessions", sid, {"push_subscription": None})
            result = "failed"
        channels["push"] = result
    else:
        channels["push"] = "skipped"
    channels["email"] = await send_email(
        config.CUSTOMER_EMAIL, f"Sahayak: update on your ticket {ticket['id']}",
        f"{text}\n\n{english_line}\n\n{banks.of(ticket)}, via Sahayak", bank_name=banks.of(ticket))
    db.update("notifications", nid, {"channels": channels})
    return channels
