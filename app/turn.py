"""/api/turn pipeline (LLD section 6)."""

import asyncio
import io
import logging
import time
import uuid

from PIL import Image, ImageOps

from . import agent, bank, banks, config, masking, prompts, triage
from .store import db, now
from .triage import Triage

log = logging.getLogger("sahayak.turn")

try:
    from . import ocr
except Exception:  # a broken OCR wheel must not take the service down
    ocr = None
    log.exception("OCR disabled")

LANGS = ("en", "hi", "bn")
OWNED = ("language", "camera", "case", "history", "last_screen_text", "bank_name", "last_sentiment",
         "last_agent_text", "last_agent_kind", "updated_at")
FRAMES: dict[str, list[bytes]] = {}  # session id -> best 2 back-camera frames of the latest turn that had any


def _ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


def reencode(jpeg: bytes, max_side: int = 1024, quality: int = 70) -> bytes:
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(jpeg))).convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def new_session(sid: str | None = None, lang: str | None = None, name: str = "") -> dict:
    s = {"id": sid or uuid.uuid4().hex, "customer_id": bank.CUSTOMER_ID, "user_name": name or None,
         "language": lang if lang in LANGS else "en", "camera": "environment", "case": None, "history": [],
         "last_screen_text": "", "bank_name": None, "last_sentiment": None, "last_agent_text": "",
         "last_agent_kind": None, "pad": None, "grant": None, "push_subscription": None,
         "created_at": now(), "updated_at": now()}
    db.set("sessions", s["id"], s)
    return s


def update_case(s: dict, tri: Triage) -> bool:
    """Start a new case when none is open, or when the user clearly raises a different problem.

    A case with a ticket stays open for the same problem, so a later remark cannot lead to a second ticket.
    """
    case = s.get("case")
    if tri.category == "none":
        return False
    is_open = bool(case) and case.get("status") in ("active", "escalated")
    if not is_open or (tri.category != case["category"] and tri.confidence >= 0.7 and tri.yes_no == "none"):
        s["case"] = {"category": tri.category, "status": "active", "started_at": now(), "questions_asked": 0,
                     "ticket_id": None}
        return True
    return False


def route(s: dict, tri: Triage | None, event: str | None, case_started: bool) -> tuple[str, str]:
    case = s.get("case") or {}
    full = (event is not None or case_started
            or (tri is not None and (tri.category in prompts.SAFETY or tri.confidence < 0.6 or tri.needs_reasoning))
            or case.get("questions_asked", 0) >= 2)
    return ("full", config.AGENT_MODEL_FULL) if full else ("lite", config.AGENT_MODEL_LITE)


def _event_text(event: str, s: dict) -> str:
    if event == "pad_verified":
        grant = s.get("grant") or {}
        actions = ", ".join(f"{a['action']} {a['card']}" for a in grant.get("actions", [])) or "nothing"
        return prompts.EVENT_TEXT["pad_verified"].format(actions=actions)
    if event == "pin_set":
        return prompts.EVENT_TEXT["pin_set"].format(card=s.get("last_pin_card", "?"))
    return prompts.EVENT_TEXT["pad_cancelled"]


def _best_two(frames: list[bytes], screen) -> list[bytes]:
    if screen is None or not frames:
        return frames[:2]
    best = screen.best_index
    return [frames[best]] + [f for i, f in enumerate(frames) if i != best][:1]


def _case_json(s: dict) -> dict:
    case = s.get("case") or {}
    return {"category": case.get("category", "none"), "status": case.get("status", "none"),
            "ticket_id": case.get("ticket_id")}


