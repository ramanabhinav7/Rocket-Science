"""Agent loop with Gemini function calling (LLD section 9)."""

import asyncio
import logging
import unicodedata
from dataclasses import dataclass

from google.genai import types

from . import bank, config, gemini, notify, prompts, tickets
from .store import db

log = logging.getLogger("sahayak.agent")

S = types.Schema


def _fn(name: str, description: str, props: dict, required: list[str]) -> types.FunctionDeclaration:
    return types.FunctionDeclaration(name=name, description=description,
                                     parameters=S(type="OBJECT", properties=props, required=required))


TOOLS = [
    _fn("reply_to_user", "Say this to the customer. It is shown and read aloud. This ends the turn.",
        {"text": S(type="STRING"),
         "kind": S(type="STRING", enum=["ask_yes_no", "ask_open", "instruct", "resolved", "escalated"],
                   description="ask_yes_no for any question the customer can answer with yes or no (the app "
                               "then shows Yes/No buttons); escalated when you created a ticket in this turn; "
                               "resolved when the problem is fixed; instruct when you only give steps.")},
        ["text", "kind"]),
    _fn("create_ticket", "Hand the case to bank staff as a ticket with photos. A follow-up agent then checks it.",
        {"category": S(type="STRING", enum=[c for c in prompts.CATEGORIES if c != "none"]),
         "severity": S(type="STRING", enum=["low", "medium", "high"]),
         "summary_en": S(type="STRING", description="2-3 sentences in English for bank staff"),
         "summary_user": S(type="STRING", description="the same summary in the customer's language"),
         "check_after_hours": S(type="NUMBER", description="hours until the follow-up agent checks with the bank"),
         "customer_name": S(type="STRING", description="the customer's name in English letters, as they said "
                                                       "it. Pass it only when CUSTOMER says the name is not "
                                                       "known yet")},
        ["category", "severity", "summary_en", "summary_user", "check_after_hours"]),
    _fn("request_verification",
        "Open the secure keypad so the customer enters their mPIN to approve bank actions. The AI never sees "
        "digits. Then reply with kind instruct: tell them to type their mPIN on the green keypad now. Do not ask "
        "whether they did it: the app tells you with an event when they finish.",
        {"actions": S(type="ARRAY", items=S(type="OBJECT", properties={
            "action": S(type="STRING", enum=["block_card", "set_pin"]),
            "card_last4": S(type="STRING")}, required=["action", "card_last4"]))},
        ["actions"]),
    _fn("block_card", "Block a card. Works only after keypad verification for block_card on this card.",
        {"card_last4": S(type="STRING")}, ["card_last4"]),
    _fn("start_pin_setup",
        "Open the secure keypad so the customer sets a new PIN. Works only after verification for set_pin on this "
        "card. Then reply with kind instruct: tell them to type a new 4-digit PIN twice on the keypad.",
        {"card_last4": S(type="STRING")}, ["card_last4"]),
]

# Results the model has to act on before it may reply. A reply written in the same response assumed success.
REDO = {"customer_name_needed", "customer_name_in_english", "tool_failed",
        "verification_required", "card_not_found", "no_actions", "card_blocked"}
NOT_SENT = {"error": "not_sent", "note": "a tool call in this step did not succeed: read the results, then reply again"}
# What the model passes when the customer will not say their name, and other words that are not a name.
NO_NAME = {"not given", "not provided", "no name", "unknown", "anonymous", "customer", "user", "none", "na", "n a"}

BANK_TOOLS = {"request_verification": bank.request_verification, "block_card": bank.block_card,
              "start_pin_setup": bank.start_pin_setup}


@dataclass
class AgentResult:
    text: str
    kind: str
    action: dict | None = None
    ticket_id: str | None = None
    model: str = ""  # the model that wrote the reply; it differs from the routed one after a hand-over


def _history(s: dict) -> list[types.Content]:
    contents = []
    for h in s.get("history", [])[-12:]:
        role = "model" if h["role"] == "agent" else "user"
        contents.append(types.Content(role=role, parts=[types.Part(text=h["text"])]))
    return contents


def _user_content(text: str, image: bytes | None) -> types.Content:
    parts = [types.Part(text=text or "(no words)")]
    if image:
        parts.append(types.Part.from_bytes(data=image, mime_type="image/jpeg"))
    return types.Content(role="user", parts=parts)


def _latin(name: str) -> bool:
    """True when every letter is in the Latin script (accents are fine)."""
    return all("LATIN" in unicodedata.name(ch, "") for ch in name if ch.isalpha())


def _open_ticket(s: dict, category: str | None) -> str | None:
    """A ticket this session already has for the same problem and that the bank has not closed."""
    for t in db.list("tickets", "session_id", s["id"]):
        if t.get("category") == category and t.get("status") in ("open", "in_progress", "approved"):
            return t["id"]
    return None


