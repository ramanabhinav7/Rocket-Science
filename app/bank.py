"""Bank-core mock (LLD section 10): demo customer, secure keypad, verification grants, card tools.

Digits typed on the keypad arrive only at the two /bank/pad endpoints below. They are hashed
with bcrypt, compared, and dropped. Nothing here logs a request body or returns digits.
"""

import secrets as pysecrets
from datetime import datetime, timedelta, timezone

import bcrypt
from fastapi import APIRouter
from pydantic import BaseModel

from . import banks, config
from .store import db, now

CUSTOMER_ID = "cust_suresh"
PAD_TTL = timedelta(minutes=2)
WEAK_PINS = {"0000", "1111", "2222", "3333", "4444", "5555", "6666", "7777", "8888", "9999",
             "1234", "4321", "1212", "0123", "9876"}


def _hash(pin: str) -> str:
    return bcrypt.hashpw(pin.encode(), bcrypt.gensalt(rounds=10)).decode()


def seed() -> None:
    db.set("customers", CUSTOMER_ID, {
        "id": CUSTOMER_ID,
        "name": "Suresh Yadav",
        "bank": banks.DEFAULT,
        "email": config.CUSTOMER_EMAIL,
        "cards": [
            {"last4": "4321", "network": "RuPay", "status": "active", "pin_set": True,
             "reported_lost": True, "issued": "2022-03"},
            {"last4": "8890", "network": "Visa", "status": "active", "pin_set": False,
             "reported_lost": False, "issued": "2026-11"},
        ],
        "txns": [
            {"id": "TXN-88123", "type": "atm_withdrawal", "amount": 5000, "status": "debited_not_dispensed",
             "atm_id": "NVB-PUNE-0142", "at": datetime(2026, 12, 4, 12, 50, tzinfo=timezone.utc)},
        ],
    })
    db.set("secrets", f"{CUSTOMER_ID}_mpin", {"hash": _hash(config.DEMO_MPIN), "set_at": now()})
    for card in ("4321", "8890"):
        db.delete("secrets", f"{CUSTOMER_ID}_pin_{card}")


def ensure_seeded() -> None:
    if db.get("customers", CUSTOMER_ID) is None:
        seed()


def get_customer() -> dict:
    return db.get("customers", CUSTOMER_ID)


def _card(customer: dict, last4: str) -> dict | None:
    return next((c for c in customer["cards"] if c["last4"] == last4), None)


def _last4(value) -> str:
    return "".join(ch for ch in str(value) if ch.isdigit())[-4:]


# ---- tools called by the agent; `turn` collects the UI action for this turn ----

def request_verification(s: dict, args: dict, turn: dict) -> dict:
    actions = [{"action": a.get("action"), "card": _last4(a.get("card_last4"))}
               for a in args.get("actions") or [] if a.get("action") in ("block_card", "set_pin")]
    if not actions:
        return {"error": "no_actions"}
    customer = get_customer()
    for a in actions:
        if not _card(customer, a["card"]):
            return {"error": "card_not_found", "card_last4": a["card"]}
    token = pysecrets.token_urlsafe(16)
    pad = {"token": token, "purpose": "verify", "actions": actions, "card": None,
           "expires_at": now() + PAD_TTL, "attempts_left": 3}
    db.update("sessions", s["id"], {"pad": pad})
    s["pad"] = pad
    turn["action"] = {"type": "open_pad", "purpose": "verify", "pad_token": token,
                      "cards": sorted({a["card"] for a in actions})}
    return {"status": "keypad_opened"}


def consume_grant(s: dict, action: str, card: str) -> bool:
    """Single use, listed action and card only, 2 minutes. Read and written straight from the store."""
    grant = (db.get("sessions", s["id"]) or {}).get("grant")
    if not grant or grant["expires_at"] < now():
        return False
    for a in grant["actions"]:
        if a["action"] == action and a["card"] == card and not a["used"]:
            a["used"] = True
            db.update("sessions", s["id"], {"grant": grant})
            s["grant"] = grant
            return True
    return False


