import asyncio
from email.message import EmailMessage

from fastapi.testclient import TestClient

from app import bank, config, followup, tickets, turn
from app.main import app
from app.store import db


def _mail(sender: str, subject: str, body: str) -> bytes:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = sender, "sahayak@example.com", subject
    msg.set_content(body)
    return msg.as_bytes()


def test_parse_bank_reply(monkeypatch):
    monkeypatch.setattr(config, "GMAIL_USER", "sahayak@example.com")
    raw = _mail("Abhinav <abhinav@example.com>", "Re: [SAHAYAK TKT-1042] Card unreadable - Suresh Yadav",
                "Approved, replacement card dispatched today.\n\nOn Fri, 5 Dec 2026 at 22:10, Sahayak <x>\n"
                "wrote:\n> New customer ticket from Sahayak.")
    assert followup.parse_reply(raw) == ("TKT-1042", "approved", "Approved, replacement card dispatched today.")


def test_own_mail_and_untagged_mail_are_ignored(monkeypatch):
    monkeypatch.setattr(config, "GMAIL_USER", "sahayak@example.com")
    assert followup.parse_reply(_mail("sahayak@example.com", "[SAHAYAK TKT-1042] x", "hi")) is None
    assert followup.parse_reply(_mail("a@example.com", "Lunch?", "approved")) is None


def test_only_the_bank_inbox_can_update_a_ticket_by_email(monkeypatch):
    monkeypatch.setattr(config, "GMAIL_USER", "sahayak@example.com")
    monkeypatch.setattr(config, "BANK_INBOX", "bank@example.com")
    subject = "Re: [SAHAYAK TKT-1042] Card unreadable - Asha Devi"
    assert followup.parse_reply(_mail("Stranger <someone@example.org>", subject, "Resolved")) is None
    assert followup.parse_reply(_mail("Bank Staff <BANK@Example.com>", subject, "Resolved")) == (
        "TKT-1042", "resolved", "Resolved")
    assert followup._mailbox("A.B.C@GoogleMail.com") == "abc@gmail.com"  # Gmail ignores dots and has two domains


def test_keyword_status():
    assert followup.keyword_status("Not approved, documents missing") == "rejected"
    assert followup.keyword_status("Issue resolved") == "resolved"
    assert followup.keyword_status("Looking into it") == "in_progress"


def test_console_update_gives_exactly_one_notification(monkeypatch):
    async def fake_compose(t, updates):
        return followup.Compose(title="Update", text=f"{t['id']}: {updates[-1]['text_en']}")

    monkeypatch.setattr(followup, "compose", fake_compose)
    bank.seed()
    s = turn.new_session(lang="hi")
    t = tickets.create(s, {"category": "card_unreadable", "severity": "medium", "summary_en": "Chip damaged",
                           "summary_user": "चिप खराब", "check_after_hours": 24}, [], "card nahi chal raha")
    client = TestClient(app)
    r = client.post(f"/api/console/tickets/{t['id']}/update", headers={"X-Console-Key": config.CONSOLE_KEY},
                    json={"status": "approved", "note_en": "Replacement card dispatched"})
    assert r.status_code == 200
    asyncio.run(followup.run())
    asyncio.run(followup.run())
    notes = client.get("/api/notifications", params={"session_id": s["id"]}).json()
    assert [n["text"] for n in notes] == [f"{t['id']}: Replacement card dispatched"]
    assert db.get("tickets", t["id"])["check_log"][0]["result"].startswith("Bank update sent")
