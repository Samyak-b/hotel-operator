"""Read-only smoke test: calls only GET endpoints and saves the raw answers.

Run from the project root:  python -m tools.smoke_test
Changes nothing in the hotel.
"""
import json

from hotel import config
from hotel.api import HotelApi, ApiError

api = HotelApi(log_name="smoke")
out = {}
for name, call in [("status", api.status), ("rooms", api.rooms),
                   ("bookings", api.bookings), ("events", lambda: api.events(0))]:
    try:
        out[name] = call()
        print(f"OK   GET /{name}")
    except ApiError as e:
        out[name] = {"_error": e.status, "_body": e.body}
        print(f"FAIL GET /{name}: {e}")
    except Exception as e:  # network trouble
        out[name] = {"_error": repr(e)}
        print(f"FAIL GET /{name}: {e!r}")

path = config.LOG_DIR / "smoke-latest.json"
path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
print(f"\nhotel_time: {api.hotel_time}\nSaved raw answers to {path}")
