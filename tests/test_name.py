import asyncio

import cv2
import numpy as np
from fastapi.testclient import TestClient

from app import agent, bank, config, followup, notify, prompts, tickets, turn
from app.main import app
from app.store import db

client = TestClient(app)
ARGS = {"category": "card_unreadable", "severity": "medium", "summary_en": "Chip damaged",
        "summary_user": "चिप खराब", "check_after_hours": 24}


class Call:
    """What Gemini sends when it calls create_ticket."""

    def __init__(self, **args):
        self.name, self.args, self.id = "create_ticket", args, "c1"


async def _create_ticket(s: dict, **extra) -> dict:
    t = {"action": None, "ticket_id": None, "user_text": "", "frames": [], "pending": []}
    out = await agent._dispatch(Call(**(ARGS | extra)), s, t)
    await asyncio.gather(*t["pending"])
    return out


def test_clean_name_keeps_names_in_any_script_and_drops_the_rest():
    assert tickets.clean_name("  इंद्रनील   मंडल ") == "इंद्रनील मंडल"
    assert tickets.clean_name("ইন্দ্রনীল মণ্ডল") == "ইন্দ্রনীল মণ্ডল"
    assert tickets.clean_name("Mary-Ann O'Neil Jr.") == "Mary-Ann O'Neil Jr."
    assert tickets.clean_name("Ravi\r\nKumar 2580") == "Ravi Kumar"
    assert tickets.clean_name(None) == "" and tickets.clean_name("12345") == ""
    assert len(tickets.clean_name("a" * 200)) == 60


def test_ticket_waits_until_the_customer_has_given_a_name():
    bank.seed()
    s = turn.new_session()
    assert asyncio.run(_create_ticket(s))["error"] == "customer_name_needed"
    assert db.list("tickets", "session_id", s["id"]) == []
    out = asyncio.run(_create_ticket(s, customer_name="Ramesh Kumar"))
    assert db.get("tickets", out["ticket_id"])["customer_name"] == "Ramesh Kumar"
    assert db.get("sessions", s["id"])["user_name"] == "Ramesh Kumar"


def test_typed_name_goes_on_the_ticket_and_survives_a_turn_save():
    bank.seed()
    r = client.post("/api/session", json={"lang_hint": "hi", "name": "  Asha  Devi "}).json()
    assert r["customer"] == {"name": "Asha Devi", "bank": "Navodaya Bank"}
    s = db.get("sessions", r["session_id"])
    out = asyncio.run(_create_ticket(s, customer_name="Someone Else"))  # the typed name wins
    assert db.get("tickets", out["ticket_id"])["customer_name"] == "Asha Devi"
    db.update("sessions", s["id"], {k: s.get(k) for k in turn.OWNED})  # what a turn writes
    again = client.post("/api/session", json={"session_id": s["id"]}).json()  # no name sent: keep it
    assert again["customer"]["name"] == "Asha Devi"
    renamed = client.post("/api/session", json={"session_id": s["id"], "name": "Asha D"}).json()
    assert renamed["customer"]["name"] == "Asha D"


def test_agent_is_told_to_ask_only_while_the_name_is_unknown():
    bank.seed()
    customer = bank.get_customer()
    assert "name not known yet" in prompts.system_prompt({"language": "hi"}, customer)
    known = prompts.system_prompt({"language": "hi", "user_name": "Asha Devi"}, customer)
    assert "CUSTOMER: Asha Devi." in known and "name not known" not in known


