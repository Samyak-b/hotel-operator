"""Read-only recorder for a practice day. Takes NO actions in the hotel.

Waits until a day is running, then records events, rooms, bookings and status
until the day finishes. Output: logs/record-<time>/ (one JSON file per snapshot
type plus the API log).

Run from the project root:  python -m tools.recorder
"""
import json
import time
from datetime import datetime

from hotel import config
from hotel.api import HotelApi, ApiError

api = HotelApi(log_name="record")
folder = config.LOG_DIR / f"record-{datetime.now():%Y%m%d-%H%M%S}"
folder.mkdir()

print("Waiting for a hotel day to start (click 'Start a practice day')...")
while True:
    try:
        first_status = api.status()
        break
    except ApiError as e:
        if e.status != 409:
            print("Unexpected:", e)
        time.sleep(2)
    except Exception as e:
        print("Network:", e)
        time.sleep(2)

print("Day running. Recording. hotel_time =", api.hotel_time)
events, after = [], 0
rooms_snaps, bookings_snaps, status_snaps = [], [], [first_status]
last_rooms = last_bookings = last_status = 0.0


def save():
    for name, data in [("events", events), ("rooms", rooms_snaps),
                       ("bookings", bookings_snaps), ("status", status_snaps)]:
        (folder / f"{name}.json").write_text(
            json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")


finished = False
while not finished:
    now = time.monotonic()
    try:
        while True:  # page through all new events
            page = api.events(after)
            batch = page.get("events", []) if isinstance(page, dict) else []
            for ev in batch:
                events.append(ev)
                print(f"[{api.hotel_time}] {ev.get('type')}: {json.dumps(ev.get('data'), ensure_ascii=False)[:160]}")
            nxt = page.get("next", after) if isinstance(page, dict) else after
            if nxt is None or nxt == after or len(batch) < 50:
                after = nxt if nxt is not None else after
                break
            after = nxt
        if now - last_rooms > 3:
            rooms_snaps.append(api.rooms()); last_rooms = now
        if now - last_bookings > 20:
            bookings_snaps.append(api.bookings()); last_bookings = now
        if now - last_status > 10:
            st = api.status(); status_snaps.append(st); last_status = now
            text = json.dumps(st).lower()
            if '"finished": true' in text or '"done": true' in text or '"over"' in text:
                finished = True
    except ApiError as e:
        print("API error:", e)
        if e.status == 409:
            finished = True
    except Exception as e:
        print("Error:", repr(e))
    save()
    time.sleep(1)

save()
print("Day over. Saved to", folder, "| requests:", api.request_count, "errors:", api.error_count)
