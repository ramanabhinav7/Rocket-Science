import logging
from datetime import timedelta

from fastapi.testclient import TestClient

from app import bank, turn
from app.main import app
from app.store import db, now

client = TestClient(app)
NEW_PIN = "5926"


def _verified_session(actions):
    bank.seed()
    s = turn.new_session()
    t = {"action": None}
    bank.request_verification(s, {"actions": actions}, t)
    r = client.post("/bank/pad/verify", json={"session_id": s["id"], "pad_token": t["action"]["pad_token"],
                                              "mpin": "2580"}).json()
    assert r["ok"]
    return db.get("sessions", s["id"])


def test_grant_is_single_use_even_after_a_turn_saves_the_session():
    stale = _verified_session([{"action": "block_card", "card_last4": "4321"}])
    assert bank.block_card(stale, {"card_last4": "4321"}, {})["status"] == "blocked"
    db.update("sessions", stale["id"], {k: stale.get(k) for k in turn.OWNED})  # what a turn writes
    bank.seed()  # card active again, so only the used grant can stop a second block
    assert bank.block_card(db.get("sessions", stale["id"]), {"card_last4": "4321"}, {}) == {
        "error": "verification_required"}


def test_grant_covers_only_listed_action_and_card():
    s = _verified_session([{"action": "block_card", "card_last4": "4321"}])
    assert bank.block_card(s, {"card_last4": "8890"}, {}) == {"error": "verification_required"}
    assert bank.start_pin_setup(s, {"card_last4": "8890"}, {}) == {"error": "verification_required"}


def test_expired_grant_is_refused():
    s = _verified_session([{"action": "block_card", "card_last4": "4321"}])
    grant = s["grant"]
    grant["expires_at"] = now() - timedelta(seconds=1)
    db.update("sessions", s["id"], {"grant": grant})
    assert bank.block_card(s, {"card_last4": "4321"}, {}) == {"error": "verification_required"}


def test_keypad_closes_after_three_wrong_mpins():
    bank.seed()
    s = turn.new_session()
    t = {"action": None}
    bank.request_verification(s, {"actions": [{"action": "block_card", "card_last4": "4321"}]}, t)
    body = {"session_id": s["id"], "pad_token": t["action"]["pad_token"], "mpin": "0000"}
    left = [client.post("/bank/pad/verify", json=body).json()["attempts_left"] for _ in range(3)]
    assert left == [2, 1, 0]
    assert not client.post("/bank/pad/verify", json=body | {"mpin": "2580"}).json()["ok"]


def test_typed_digits_never_stored_or_logged(caplog):
    caplog.set_level(logging.DEBUG)
    s = _verified_session([{"action": "set_pin", "card_last4": "8890"}])
    t = {"action": None}
    assert bank.start_pin_setup(s, {"card_last4": "8890"}, t)["status"] == "pin_keypad_opened"
    body = {"session_id": s["id"], "pad_token": t["action"]["pad_token"], "pin": NEW_PIN, "pin_confirm": "5927"}
    assert client.post("/bank/pad/set_pin", json=body).json() == {"ok": False, "error": "mismatch"}
    assert client.post("/bank/pad/set_pin", json=body | {"pin_confirm": NEW_PIN}).json() == {"ok": True}
    assert next(c for c in bank.get_customer()["cards"] if c["last4"] == "8890")["pin_set"]
    everything = repr(db._docs) + caplog.text
    assert NEW_PIN not in everything and "2580" not in everything