def test_bank_email_and_console_carry_the_name_on_the_ticket(monkeypatch):
    sent = {}

    async def fake_send(to, subject, body, reply_to=None, jpeg=None, bank_name=None):
        sent.update(to=to, subject=subject, body=body, bank_name=bank_name)
        return "sent"

    monkeypatch.setattr(notify, "send_email", fake_send)
    monkeypatch.setattr(config, "BANK_INBOX", "bank@example.com")
    bank.seed()
    t = tickets.create(turn.new_session(name="Asha Devi"), ARGS, [], "card nahi chal raha")
    asyncio.run(notify.email_bank_new_ticket(t, bank.get_customer(), None))
    assert sent["to"] == "bank@example.com"
    assert sent["subject"] == f"[SAHAYAK {t['id']}] Card unreadable - Asha Devi"
    assert "Customer: Asha Devi (Navodaya Bank)" in sent["body"] and sent["bank_name"] == "Navodaya Bank"
    headers = {"X-Console-Key": config.CONSOLE_KEY}
    detail = client.get(f"/api/console/tickets/{t['id']}", headers=headers).json()
    assert detail["customer"] == {"name": "Asha Devi", "bank": "Navodaya Bank"}
    listed = client.get("/api/console/tickets", headers=headers).json()
    assert next(x for x in listed if x["id"] == t["id"])["customer_name"] == "Asha Devi"


def test_qr_code_on_the_demo_page_opens_the_app(monkeypatch):
    monkeypatch.setattr(config, "BASE_URL", "https://sahayak.example.app")
    png = client.get("/api/qr.png").content
    image = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)
    assert cv2.QRCodeDetector().detectAndDecode(image)[0] == "https://sahayak.example.app/"


# ---- the agent loop, with Gemini replaced by a script of responses ----

def _response(*calls):
    """A Gemini response that carries these function calls: (name, args) pairs."""
    from types import SimpleNamespace

    from google.genai import types

    parts = [types.Part.from_function_call(name=name, args=args) for name, args in calls]
    function_calls = [SimpleNamespace(name=name, args=args, id=f"call{i}") for i, (name, args) in enumerate(calls)]
    return SimpleNamespace(candidates=[SimpleNamespace(content=types.Content(role="model", parts=parts),
                                                       finish_reason=None)], function_calls=function_calls)


def _run_agent(monkeypatch, s: dict, script: list) -> tuple[agent.AgentResult, list]:
    seen = []

    async def fake_generate(model, contents, cfg):
        seen.append(list(contents))
        return script[min(len(seen), len(script)) - 1]

    monkeypatch.setattr(agent.gemini, "generate", fake_generate)
    result = asyncio.run(agent.run(s, bank.get_customer(), "हाँ", None, "test-model", []))
    return result, seen


def test_a_reply_sent_with_a_refused_ticket_is_not_used(monkeypatch):
    bank.seed()
    s = turn.new_session(lang="hi")
    promise = ("reply_to_user", {"text": "मैंने टिकट बना दिया है।", "kind": "escalated"})
    ask = ("reply_to_user", {"text": "आपका नाम क्या है?", "kind": "ask_open"})
    result, seen = _run_agent(monkeypatch, s, [_response(("create_ticket", ARGS), promise), _response(ask)])
    assert (result.text, result.kind, result.ticket_id) == ("आपका नाम क्या है?", "ask_open", None)
    assert db.list("tickets", "session_id", s["id"]) == []
    told = [p.function_response.response for p in seen[1][-1].parts]  # what the model saw after the first try
    assert [r["error"] for r in told] == ["customer_name_needed", "not_sent"]


def test_sahayak_asks_in_fixed_words_when_the_model_never_asks(monkeypatch):
    bank.seed()
    s = turn.new_session(lang="bn")
    promise = ("reply_to_user", {"text": "টিকিট তৈরি হয়েছে।", "kind": "escalated"})
    result, seen = _run_agent(monkeypatch, s, [_response(("create_ticket", ARGS), promise)])
    assert len(seen) == 4 and result.text == prompts.ASK_NAME["bn"] and result.kind == "ask_open"
    assert db.list("tickets", "session_id", s["id"]) == []


def test_a_name_in_another_script_is_asked_for_in_english_letters_once(monkeypatch):
    bank.seed()
    s = turn.new_session(lang="hi")
    done = ("reply_to_user", {"text": "रमेश जी, टिकट बन गया है।", "kind": "escalated"})
    result, _ = _run_agent(monkeypatch, s, [
        _response(("create_ticket", ARGS | {"customer_name": "रमेश कुमार"}), done),
        _response(("create_ticket", ARGS | {"customer_name": "Ramesh Kumar"}), done)])
    assert db.get("tickets", result.ticket_id)["customer_name"] == "Ramesh Kumar"
    assert result.text.endswith(prompts.TICKET_SUFFIX["hi"].format(id=result.ticket_id))

    s2 = turn.new_session(lang="hi")  # the model insists on Devanagari: accept it the second time
    stubborn = _response(("create_ticket", ARGS | {"customer_name": "रमेश कुमार"}), done)
    result, _ = _run_agent(monkeypatch, s2, [stubborn])
    assert db.get("tickets", result.ticket_id)["customer_name"] == "रमेश कुमार"


