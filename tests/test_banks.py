import asyncio
from pathlib import Path

from app import agent, bank, banks, prompts, tickets, turn
from app.ocr import ScreenRead
from app.store import db
from app.triage import Triage

JPEG = (Path(__file__).parent / "fixtures" / "atm_unable_to_read.jpg").read_bytes()
ARGS = {"category": "card_unreadable", "severity": "medium", "summary_en": "Chip damaged",
        "summary_user": "चिप खराब", "check_after_hours": 24}


def test_bank_is_read_from_the_atm_screen():
    assert banks.detect(["OSBI", "Your Transaction has been Declined."]) == "SBI"  # the logo reads as a leading O
    assert banks.detect(["Unable to read Chip on your card", "HDFC Bank Card holders"]) == "HDFC Bank"
    assert banks.detect(["STATEBANKOFINDIA ATM"]) == "SBI"  # OCR dropped the spaces
    assert banks.detect(["UNION BANK OF INDIA"]) == "Union Bank of India"
    assert banks.detect(["SBI", "HDFC Bank Card holders"]) == "SBI"  # the first bank on the screen wins
    assert banks.detect(["NAVODAYA BANK ATM", "UNABLE TO READ CARD"]) == "Navodaya Bank"
    assert banks.detect(["NAVOOAYA BANK ATM", "UNABLE TO READ CARD"]) == "Navodaya Bank"  # one letter misread
    assert banks.detect(["NAVIGATE TO THE MAIN MENU"]) is None
    assert banks.detect(["Your card has been retained", "Please contact your bank"]) is None
    assert banks.detect(["PRESS YES", "BANK WILL CONTACT YOU"]) is None


def test_sahayak_speaks_for_the_bank_on_the_screen_and_the_ticket_carries_it():
    bank.seed()
    customer = bank.get_customer()
    s = turn.new_session(name="Asha Devi")
    assert "voice helper of Navodaya Bank" in prompts.system_prompt(s, customer)
    s["bank_name"] = "SBI"
    prompt = prompts.system_prompt(s, customer)
    assert "voice helper of SBI" in prompt and "Navodaya" not in prompt
    t = tickets.create(s, ARGS, [], "card nahi chal raha")
    assert t["bank_name"] == "SBI" and tickets.full(t)["customer"]["bank"] == "SBI"
    assert "updates from SBI" in prompts.compose_prompt(t, [{"status": "approved", "text_en": "ok"}])


def test_turn_takes_the_bank_from_the_screen_and_keeps_it(monkeypatch):
    problem = ["card_unreadable"]

    async def fake_triage(audio, mime, s, lang_hint):
        return Triage(transcript="card nahi chal raha", language="hi", english_gist="card fails", yes_no="none",
                      category=problem[0], confidence=0.9, sentiment="worried", spoke_secret=False,
                      needs_reasoning=False)

    async def fake_agent(s, customer, user_text, image, model, frames):
        return agent.AgentResult(text="ठीक है", kind="instruct")

    def screen(*lines):
        return lambda frames: ScreenRead(text=" | ".join(lines), lines=list(lines), best_index=0, text_ok=True)

    monkeypatch.setattr(turn.triage, "run", fake_triage)
    monkeypatch.setattr(turn.agent, "run", fake_agent)
    bank.seed()
    s = turn.new_session(lang="hi")

    def say() -> dict:
        return asyncio.run(turn.handle(s["id"], b"audio", "audio/wav", [JPEG], "environment", None, None, "hi"))

    monkeypatch.setattr(turn.ocr, "read_screen", screen("Your card has been retained", "Please contact your bank"))
    assert (say()["bank"], db.get("sessions", s["id"])["bank_name"]) == ("Navodaya Bank", None)
    monkeypatch.setattr(turn.ocr, "read_screen", screen("OSBI", "Your Transaction has been Declined."))
    out = say()
    assert (out["bank"], out["screen_bank"]) == ("SBI", "SBI")
    assert db.get("sessions", s["id"])["bank_name"] == "SBI"
    monkeypatch.setattr(turn.ocr, "read_screen", screen("Your card has been retained", "Please contact your bank"))
    out = say()  # the same problem, on a screen that names no bank: the bank stays
    assert (out["bank"], out["screen_bank"], out["push_on"]) == ("SBI", "", False)
    problem[0] = "cash_not_dispensed"
    out = say()  # a new problem starts from the screen in front of the camera: no bank named, so the demo bank
    assert (out["bank"], db.get("sessions", s["id"])["bank_name"]) == ("Navodaya Bank", None)


def test_emails_are_sent_in_the_name_of_the_tickets_bank(monkeypatch):
    from app import config, notify

    sent = []

    class FakeSmtp:
        def __init__(self, *args, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *exc): return False
        def starttls(self, context=None): pass
        def login(self, user, password): pass
        def send_message(self, msg): sent.append(msg)

    monkeypatch.setattr(notify.smtplib, "SMTP", FakeSmtp)
    monkeypatch.setattr(config, "GMAIL_USER", "sahayak@example.com")
    monkeypatch.setattr(config, "EMAIL_ENABLED", True)
    monkeypatch.setattr(config, "BANK_INBOX", "bank@example.com")
    monkeypatch.setattr(config, "CUSTOMER_EMAIL", "customer@example.com")
    bank.seed()
    s = turn.new_session(lang="hi", name="Asha Devi")
    s["bank_name"] = "SBI"
    t = tickets.create(s, ARGS, [JPEG], "card nahi chal raha")
    assert asyncio.run(notify.email_bank_new_ticket(t, bank.get_customer(), JPEG)) == "sent"
    channels = asyncio.run(notify.deliver(t, "Update", "नया कार्ड स्वीकृत", "Update from SBI: approved"))
    assert channels["email"] == "sent"
    to_bank, to_customer = sent
    assert to_bank["From"] == "Sahayak for SBI <sahayak@example.com>"
    assert to_bank["To"] == "bank@example.com"
    assert to_bank["Subject"] == f"[SAHAYAK {t['id']}] Card unreadable - Asha Devi"
    assert "Customer: Asha Devi (SBI)" in to_bank.get_body().get_content()
    assert [part.get_content_type() for part in to_bank.iter_attachments()] == ["image/jpeg"]
    assert to_customer["To"] == "customer@example.com" and "SBI, via Sahayak" in to_customer.get_content()


def test_bank_names_match_whole_words_only():
    assert banks.detect(["As per Reserve Bank of India guidelines"]) is None
    assert banks.detect(["INDIAN BANKING CODES AND STANDARDS"]) is None
    assert banks.detect(["HDFCBANK ATM"]) == "HDFC Bank"
    assert banks.detect(["Welcome to Bank of India"]) == "Bank of India"
    assert banks.detect(["as per directions of the Reserve", "Bank of India, charges may apply"]) is None
    assert banks.detect(["State", "Bank of India"]) == "SBI"  # a name wrapped over two lines
    assert banks.detect(["UNION BANK", "OF INDIA"]) == "Union Bank of India"