def block_card(s: dict, args: dict, turn: dict) -> dict:
    card = _last4(args.get("card_last4"))
    customer = get_customer()
    c = _card(customer, card)
    if not c:
        return {"error": "card_not_found"}
    if c["status"] == "blocked":
        return {"error": "already_blocked"}
    if not consume_grant(s, "block_card", card):
        return {"error": "verification_required"}
    c["status"] = "blocked"
    c["blocked_at"] = now()
    db.update("customers", CUSTOMER_ID, {"cards": customer["cards"]})
    return {"status": "blocked", "card_last4": card}


def start_pin_setup(s: dict, args: dict, turn: dict) -> dict:
    card = _last4(args.get("card_last4"))
    c = _card(get_customer(), card)
    if not c:
        return {"error": "card_not_found"}
    if c["status"] == "blocked":
        return {"error": "card_blocked"}
    if not consume_grant(s, "set_pin", card):
        return {"error": "verification_required"}
    token = pysecrets.token_urlsafe(16)
    pad = {"token": token, "purpose": "set_pin", "actions": [], "card": card,
           "expires_at": now() + PAD_TTL, "attempts_left": 3}
    db.update("sessions", s["id"], {"pad": pad})
    s["pad"] = pad
    turn["action"] = {"type": "open_pad", "purpose": "set_pin", "pad_token": token, "card": card}
    return {"status": "pin_keypad_opened"}


# ---- keypad endpoints: the only place digits ever arrive ----

router = APIRouter(prefix="/bank/pad")


class VerifyIn(BaseModel):
    session_id: str
    pad_token: str
    mpin: str


class SetPinIn(BaseModel):
    session_id: str
    pad_token: str
    pin: str
    pin_confirm: str


def _live_pad(session_id: str, token: str, purpose: str) -> dict | None:
    pad = (db.get("sessions", session_id) or {}).get("pad")
    if not pad or pad["token"] != token or pad["purpose"] != purpose or pad["expires_at"] < now():
        return None
    return pad


@router.post("/verify")
def verify(body: VerifyIn) -> dict:
    pad = _live_pad(body.session_id, body.pad_token, "verify")
    if not pad:
        return {"ok": False, "attempts_left": 0, "error": "expired"}
    stored = db.get("secrets", f"{CUSTOMER_ID}_mpin")
    if stored and bcrypt.checkpw(body.mpin.encode(), stored["hash"].encode()):
        grant = {"actions": [{**a, "used": False} for a in pad["actions"]], "expires_at": now() + PAD_TTL}
        db.update("sessions", body.session_id, {"grant": grant, "pad": None})
        return {"ok": True, "attempts_left": pad["attempts_left"]}
    pad["attempts_left"] -= 1
    db.update("sessions", body.session_id, {"pad": pad if pad["attempts_left"] > 0 else None})
    return {"ok": False, "attempts_left": max(pad["attempts_left"], 0), "error": "wrong_mpin"}


@router.post("/set_pin")
def set_pin(body: SetPinIn) -> dict:
    pad = _live_pad(body.session_id, body.pad_token, "set_pin")
    if not pad:
        return {"ok": False, "error": "expired"}
    if not (body.pin.isdigit() and len(body.pin) == 4):
        return {"ok": False, "error": "four_digits"}
    if body.pin != body.pin_confirm:
        return {"ok": False, "error": "mismatch"}
    if body.pin in WEAK_PINS:
        return {"ok": False, "error": "weak_pin"}
    db.set("secrets", f"{CUSTOMER_ID}_pin_{pad['card']}", {"hash": _hash(body.pin), "set_at": now()})
    customer = get_customer()
    _card(customer, pad["card"])["pin_set"] = True
    db.update("customers", CUSTOMER_ID, {"cards": customer["cards"]})
    db.update("sessions", body.session_id, {"pad": None, "last_pin_card": pad["card"]})
    return {"ok": True}