def test_a_name_needs_a_letter_and_a_restarted_session_keeps_the_typed_name(monkeypatch):
    assert tickets.clean_name(".") == "" and tickets.clean_name(" - ' ") == ""

    async def no_speech(audio, mime, s, lang_hint):
        return None

    monkeypatch.setattr(turn.triage, "run", no_speech)
    bank.seed()
    r = client.post("/api/turn", data={"session_id": "gone-after-reset", "camera": "environment", "name": "Asha Devi"},
                    files=[("audio", ("a.wav", b"x", "audio/wav"))])
    assert r.status_code == 200
    assert db.get("sessions", "gone-after-reset")["user_name"] == "Asha Devi"


def test_keypad_opened_in_the_same_turn_is_not_replaced_by_the_ticket_card(monkeypatch):
    bank.seed()
    s = turn.new_session(lang="en", name="Asha Devi")
    verify = ("request_verification", {"actions": [{"action": "block_card", "card_last4": "4321"}]})
    say = ("reply_to_user", {"text": "Type your mPIN on the green keypad.", "kind": "instruct"})
    result, _ = _run_agent(monkeypatch, s, [_response(verify, ("create_ticket", ARGS), say)])
    assert result.action["type"] == "open_pad" and result.ticket_id
    assert result.text.endswith(prompts.TICKET_SUFFIX["en"].format(id=result.ticket_id))


def test_fallback_words_are_true_when_a_ticket_exists(monkeypatch):
    bank.seed()
    s = turn.new_session(lang="hi", name="Asha Devi")
    result, _ = _run_agent(monkeypatch, s, [_response(("create_ticket", ARGS)), _response()])  # then no reply at all
    assert result.ticket_id and result.kind == "escalated"
    assert result.text == prompts.TICKET_SUFFIX["hi"].format(id=result.ticket_id)


def test_a_reply_sent_with_a_failed_tool_is_not_used(monkeypatch):
    bank.seed()
    s = turn.new_session(lang="en", name="Asha Devi")
    real_create, failed = tickets.create, []

    def create_fails_once(*args):
        if not failed:
            failed.append(1)
            raise RuntimeError("store is down")
        return real_create(*args)

    monkeypatch.setattr(tickets, "create", create_fails_once)
    promise = ("reply_to_user", {"text": "I have raised a ticket.", "kind": "escalated"})
    result, seen = _run_agent(monkeypatch, s, [_response(("create_ticket", ARGS), promise)])
    assert len(seen) == 2 and result.ticket_id and result.ticket_id in result.text
    assert [p.function_response.response["error"] for p in seen[1][-1].parts] == ["tool_failed", "not_sent"]


def test_not_given_goes_on_that_ticket_only_and_accents_are_latin_letters(monkeypatch):
    bank.seed()
    s = turn.new_session(lang="en")
    assert asyncio.run(_create_ticket(s, customer_name="Not given"))["error"] == "customer_name_needed"  # not asked yet
    s["last_agent_kind"] = "ask_open"  # Sahayak asked, the customer refused
    out = asyncio.run(_create_ticket(s, customer_name="Not given"))
    assert db.get("tickets", out["ticket_id"])["customer_name"] == "Not given"
    assert s["user_name"] is None and db.get("sessions", s["id"])["user_name"] is None
    s3 = turn.new_session(lang="en")
    s3["last_agent_kind"] = "ask_open"
    asyncio.run(_create_ticket(s3, customer_name="Unknown."))
    assert s3["user_name"] is None and db.get("sessions", s3["id"])["user_name"] is None
    s2 = turn.new_session(lang="en")
    out = asyncio.run(_create_ticket(s2, customer_name="Zoë D'Souza"))  # no "write it in English letters" refusal
    assert db.get("tickets", out["ticket_id"])["customer_name"] == "Zoë D'Souza"


