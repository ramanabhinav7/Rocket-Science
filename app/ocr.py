"""Screen reader: OCR on 2-4 camera frames of an ATM screen (LLD section 7).

Uses RapidOCR with the PP-OCRv6 small models that ship inside the package,
so nothing is downloaded at runtime.
"""

import io
import re
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageOps
from rapidocr import RapidOCR

MIN_SCORE = 0.55
MAX_CHARS = 400
MIN_ALNUM_FOR_TEXT_OK = 8

_engine = RapidOCR()


@dataclass
class ScreenRead:
    text: str = ""
    lines: list[str] = field(default_factory=list)
    best_index: int = 0
    text_ok: bool = False


def _normalise(line: str) -> str:
    line = re.sub(r"[^\w\s]", " ", line.upper())
    return re.sub(r"\s+", " ", line).strip()


def _read_one(jpeg: bytes) -> list[tuple[float, str]]:
    """Return (top_y, text) for each confident line in one frame."""
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(jpeg))).convert("RGB")
    result = _engine(np.asarray(img))
    if not result.txts:
        return []
    lines = []
    for box, text, score in zip(result.boxes, result.txts, result.scores):
        if score >= MIN_SCORE and len(text.strip()) >= 2:
            lines.append((float(min(p[1] for p in box)), text.strip()))
    return sorted(lines)


def read_screen(frames: list[bytes]) -> ScreenRead:
    seen, lines, best_index, best_chars = set(), [], 0, -1
    for i, jpeg in enumerate(frames):
        frame_lines = _read_one(jpeg)
        chars = sum(len(t) for _, t in frame_lines)
        if chars > best_chars:
            best_index, best_chars = i, chars
        for _, text in frame_lines:
            key = _normalise(text)
            if key and key not in seen:
                seen.add(key)
                lines.append(text)
    text = " | ".join(lines)[:MAX_CHARS]
    alnum = sum(c.isalnum() for c in text)
    return ScreenRead(text=text, lines=lines, best_index=best_index, text_ok=alnum >= MIN_ALNUM_FOR_TEXT_OK)
