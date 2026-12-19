"""Thin Gemini wrapper: asks for JSON, short timeout, returns None on any failure
so callers fall back to keyword rules. The hotel never waits on the AI."""
import json
import re
import time

import requests

from . import config

# Measured 2026-12-19: gemini-3.5-flash-lite ~1.7 s per call; gemini-flash-latest timed out (>40 s).
MODEL = config.GEMINI_MODEL or "gemini-3.5-flash-lite"
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
# second model for when the main one answers 503 "high demand" (measured 0.7 s on 2026-12-19)
BACKUP_MODEL = "gemini-flash-lite-latest"
BACKUP_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{BACKUP_MODEL}:generateContent"
ENABLED = bool(config.GEMINI_API_KEY)

_session = requests.Session()


def ask_json(prompt: str, timeout: float = 12.0, log=None):
    """Returns a parsed dict, or None if AI is off, slow, or returns junk."""
    if not ENABLED:
        return None
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }
    deadline = time.monotonic() + timeout
    for attempt in range(3):            # Gemini sometimes answers 503 "high demand" / 429: retry briefly
        started = time.monotonic()
        left = deadline - started
        if left < 1.5:
            return None
        try:
            r = _session.post(BACKUP_URL if attempt == 1 else URL, json=body, timeout=left,
                              headers={"x-goog-api-key": config.GEMINI_API_KEY})
            ms = int((time.monotonic() - started) * 1000)
            if r.status_code != 200:
                if log:
                    log("ai_error", status=r.status_code, body=r.text[:300], ms=ms, attempt=attempt)
                if r.status_code in (429, 500, 502, 503, 504):
                    time.sleep(0.6 * (attempt + 1))
                    continue
                return None
            data = r.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            text = re.sub(r"^```(?:json)?|```$", "", text.strip()).strip()
            result = json.loads(text)
            if log:
                log("ai", ms=ms, prompt=prompt[-400:], result=result, attempt=attempt)
            return result if isinstance(result, dict) else None
        except requests.Timeout as e:
            if log:
                log("ai_error", error=repr(e), ms=int((time.monotonic() - started) * 1000))
            return None
        except Exception as e:  # bad JSON, network blip
            if log:
                log("ai_error", error=repr(e), ms=int((time.monotonic() - started) * 1000), attempt=attempt)
            time.sleep(0.4)
    return None