def test_a_filed_case_stays_open_for_the_same_problem_so_no_second_ticket(monkeypatch):
    from app.triage import Triage

    def said(category, confidence=0.9, yes_no="none"):
        return Triage(transcript="x", language="hi", english_gist="x", yes_no=yes_no, category=category,
                      confidence=confidence, sentiment="calm", spoke_secret=False, needs_reasoning=False)

    s = {"case": {"category": "card_unreadable", "status": "escalated", "ticket_id": "TKT-1", "questions_asked": 2}}
    assert turn.update_case(s, said("card_unreadable")) is False and s["case"]["ticket_id"] == "TKT-1"
    bank.seed()
    assert "TICKET: TKT-1 is already filed" in prompts.system_prompt({"language": "hi", **s}, bank.get_customer())
    assert "TICKET:" not in prompts.system_prompt({"language": "hi"}, bank.get_customer())
    assert turn.update_case(s, said("cash_not_dispensed")) is True and s["case"]["ticket_id"] is None  # a new problem
    s["case"]["status"] = "resolved"
    assert turn.update_case(s, said("cash_not_dispensed")) is True  # the same problem again after it was fixed


def test_reset_leaves_no_broken_session_and_empty_keys_open_nothing(monkeypatch):
    async def no_speech(audio, mime, s, lang_hint):
        return None

    monkeypatch.setattr(turn.triage, "run", no_speech)
    bank.seed()
    gone = {"session_id": "deleted-by-reset", "subscription": {"endpoint": "https://push.example/x"}}
    assert client.post("/api/push/subscribe", json=gone).status_code == 404
    assert db.get("sessions", "deleted-by-reset") is None
    db.update("sessions", "stub-after-reset", {"history": []})  # what a turn in flight during the reset leaves
    r = client.post("/api/turn", data={"session_id": "stub-after-reset", "camera": "environment"},
                    files=[("audio", ("a.wav", b"x", "audio/wav"))])
    assert r.status_code == 200 and db.get("sessions", "stub-after-reset")["id"] == "stub-after-reset"
    db.update("sessions", "stub-2", {"history": []})
    assert client.post("/api/session", json={"session_id": "stub-2"}).json()["session_id"] != "stub-2"

    # A ticket deleted by "Reset demo" while its bank email was going out comes back as a stub with no fields.
    db.update("tickets", "TKT-GONE", {"bank_email": "sent"})
    headers = {"X-Console-Key": config.CONSOLE_KEY}
    listed = client.get("/api/console/tickets", headers=headers)
    assert listed.status_code == 200 and "TKT-GONE" not in [t["id"] for t in listed.json()]
    assert client.get("/api/console/tickets/TKT-GONE", headers=headers).status_code == 404
    assert "processed" in asyncio.run(followup.run())
    assert client.post("/api/console/reset", headers=headers, json={}).json() == {"ok": True}
    assert db.get("tickets", "TKT-GONE") is None and db.get("sessions", "stub-2") is None

    monkeypatch.setattr(config, "CONSOLE_KEY", "")
    monkeypatch.setattr(config, "JOB_TOKEN", "")
    assert client.get("/api/console/tickets").status_code == 401
    assert client.post("/jobs/followup").status_code == 401


def test_a_reply_sent_with_a_refused_bank_action_is_not_used(monkeypatch):
    bank.seed()
    s = turn.new_session(lang="en", name="Asha Devi")
    blocked = ("reply_to_user", {"text": "Your card is blocked.", "kind": "resolved"})
    verify = ("request_verification", {"actions": [{"action": "block_card", "card_last4": "4321"}]})
    ask = ("reply_to_user", {"text": "Type your mPIN on the green keypad.", "kind": "instruct"})
    result, seen = _run_agent(monkeypatch, s, [_response(("block_card", {"card_last4": "4321"}), blocked),
                                               _response(verify, ask)])
    assert (result.text, result.action["type"]) == ("Type your mPIN on the green keypad.", "open_pad")
    assert [p.function_response.response["error"] for p in seen[1][-1].parts] == ["verification_required", "not_sent"]
    assert bank.get_customer()["cards"][0]["status"] == "active"


