"""Shared Gemini client on Vertex AI, with one retry on 429 or 5xx (LLD section 8)."""

import asyncio
import logging

from google import genai
from google.genai import errors, types

from . import config

log = logging.getLogger("sahayak.gemini")

client = genai.Client(vertexai=True, project=config.PROJECT, location=config.LOCATION)


async def generate(model: str, contents, cfg: types.GenerateContentConfig):
    for attempt in (0, 1):
        try:
            return await client.aio.models.generate_content(model=model, contents=contents, config=cfg)
        except errors.APIError as e:
            retryable = e.code == 429 or (e.code or 0) >= 500
            log.warning("gemini %s failed (code %s, attempt %d)", model, e.code, attempt)
            if attempt == 0 and retryable:
                await asyncio.sleep(1)
                continue
            raise
