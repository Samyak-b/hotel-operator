"""Offline test: runs the Operator against a tiny fake hotel (no network, AI off).
Checks the main rules: size, step-free, comments, cleaning, replies, notice.
Run:  python -m tools.mock_test
"""
from hotel import ai
ai.ENABLED = False  # deterministic

from hotel import main as M  # noqa: E402

class _Done:
    def __init__(self, fn, *a, **k):
        try:
            self._r, self._e = fn(*a, **k), None
        except Exception as e:  # noqa: BLE001
            self._r, self._e = None, e
    def done(self):
        return True
    def result(self):
        if self._e:
            raise self._e
        return self._r


class _SyncPool:
    def submit(self, fn, *a, **k):
        return _Done(fn, *a, **k)


class FakeApi:
    def __init__(self):
        self.t = 8 * 60
        self.hotel_time = "08:00"
        self.request_count = 0
        self.error_count = 0
        self.log_path = "mock"
        self.rooms_state = {r: {"room": r, "floor": r // 100, "type": M.type_of(r), "occupied_by": None,
                                "clean": True, "cleaner_inside": False} for r in M.ALL_ROOMS}
        for r in M.ALL_ROOMS:
            if r not in (101, 203, 204, 402):
                self.rooms_state[r]["occupied_by"] = f"X{r}"   # hotel mostly full
        self.rooms_state[104]["occupied_by"] = None
        self.rooms_state[104]["clean"] = False                 # dirty, free
        self.events_list = [
            {"event_id": 1, "type": "booking.created", "occurred_at": "08:00",
             "data": {"booking_id": "B1", "guest": "Ann", "room_type": "double", "children": 0,
                      "step_free": False, "nights": 1, "status": "booked", "comment": "",
                      "arrival_time": "08:30"}},
            {"event_id": 2, "type": "booking.created", "occurred_at": "08:00",
             "data": {"booking_id": "B2", "guest": "Bob", "room_type": "single", "children": 0,
                      "step_free": False, "nights": 1, "status": "booked",
                      "comment": "I use a wheelchair", "arrival_time": "08:10"}},
            {"event_id": 3, "type": "guest.arrived", "occurred_at": "08:10", "data": {"booking_id": "B2"}},
            {"event_id": 4, "type": "message.received", "occurred_at": "08:11",
             "data": {"message_id": "M1", "booking_id": "X305",
                      "text": "There is smoke coming from the socket and I want a refund!"}},
            {"event_id": 5, "type": "notice", "occurred_at": "08:12",
             "data": {"text": "Water leak: close room 203 to new guests by 10:00."}},
        ]
        self.calls = []

    def log(self, *a, **k):
        pass

    def _tick(self):
        self.request_count += 1
        if self.request_count % 3 == 0:
            self.t += 1
        if self.t >= 9 * 60 and getattr(self, "op", None):
            self.op.finished = True
        self.hotel_time = f"{self.t // 60:02d}:{self.t % 60:02d}"

    def status(self):
        self._tick(); return {"hotel_time": self.hotel_time, "finished": self.t > 9 * 60}

    def rooms(self):
        self._tick(); return {"hotel_time": self.hotel_time, "rooms": list(self.rooms_state.values())}

    def bookings(self):
        self._tick(); return {"hotel_time": self.hotel_time, "bookings": []}

    def events(self, after=0):
        self._tick()
        evs = [e for e in self.events_list if e["event_id"] > after]
        return {"hotel_time": self.hotel_time, "events": evs, "next": max([after] + [e["event_id"] for e in evs])}

    def assign(self, bid, room):
        self._tick(); self.calls.append(("assign", bid, room))
        return True, {"ok": True}

    def clean(self, room):
        self._tick(); self.calls.append(("clean", room))
        self.rooms_state[room]["cleaner_inside"] = True
        return True, {"ok": True}

    def repair(self, room):
        self._tick(); self.calls.append(("repair", room)); return True, {"ok": True}

    def reply(self, mid, text, topics, escalate):
        self._tick(); self.calls.append(("reply", mid, tuple(topics), escalate, text)); return True, {}


op = M.Operator()
op.pool = _SyncPool()
op.api = FakeApi()
op.api.op = op
op.log = op.api.log
op.wait_for_day = lambda: None
import time as _t  # noqa: E402
M.time.sleep = lambda s: None
op.run()

calls = op.api.calls
print("\nCALLS:")
for c in calls:
    print("  ", c)

assigns = {c[1]: c[2] for c in calls if c[0] == "assign"}
errors = []
if assigns.get("B2") != 101:
    errors.append(f"B2 (wheelchair comment) should get 101, got {assigns.get('B2')}")
if assigns.get("B1") in (None, 203):
    errors.append(f"B1 should get a double, not blocked 203 / nothing: {assigns.get('B1')}")
if assigns.get("B1") and M.type_of(assigns["B1"]) == "single":
    errors.append("B1 got a smaller room")
if ("clean", 104) not in calls:
    errors.append("dirty free room 104 was not cleaned")
rep = [c for c in calls if c[0] == "reply"]
if not rep or "safety" not in rep[0][2] or "refund" not in rep[0][2] or rep[0][3] is not True:
    errors.append(f"reply M1 wrong: {rep}")
if not any(c[0] == "repair" and c[1] == 305 for c in calls):
    errors.append("smoke from socket in 305 should send repair")
print("\nRESULT:", "PASS" if not errors else "FAIL")
for e in errors:
    print("  -", e)
