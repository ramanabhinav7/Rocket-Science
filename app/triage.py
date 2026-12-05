"""First pass on Flash-Lite: transcript, language, category, mood (LLD section 8)."""

import logging
from typing import Literal

from google.genai import types
from pydantic import BaseModel

from . import config, gemini, prompts

log = logging.getLogger("sahayak.triage")

Category = Literal["card_unreadable", "pin_not_set_new_card", "lost_or_stolen_card",
                   "cash_not_dispensed", "scam_risk", "other_atm_issue", "none"]


class Triage(BaseModel):
    transcript: str
    language: Literal["en", "hi", "bn"]
    english_gist: str
    yes_no: Literal["yes", "no", "none"]
    category: Category
    confidence: float
    sentiment: Literal["calm", "worried", "distressed", "angry"]
    spoke_secret: bool
    needs_reasoning: bool

    @classmethod
    def from_tap(cls, tap: str, s: dict) -> "Triage":
        lang = s.get("language", "en")
        case = s.get("case") or {}
        return cls(
            transcript=prompts.YES_NO[lang][0 if tap == "yes" else 1],
            language=lang,
            english_gist=tap,
            yes_no=tap,
            category=case.get("category", "none"),
            confidence=1.0,
            sentiment=s.get("last_sentiment") or "calm",
            spoke_secret=False,
            needs_reasoning=False,
        )


async def run(audio: bytes, mime: str, s: dict, lang_hint: str) -> Triage | None:
    if not audio:
        return None
    cfg = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=Triage,
        max_output_tokens=2048,
        thinking_config=types.ThinkingConfig(thinking_level="minimal"),
    )
    contents = [types.Content(role="user", parts=[
        types.Part.from_bytes(data=audio, mime_type=mime),
        types.Part(text=prompts.triage_prompt(s, lang_hint)),
    ])]
    try:
        resp = await gemini.generate(config.TRIAGE_MODEL, contents, cfg)
        if isinstance(resp.parsed, Triage):
            return resp.parsed
        return Triage.model_validate_json(resp.text or "")
    except Exception:
        log.exception("triage failed")
        return None
