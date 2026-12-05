"""Smoke test against a running server with real Gemini and the fixture clips (LLD section 14).

Usage: python scripts/smoke.py [base_url] [en|hi|bn]
"""

import json
import re
import sys
from pathlib import Path

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8080"
FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
SCRIPT = {"hi": re.compile(r"[ऀ-ॿ]"), "bn": re.compile(r"[ঀ-৿]"), "en": re.compile(r"[A-Za-z]")}
client = httpx.Client(base_url=BASE, timeout=90)


def turn(sid: str, clip: str | None = None, tap: str | None = None, frames: tuple = (), lang: str | None = None):
    files = [("audio", (clip, (FIXTURES / clip).read_bytes(), "audio/wav"))] if clip else []
    files += [("frames", (f, (FIXTURES / f).read_bytes(), "image/jpeg")) for f in frames]
    data = {"session_id": sid, "camera": "environment"} | ({"tap": tap} if tap else {}) | (
        {"lang_hint": lang} if lang else {})
    r = client.post("/api/turn", data=data, files=files or None)
    j = r.json()
    print(json.dumps({k: j.get(k) for k in ("language", "transcript", "screen_text", "reply", "action", "case",
                                            "customer_name", "route", "timings_ms")}, ensure_ascii=False))
    return j


def scenario(name: str, lang: str, clip: str, frames: tuple, taps: list[str]) -> bool:
    print(f"\n=== {name} ===")
    sid = client.post("/api/session", json={"lang_hint": lang, "name": "Smoke Test"}).json()["session_id"]
    first = turn(sid, clip=clip, frames=frames, lang=lang)
    ok = first.get("language") == lang and bool(SCRIPT[lang].search(first["reply"]["text"]))
    for tap in taps:
        j = turn(sid, tap=tap)
        ok = ok and bool(SCRIPT[lang].search(j["reply"]["text"]))
        if j.get("action"):
            break
    print(f"--> {name}: {'PASS' if ok else 'FAIL'} (language and reply script)")
    return ok


def name_by_voice(lang: str, clip: str, frames: tuple, name_clip: str) -> bool:
    """No name typed on the welcome screen: Sahayak must ask for it, then file the ticket in the name it hears."""
    print(f"\n=== {lang}: name asked by voice ===")
    sid = client.post("/api/session", json={"lang_hint": lang}).json()["session_id"]
    j = turn(sid, clip=clip, frames=frames, lang=lang)
    asked = False
    for _ in range(5):
        if j.get("action"):
            break
        if j["reply"]["kind"] == "ask_open":
            asked, j = True, turn(sid, clip=name_clip)
        else:
            j = turn(sid, tap="yes")
    ok = asked and (j.get("action") or {}).get("type") == "ticket_created" and "Ramesh" in j.get("customer_name", "")
    print(f"--> {lang} name by voice: {'PASS' if ok else 'FAIL'} (name on the ticket: {j.get('customer_name')!r})")
    return ok


ONLY = sys.argv[2] if len(sys.argv) > 2 else ""
SCENARIOS = [
    ("Hindi card unreadable", "hi", "hi_card_unreadable.wav", ("atm_unable_to_read.jpg",), ["yes", "yes", "yes"]),
    ("Bengali new card, old card lost", "bn", "bn_new_card_pin.wav", (), ["yes"]),
    ("English cash not dispensed", "en", "en_cash_not_dispensed.wav", (), ["yes", "yes"]),
]
NAME_BY_VOICE = [
    ("hi", "hi_card_unreadable.wav", ("atm_unable_to_read.jpg",), "hi_my_name.wav"),
    ("bn", "bn_card_unreadable.wav", ("atm_unable_to_read.jpg",), "bn_my_name.wav"),
    ("en", "en_cash_not_dispensed.wav", (), "en_my_name.wav"),
]
results = [scenario(*sc) for sc in SCENARIOS if not ONLY or sc[1] == ONLY]
results += [name_by_voice(*nv) for nv in NAME_BY_VOICE if not ONLY or nv[0] == ONLY]
sys.exit(0 if all(results) else 1)