async def handle(sid: str, audio: bytes | None, audio_mime: str, frames: list[bytes], camera: str,
                 tap: str | None, event: str | None, lang_hint: str | None, name: str = "") -> dict:
    t0 = time.perf_counter()
    timings: dict[str, int] = {}
    s = await asyncio.to_thread(db.get, "sessions", sid)
    if not s or "id" not in s:  # gone after "Reset demo", or a stub left by a write that arrived after it
        s = await asyncio.to_thread(new_session, sid, lang_hint, name)
    if lang_hint in LANGS and not s.get("history"):
        s["language"] = lang_hint
    if camera in ("environment", "user"):
        s["camera"] = camera
    frames = [reencode(f) for f in frames[:5] if f]
    mime = (audio_mime or "audio/webm").split(";")[0].strip() or "audio/webm"

    screen, tri, from_audio = None, None, False
    if event in prompts.EVENT_TEXT:
        user_text = _event_text(event, s)
    elif tap in ("yes", "no"):
        tri = Triage.from_tap(tap, s)
        user_text = tri.transcript
    else:
        async def read():
            if ocr is None or not frames or s["camera"] != "environment":
                return None
            start = time.perf_counter()
            result = await asyncio.to_thread(ocr.read_screen, frames)
            timings["ocr"] = _ms(start)
            return result

        async def listen():
            start = time.perf_counter()
            result = await triage.run(audio or b"", mime, s, lang_hint or "")
            timings["triage"] = _ms(start)
            return result

        screen, tri = await asyncio.gather(read(), listen())
        from_audio = True
        if tri is None or not tri.transcript.strip():
            lang = s.get("language", "en")
            timings["total"] = _ms(t0)
            return {"turn_id": uuid.uuid4().hex[:8], "language": lang, "transcript": "",
                    "screen_text": screen.text if screen else "",
                    "reply": {"text": prompts.SAY_AGAIN[lang], "kind": "ask_open", "quick_replies": []},
                    "action": None, "case": _case_json(s), "safety": {"spoke_secret": False},
                    "route": "none", "model": "", "timings_ms": timings}
        user_text = masking.mask_transcript(tri.transcript, tri.spoke_secret)

    screen_bank = None
    if screen and screen.text_ok:
        s["last_screen_text"] = screen.text
        screen_bank = banks.detect(screen.lines)
        if screen_bank:  # Sahayak speaks for the bank named on the ATM screen
            s["bank_name"] = screen_bank
    if frames and s["camera"] == "environment":
        FRAMES[s["id"]] = _best_two(frames, screen)
    if tri and from_audio:
        s["language"], s["last_sentiment"] = tri.language, tri.sentiment
    case_started = update_case(s, tri) if (tri and from_audio) else False
    if case_started and not screen_bank:
        s["bank_name"] = None  # a new problem starts from the screen in front of the camera: no bank named, demo bank
    route_name, model = route(s, tri, event if event in prompts.EVENT_TEXT else None, case_started)
    image = None
    if screen is not None and not screen.text_ok and frames:
        image = frames[screen.best_index]

    start = time.perf_counter()
    customer = await asyncio.to_thread(bank.get_customer)
    result = await agent.run(s, customer, user_text, image, model, FRAMES.get(s["id"], []))
    timings["agent"] = _ms(start)
    if result.model and result.model != model:  # the small model handed a ticket decision to the big one
        route_name, model = "full", result.model

    case = s.get("case")
    if case:
        if result.kind in ("ask_yes_no", "ask_open"):
            case["questions_asked"] = case.get("questions_asked", 0) + 1
        if result.kind == "resolved" and not case.get("ticket_id"):  # a filed case stays open for its ticket
            case["status"] = "resolved"
        if result.ticket_id:
            case["status"], case["ticket_id"] = "escalated", result.ticket_id
    elif result.ticket_id:
        s["case"] = {"category": "other_atm_issue", "status": "escalated", "started_at": now(),
                     "questions_asked": 0, "ticket_id": result.ticket_id}
    lang = s.get("language", "en")
    s["history"] = (s.get("history", []) + [
        {"role": "event" if event else "user", "text": user_text, "lang": lang, "at": now()},
        {"role": "agent", "text": result.text, "lang": lang, "at": now()},
    ])[-20:]
    s["last_agent_text"], s["last_agent_kind"] = result.text, result.kind
    s["updated_at"] = now()
    await asyncio.to_thread(db.update, "sessions", s["id"], {k: s.get(k) for k in OWNED})
    timings["total"] = _ms(t0)
    log.info("turn %s route=%s kind=%s timings=%s", s["id"][:8], route_name, result.kind, timings)
    return {
        "turn_id": uuid.uuid4().hex[:8],
        "language": lang,
        "transcript": "" if event else user_text,
        "screen_text": screen.text if screen else "",
        "reply": {"text": result.text, "kind": result.kind,
                  "quick_replies": prompts.YES_NO[lang] if result.kind == "ask_yes_no" else []},
        "action": result.action,
        "case": _case_json(s),
        "customer_name": s.get("user_name") or "",
        "bank": banks.of(s),
        "screen_bank": screen_bank or "",
        "push_on": bool(s.get("push_subscription")),
        "safety": {"spoke_secret": bool(tri and tri.spoke_secret)},
        "route": route_name,
        "model": model,
        "timings_ms": timings,
    }