def test_a_keypad_announced_by_a_discarded_reply_does_not_open(monkeypatch):
    bank.seed()
    s = turn.new_session(lang="en")  # no name yet
    verify = ("request_verification", {"actions": [{"action": "block_card", "card_last4": "4321"}]})
    say = ("reply_to_user", {"text": "Type your mPIN. I have also raised a ticket.", "kind": "instruct"})
    ask = ("reply_to_user", {"text": "What name should I put on the ticket?", "kind": "ask_open"})
    result, _ = _run_agent(monkeypatch, s, [_response(verify, ("create_ticket", ARGS), say), _response(ask)])
    assert (result.kind, result.action, result.ticket_id) == ("ask_open", None, None)


def test_a_case_with_a_ticket_stays_open_whatever_kind_the_next_reply_has(monkeypatch):
    from app.triage import Triage

    async def fake_triage(audio, mime, s, lang_hint):
        return Triage(transcript="mera card nahi chal raha", language="hi", english_gist="card fails", yes_no="none",
                      category="card_unreadable", confidence=0.9, sentiment="calm", spoke_secret=False,
                      needs_reasoning=False)

    replies = [agent.AgentResult(text="टिकट बन गया।", kind="escalated", ticket_id="TKT-7"),
               agent.AgentResult(text="आपका टिकट पहले से दर्ज है।", kind="resolved")]

    async def fake_agent(s, customer, user_text, image, model, frames):
        return replies.pop(0)

    monkeypatch.setattr(turn.triage, "run", fake_triage)
    monkeypatch.setattr(turn.agent, "run", fake_agent)
    bank.seed()
    s = turn.new_session(lang="hi", name="Asha Devi")
    for _ in range(2):
        out = asyncio.run(turn.handle(s["id"], b"audio", "audio/wav", [], "environment", None, None, "hi"))
    assert out["case"] == {"category": "card_unreadable", "status": "escalated", "ticket_id": "TKT-7"}


def test_one_open_ticket_per_problem_even_when_the_case_was_lost():
    bank.seed()
    s = turn.new_session(lang="hi", name="Asha Devi")
    first = asyncio.run(_create_ticket(s))["ticket_id"]
    s["case"] = None  # for example the listener filed a later remark under a new case
    again = asyncio.run(_create_ticket(s))
    assert again == {"ticket_id": first, "note": "a ticket already exists for this problem"}
    assert len(db.list("tickets", "session_id", s["id"])) == 1
    other = asyncio.run(_create_ticket(s, category="cash_not_dispensed"))  # a different problem gets its own ticket
    assert other["ticket_id"] != first
    db.update("tickets", first, {"status": "resolved"})
    assert asyncio.run(_create_ticket(s))["ticket_id"] not in (first, other["ticket_id"])  # closed: a new one is fine


def test_the_small_model_hands_a_ticket_decision_to_the_big_one(monkeypatch):
    bank.seed()
    s = turn.new_session(lang="bn")  # no name yet
    seen = []

    async def fake_generate(model, contents, cfg):
        seen.append(model)
        if model == config.AGENT_MODEL_LITE:  # skips the name question and files the ticket at once
            return _response(("create_ticket", ARGS | {"customer_name": "Not given"}),
                             ("reply_to_user", {"text": "টিকিট তৈরি হয়েছে।", "kind": "resolved"}))
        return _response(("reply_to_user", {"text": "টিকিটে কোন নাম লিখব?", "kind": "ask_open"}))

    monkeypatch.setattr(agent.gemini, "generate", fake_generate)
    result = asyncio.run(agent.run(s, bank.get_customer(), "হ্যাঁ", None, config.AGENT_MODEL_LITE, []))
    assert seen == [config.AGENT_MODEL_LITE, config.AGENT_MODEL_FULL]
    assert (result.text, result.kind, result.model, result.ticket_id) == (
        "টিকিটে কোন নাম লিখব?", "ask_open", config.AGENT_MODEL_FULL, None)
    assert db.list("tickets", "session_id", s["id"]) == []
