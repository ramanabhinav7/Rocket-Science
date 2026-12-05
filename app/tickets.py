"""Tickets, evidence photos, staff console API and demo reset (LLD section 11)."""

import logging
import unicodedata
from datetime import timedelta

from fastapi import APIRouter, Header, HTTPException, Query, Response
from pydantic import BaseModel

from . import bank, banks, config
from .store import db, now

log = logging.getLogger("sahayak.tickets")

MAX_EVIDENCE_BYTES = 350_000
FIRST_TICKET = 1042


def iso(dt):
    return dt.isoformat() if dt else None


def clean_name(value) -> str:
    """A person's name as typed or heard: letters of any script, dots, hyphens and apostrophes; the rest is a space."""
    kept = "".join(ch if ch.isalpha() or unicodedata.category(ch)[0] == "M" or ch in ".'-\u200c\u200d" else " "
                   for ch in str(value or ""))
    name = " ".join(kept.split())[:60].strip()
    return name if any(ch.isalpha() for ch in name) else ""


def interval(t: dict) -> timedelta:
    if config.FOLLOWUP_DEMO_MINUTES:
        return timedelta(minutes=config.FOLLOWUP_DEMO_MINUTES)
    return timedelta(hours=t.get("agent_check_after_hours") or 24)


def create(s: dict, args: dict, frames: list[bytes], user_text: str) -> dict:
    tid = f"TKT-{db.next_counter('tickets', FIRST_TICKET)}"
    case = s.get("case") or {}
    user_lines = [h["text"] for h in s.get("history", []) if h["role"] == "user"] + [user_text]
    t = {
        "id": tid,
        "session_id": s["id"],
        "customer_id": bank.CUSTOMER_ID,
        "customer_name": s.get("user_name") or (bank.get_customer() or {}).get("name", ""),
        "bank_name": banks.of(s),
        "category": args.get("category") or case.get("category") or "other_atm_issue",
        "severity": args.get("severity") or "medium",
        "status": "open",
        "language": s.get("language", "en"),
        "summary_en": args.get("summary_en", ""),
        "summary_user": args.get("summary_user", ""),
        "transcript": [line for line in user_lines if line][-6:],
        "screen_text": s.get("last_screen_text") or "",
        "sentiment": s.get("last_sentiment") or "calm",
        "created_at": now(),
        "updated_at": now(),
        "agent_check_after_hours": float(args.get("check_after_hours") or 24),
        "check_log": [],
        "bank_updates": [],
        "notified_count": 0,
        "evidence_count": 0,
        "bank_email": "pending",
    }
    t["next_check_at"] = now() + interval(t)
    for jpeg in frames[:2]:
        if len(jpeg) > MAX_EVIDENCE_BYTES:
            continue
        try:
            eid = f"{tid}_{t['evidence_count']}"
            db.set("evidence", eid, {"id": eid, "ticket_id": tid, "jpeg": jpeg})
            t["evidence_count"] += 1
        except Exception:
            log.exception("could not store evidence for %s", tid)
    db.set("tickets", tid, t)
    return t


def first_evidence(tid: str) -> bytes | None:
    doc = db.get("evidence", f"{tid}_0")
    return doc["jpeg"] if doc else None


def summary(t: dict) -> dict:
    return {k: t.get(k) for k in ("id", "customer_name", "category", "severity", "status", "sentiment", "language",
                                  "summary_en")} | {
        "created_at": iso(t.get("created_at")), "next_check_at": iso(t.get("next_check_at"))}


def full(t: dict) -> dict:
    customer = bank.get_customer() or {}
    out = {k: v for k, v in t.items() if k not in ("created_at", "updated_at", "next_check_at",
                                                     "check_log", "bank_updates")}
    out.update({
        "created_at": iso(t.get("created_at")),
        "updated_at": iso(t.get("updated_at")),
        "next_check_at": iso(t.get("next_check_at")),
        "check_log": [{"at": iso(c["at"]), "result": c["result"]} for c in t.get("check_log", [])],
        "bank_updates": [{**u, "at": iso(u["at"])} for u in t.get("bank_updates", [])],
        "demo_override_minutes": config.FOLLOWUP_DEMO_MINUTES,
        "customer": {"name": t.get("customer_name") or customer.get("name"), "bank": banks.of(t)},
    })
    return out


# ---- staff console API ----

router = APIRouter(prefix="/api/console")


def _auth(key: str) -> None:
    if not config.CONSOLE_KEY or key != config.CONSOLE_KEY:
        raise HTTPException(status_code=401, detail="wrong console key")


def _ticket_or_404(tid: str) -> dict:
    t = db.get("tickets", tid)
    if not t or "created_at" not in t:  # missing, or a stub left by a write that arrived after "Reset demo"
        raise HTTPException(status_code=404, detail="no such ticket")
    return t


@router.get("/tickets")
def list_tickets(x_console_key: str = Header(default="")) -> list[dict]:
    _auth(x_console_key)
    real = [t for t in db.list("tickets") if "created_at" in t]
    return [summary(t) for t in sorted(real, key=lambda t: t["created_at"], reverse=True)]


@router.get("/tickets/{tid}")
def get_ticket(tid: str, x_console_key: str = Header(default="")) -> dict:
    _auth(x_console_key)
    return full(_ticket_or_404(tid))


@router.get("/evidence/{tid}/{n}")
def evidence(tid: str, n: int, key: str = Query(default="")) -> Response:
    _auth(key)
    doc = db.get("evidence", f"{tid}_{n}")
    if not doc:
        raise HTTPException(status_code=404, detail="no such photo")
    return Response(content=doc["jpeg"], media_type="image/jpeg")


class UpdateIn(BaseModel):
    status: str
    note_en: str = ""


@router.post("/tickets/{tid}/update")
def update_ticket(tid: str, body: UpdateIn, x_console_key: str = Header(default="")) -> dict:
    _auth(x_console_key)
    if body.status not in ("in_progress", "approved", "resolved", "rejected"):
        raise HTTPException(status_code=400, detail="bad status")
    t = _ticket_or_404(tid)
    t["bank_updates"].append({"at": now(), "source": "console", "status": body.status,
                              "text_en": body.note_en.strip() or body.status.replace("_", " ")})
    db.update("tickets", tid, {"bank_updates": t["bank_updates"], "status": body.status,
                               "next_check_at": now(), "updated_at": now()})
    return full(db.get("tickets", tid))


@router.post("/followup-now")
async def followup_now(x_console_key: str = Header(default="")) -> dict:
    _auth(x_console_key)
    from . import followup
    return await followup.run()


@router.post("/reset")
def reset(x_console_key: str = Header(default="")) -> dict:
    _auth(x_console_key)
    for coll in ("tickets", "evidence", "notifications", "sessions"):
        for doc in db.list(coll):
            db.delete(coll, doc["id"])
    db.set("counters", "tickets", {"next": FIRST_TICKET})
    bank.seed()
    from . import turn
    turn.FRAMES.clear()
    return {"ok": True}
