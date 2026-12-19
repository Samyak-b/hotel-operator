"""Careful client for the hotel API ("an old system, so treat it with care").

- Never more than ~4 requests/second across the whole program (limit is 5).
- GETs are retried with backoff on timeouts, 429 and 5xx.
- POSTs are NOT blindly retried (a timed-out POST may have worked); the caller decides.
- Every request and response is written to a JSON Lines log.
"""
import json
import threading
import time
from datetime import datetime

import requests

from . import config


class RateLimiter:
    def __init__(self, per_second: float):
        self.min_gap = 1.0 / per_second
        self.last = 0.0
        self.lock = threading.Lock()

    def wait(self):
        with self.lock:
            now = time.monotonic()
            sleep_for = self.last + self.min_gap - now
            if sleep_for > 0:
                time.sleep(sleep_for)
            self.last = time.monotonic()


class ApiError(Exception):
    def __init__(self, status, body):
        super().__init__(f"HTTP {status}: {body}")
        self.status = status
        self.body = body


class HotelApi:
    def __init__(self, log_name: str = None):
        if not config.HOTEL_API_KEY:
            raise SystemExit("HOTEL_API_KEY is missing from .env")
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {config.HOTEL_API_KEY}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        })
        self.limiter = RateLimiter(4.0)
        self.hotel_time = None
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.log_path = config.LOG_DIR / f"{log_name or 'api'}-{stamp}.jsonl"
        self.request_count = 0
        self.error_count = 0

    # ---------- logging ----------
    def log(self, kind: str, **data):
        entry = {"t": datetime.now().isoformat(timespec="milliseconds"),
                 "hotel_time": self.hotel_time, "kind": kind, **data}
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")

    # ---------- core request ----------
    def _send(self, method: str, path: str, params=None, body=None, timeout=8):
        self.limiter.wait()
        self.request_count += 1
        url = config.BASE_URL + path
        started = time.monotonic()
        try:
            resp = self.session.request(method, url, params=params,
                                        json=body, timeout=timeout)
        except requests.RequestException as e:
            self.error_count += 1
            self.log("http_error", method=method, path=path, params=params,
                     body=body, error=repr(e))
            raise
        ms = int((time.monotonic() - started) * 1000)
        try:
            data = resp.json()
        except ValueError:
            data = {"_raw": resp.text[:2000]}
        if isinstance(data, dict) and data.get("hotel_time"):
            self.hotel_time = data["hotel_time"]
        self.log("http", method=method, path=path, params=params, body=body,
                 status=resp.status_code, ms=ms, response=data)
        if resp.status_code >= 400:
            self.error_count += 1
            raise ApiError(resp.status_code, data)
        return data

    def get(self, path: str, params=None, retries: int = 3):
        delay = 0.5
        for attempt in range(retries + 1):
            try:
                return self._send("GET", path, params=params)
            except ApiError as e:
                retryable = e.status == 429 or e.status >= 500
                if not retryable or attempt == retries:
                    raise
            except requests.RequestException:
                if attempt == retries:
                    raise
            time.sleep(delay)
            delay *= 2

    def post(self, path: str, body: dict):
        """Single attempt. Returns (ok, data_or_error)."""
        try:
            return True, self._send("POST", path, body=body, timeout=10)
        except ApiError as e:
            transient = e.status == 429 or e.status >= 500
            return False, {"status": e.status, "body": e.body, "transient": transient}
        except requests.RequestException as e:
            return False, {"error": repr(e), "uncertain": True, "transient": True}

    # ---------- endpoints ----------
    def status(self):
        return self.get("/status")

    def rooms(self):
        return self.get("/rooms")

    def bookings(self):
        """The booking report is paginated (page/pages). Returns all pages merged."""
        first = self.get("/bookings")
        if not isinstance(first, dict):
            return first
        allb = list(first.get("bookings") or [])
        try:
            pages = int(first.get("pages") or 1)
        except (TypeError, ValueError):
            pages = 1
        for n in range(2, min(pages, 20) + 1):
            page = self.get("/bookings", params={"page": n})
            if isinstance(page, dict) and str(page.get("page")) not in (str(n), "None"):
                self.log("paging_warning", asked=n, got=page.get("page"))
            allb.extend((page or {}).get("bookings") or [])
        merged = dict(first)
        merged["bookings"] = allb
        return merged

    def events(self, after=0):
        return self.get("/events", params={"after": after})

    def assign(self, booking_id, room):
        return self.post("/assign", {"booking_id": booking_id, "room": room})

    def clean(self, room):
        return self.post("/clean", {"room": room})

    def repair(self, room):
        return self.post("/repair", {"room": room})

    def reply(self, message_id, text, topics, escalate):
        return self.post("/reply", {"message_id": message_id, "text": text,
                                    "topics": topics, "escalate": bool(escalate)})
