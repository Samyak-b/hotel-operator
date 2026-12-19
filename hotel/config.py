"""Loads settings from the .env file in the project root (no extra packages needed)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = ROOT / "logs"
LOG_DIR.mkdir(exist_ok=True)

BASE_URL = "https://ai-interview.azzurrohotels.com/api/hotel/v1"


def _load_env():
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env()

HOTEL_API_KEY = os.environ.get("HOTEL_API_KEY", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
if "paste_your" in GEMINI_API_KEY:
    GEMINI_API_KEY = ""
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "")
