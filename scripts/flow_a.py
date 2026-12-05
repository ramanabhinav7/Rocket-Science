"""Flow A end to end against a running server: Bengali request, consent, mPIN, block, new PIN, done.

Usage: python scripts/flow_a.py [base_url]   (uses the demo mPIN 2580; sends no email)
"""

import json
import sys
from pathlib import Path

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8080"
CLIP = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "bn_new_card_pin.wav"
c = httpx.Client(base_url=BASE, timeout=90)


def turn(sid: str, **data) -> dict:
    files = [("audio", ("bn.wav", CLIP.read_bytes(), "audio/wav"))] if data.pop("speak", False) else None
    j = c.post("/api/turn", data={"session_id": sid, "camera": "environment", **data}, files=files).json()
    print(f"[{data or 'speak'}] {j['timings_ms'].get('total')} ms {j['route']} {j['reply']['kind']} "
          f"action={json.dumps(j['action'])}\n    {j['reply']['text']}")
    return j


sid = c.post("/api/session", json={"lang_hint": "bn"}).json()["session_id"]
j = turn(sid, speak=True)
for _ in range(2):  # consent may take one or two yes answers
    if j["action"]:
        break
    j = turn(sid, tap="yes")
steps = []
if j["action"] and j["action"]["purpose"] == "verify":
    r = c.post("/bank/pad/verify", json={"session_id": sid, "pad_token": j["action"]["pad_token"], "mpin": "2580"})
    steps.append(("verify", r.json()["ok"]))
    j = turn(sid, event="pad_verified")
if j["action"] and j["action"]["purpose"] == "set_pin":
    r = c.post("/bank/pad/set_pin", json={"session_id": sid, "pad_token": j["action"]["pad_token"],
                                         "pin": "5926", "pin_confirm": "5926"})
    steps.append(("set_pin", r.json()["ok"]))
    j = turn(sid, event="pin_set")
ok = steps == [("verify", True), ("set_pin", True)]
print("FLOW A:", "PASS" if ok else f"INCOMPLETE {steps}")
sys.exit(0 if ok else 1)
