"""Sahayak FastAPI app: routes, static files and startup (LLD sections 2 and 5)."""

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import bank, banks, config, followup, prompts, tickets, tts, turn
from .store import db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("sahayak")
WEB = Path(__file__).resolve().parent.parent / "web"


def _warm_ocr() -> None:
    """Run one OCR pass so the first customer turn does not pay for ONNX start-up."""
    from io import BytesIO

    from PIL import Image, ImageDraw

    img = Image.new("RGB", (640, 360), (10, 40, 120))
    ImageDraw.Draw(img).text((40, 160), "SAHAYAK WARM UP", fill=(255, 255, 255))
    buf = BytesIO()
    img.save(buf, "JPEG")
    turn.ocr.read_screen([buf.getvalue()])


@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(bank.ensure_seeded)
    if turn.ocr is not None:
        await asyncio.to_thread(_warm_ocr)
    log.info("Sahayak ready: store=%s project=%s location=%s ocr=%s push=%s email=%s", config.STORE,
             config.PROJECT, config.LOCATION, turn.ocr is not None, config.PUSH_ENABLED, config.EMAIL_ENABLED)
    yield


app = FastAPI(title="Sahayak", lifespan=lifespan)
app.include_router(bank.router)
app.include_router(tickets.router)


@app.middleware("http")
async def no_cache_for_pages(request: Request, call_next):
    response = await call_next(request)
    if not request.url.path.startswith(("/api", "/bank", "/jobs")):
        response.headers["Cache-Control"] = "no-cache"
    return response


class SessionIn(BaseModel):
    session_id: str | None = None
    lang_hint: str | None = None
    name: str | None = None  # typed on the welcome screen; when empty, Sahayak asks before it files a ticket


@app.post("/api/session")
def session(body: SessionIn) -> dict:
    name = tickets.clean_name(body.name)
    s = db.get("sessions", body.session_id) if body.session_id else None
    if s is None or "id" not in s:
        s = turn.new_session(None, body.lang_hint, name)
    elif name and name != s.get("user_name"):
        db.update("sessions", s["id"], {"user_name": name})
        s["user_name"] = name
    return {"session_id": s["id"], "customer": {"name": s.get("user_name") or "", "bank": banks.of(s)},
            "language": s.get("language", "en"),
            "vapid_public_key": config.VAPID_PUBLIC_KEY if config.PUSH_ENABLED else ""}


@app.post("/api/turn")
async def api_turn(session_id: str = Form(...), audio: UploadFile | None = File(default=None),
                   frames: list[UploadFile] = File(default=[]), camera: str = Form(default="environment"),
                   tap: str | None = Form(default=None), event: str | None = Form(default=None),
                   lang_hint: str | None = Form(default=None), name: str = Form(default="")):
    try:
        audio_bytes = await audio.read() if audio else None
        frame_bytes = [await f.read() for f in frames]
        return await turn.handle(session_id, audio_bytes, audio.content_type if audio else "", frame_bytes,
                                 camera, tap, event, lang_hint, tickets.clean_name(name))
    except Exception:
        log.exception("turn failed")
        lang = lang_hint if lang_hint in prompts.SAY_AGAIN else "en"
        return JSONResponse(status_code=500, content={"error": "turn_failed",
                                                      "message_user": prompts.SAY_AGAIN[lang]})


@app.get("/api/notifications")
def notifications(session_id: str, after: str | None = None) -> list[dict]:
    items = db.list("notifications", "session_id", session_id)
    if after:
        cutoff = datetime.fromisoformat(after.replace("Z", "+00:00"))
        items = [n for n in items if n["created_at"] > cutoff]
    items.sort(key=lambda n: n["created_at"])
    return [{"id": n["id"], "title": n["title"], "text": n["text"], "lang": n["lang"],
             "ticket_id": n["ticket_id"], "created_at": n["created_at"].isoformat()} for n in items]


class SubscribeIn(BaseModel):
    session_id: str
    subscription: dict


@app.post("/api/push/subscribe")
def push_subscribe(body: SubscribeIn) -> dict:
    if "id" not in (db.get("sessions", body.session_id) or {}):  # for example after "Reset demo"
        raise HTTPException(status_code=404, detail="no such session")
    db.update("sessions", body.session_id, {"push_subscription": body.subscription})
    return {"ok": True}


class TtsIn(BaseModel):
    text: str
    lang: str = "en"


@app.post("/api/tts")
async def api_tts(body: TtsIn) -> Response:
    audio = await asyncio.to_thread(tts.synthesize, body.text, body.lang)
    return Response(content=audio, media_type="audio/mpeg")


@app.post("/jobs/followup")
async def job_followup(x_job_token: str = Header(default="")) -> dict:
    if not config.JOB_TOKEN or x_job_token != config.JOB_TOKEN:
        raise HTTPException(status_code=401, detail="bad token")
    return await followup.run()


@app.get("/api/qr.png")
def qr() -> Response:
    """QR code of the app's own address, so the demo page can put the app on a phone."""
    import cv2  # already installed for the OCR engine

    code = cv2.QRCodeEncoder.create().encode(config.BASE_URL + "/")
    code = cv2.copyMakeBorder(code, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=255)
    code = cv2.resize(code, None, fx=8, fy=8, interpolation=cv2.INTER_NEAREST)
    return Response(content=cv2.imencode(".png", code)[1].tobytes(), media_type="image/png")


@app.get("/api/health")
def healthz() -> dict:
    return {"ok": True}


app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