async def _dispatch(call, s: dict, turn: dict) -> dict:
    args = dict(call.args or {})
    try:
        if call.name == "create_ticket":
            existing = (turn["ticket_id"] or (s.get("case") or {}).get("ticket_id")
                        or _open_ticket(s, args.get("category")))  # one ticket per problem, whatever the case says
            if existing:
                return {"ticket_id": existing, "note": "a ticket already exists for this problem"}
            name, declined = "", False
            if not s.get("user_name"):  # the ticket goes in the customer's own name
                name = tickets.clean_name(args.get("customer_name"))
                if not name:
                    turn["need_name"] = True
                    return {"error": "customer_name_needed",
                            "note": "ask what name to put on the ticket, then create it after they answer"}
                if not _latin(name) and not turn.get("asked_english"):
                    turn["asked_english"] = True  # asked once; a second spelling in another script is accepted
                    return {"error": "customer_name_in_english",
                            "note": "write the same name in English letters yourself, for example Ramesh Kumar, "
                                    "and call create_ticket again. Do not ask the customer"}
                declined = name.casefold().strip(" .'-") in NO_NAME
                if declined and s.get("last_agent_kind") != "ask_open":  # "Not given" only after Sahayak asked
                    turn["need_name"] = True
                    return {"error": "customer_name_needed",
                            "note": "ask what name to put on the ticket first, then create it after they answer"}
                s["user_name"] = name
                if not declined:
                    db.update("sessions", s["id"], {"user_name": name})
            try:
                t = tickets.create(s, args, turn["frames"], turn["user_text"])
            finally:
                if declined:  # this ticket only: it is not the customer's name
                    s["user_name"] = None
            turn["ticket_id"] = t["id"]
            if not (turn["action"] and turn["action"]["type"] == "open_pad"):  # a keypad opened in this turn stays
                turn["action"] = {"type": "ticket_created", "ticket_id": t["id"]}
            # Email the bank while the agent writes its reply; run() waits for it before the response.
            turn["pending"].append(asyncio.create_task(_email_bank(t)))
            return {"ticket_id": t["id"]}
        fn = BANK_TOOLS.get(call.name)
        return fn(s, args, turn) if fn else {"error": "unknown_tool"}
    except Exception:
        log.exception("tool %s failed", call.name)
        return {"error": "tool_failed"}


async def _email_bank(t: dict) -> None:
    status = await notify.email_bank_new_ticket(t, bank.get_customer(), tickets.first_evidence(t["id"]))
    if db.get("tickets", t["id"]) is not None:  # not deleted by "Reset demo" while the email went out
        db.update("tickets", t["id"], {"bank_email": status})


def _finish(args: dict, s: dict, turn: dict) -> AgentResult:
    lang = s.get("language", "en")
    text = (args.get("text") or "").strip() or prompts.SAY_AGAIN[lang]
    if turn["ticket_id"] and turn["ticket_id"] not in text:
        text = f"{text} {prompts.TICKET_SUFFIX[lang].format(id=turn['ticket_id'])}"
    return AgentResult(text=text, kind=args.get("kind") or "instruct", action=turn["action"],
                       ticket_id=turn["ticket_id"])


async def run(s: dict, customer: dict, user_text: str, image: bytes | None, model: str,
              frames: list[bytes]) -> AgentResult:
    turn = {"action": None, "ticket_id": None, "user_text": user_text, "frames": frames, "pending": [],
            "need_name": False, "asked_english": False}
    try:
        result = await _loop(s, customer, user_text, image, model, turn)
        if result is None:  # the small model wanted to file a ticket: that decision belongs to the big one
            model = config.AGENT_MODEL_FULL
            result = await _loop(s, customer, user_text, image, model, turn)
        result.model = model
        return result
    finally:  # finish side work inside the request: Cloud Run throttles CPU after the response
        if turn["pending"]:
            await asyncio.gather(*turn["pending"], return_exceptions=True)


async def _loop(s: dict, customer: dict, user_text: str, image: bytes | None, model: str,
                turn: dict) -> AgentResult | None:
    cfg = types.GenerateContentConfig(
        system_instruction=prompts.system_prompt(s, customer),
        tools=[types.Tool(function_declarations=TOOLS)],
        tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode="ANY")),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        thinking_config=types.ThinkingConfig(thinking_level="low"),
        media_resolution=types.MediaResolution.MEDIA_RESOLUTION_MEDIUM if image else None,
    )
    contents = _history(s) + [_user_content(user_text, image)]
    hand_over = model == config.AGENT_MODEL_LITE != config.AGENT_MODEL_FULL
    for step in range(4):
        try:
            resp = await gemini.generate(model, contents, cfg)
        except Exception:
            log.exception("agent call failed")
            break
        cand = resp.candidates[0] if resp.candidates else None
        calls = resp.function_calls or []
        if cand is None or cand.content is None or not calls:
            log.warning("agent returned no function call (finish %s)", getattr(cand, "finish_reason", None))
            break
        if hand_over and step == 0 and any(c.name == "create_ticket" for c in calls):
            return None  # nothing has run yet, so the big model can take the whole turn
        contents.append(cand.content)  # keeps this turn's thought signatures
        reply = next((c for c in calls if c.name == "reply_to_user"), None)
        results, shown = {}, turn["action"]
        for i, c in enumerate(calls):  # every other call runs before the reply is used
            if c.name != "reply_to_user":
                results[i] = await _dispatch(c, s, turn)
        redo = any(r.get("error") in REDO for r in results.values())
        if reply and not redo:
            return _finish(reply.args or {}, s, turn)
        if redo and (turn["action"] or {}).get("purpose") == "verify":
            turn["action"] = shown  # the reply that announced this keypad is discarded; the model can ask again
        contents.append(types.Content(role="user", parts=[
            types.Part.from_function_response(name=c.name, response=results.get(i, NOT_SENT), id=c.id)
            for i, c in enumerate(calls)]))
    # The model gave no usable reply. Say the one thing that is certainly true, in fixed words.
    lang = s.get("language", "en")
    if turn["ticket_id"]:
        text, kind = prompts.TICKET_SUFFIX[lang].format(id=turn["ticket_id"]), "escalated"
    elif turn["need_name"]:
        text, kind = prompts.ASK_NAME[lang], "ask_open"
    else:
        text, kind = prompts.SAY_AGAIN[lang], "ask_open"
    return AgentResult(text=text, kind=kind, action=turn["action"], ticket_id=turn["ticket_id"])
