"""Shared fake hotel for offline tests (no network, AI off)."""

import io
import contextlib

from hotel import ai
ai.ENABLED = False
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

M.time.sleep = lambda s: None
M.Operator.ROOMS_EVERY = 0


def bk(bid, typ="single", arr="08:30", step=False, comment="", kids=0, guest=None):
    return {"booking_id": bid, "guest": guest or f"Guest {bid}", "room_type": typ, "children": kids,
            "step_free": step, "nights": 1, "status": "booked", "comment": comment, "arrival_time": arr}


class Fake:
    def __init__(self, free, events, dirty=(), end=9 * 60, report=(), fail_reply_times=0, staying=None):
        self.t = 8 * 60
        self.hotel_time = "08:00"
        self.request_count = self.error_count = 0
        self.log_path = "fake"
        self.end = end
        self.op = None
        self.report = list(report)
        self.fail_reply_times = fail_reply_times
        self.rooms_state = {r: {"room": r, "floor": r // 100, "type": M.type_of(r),
                                "occupied_by": None if r in free or r in dirty else f"X{r}",
                                "clean": r not in dirty, "cleaner_inside": False} for r in M.ALL_ROOMS}
        for r, bid in (staying or {}).items():
            self.rooms_state[r]["occupied_by"] = bid
        self.events_list = []
        for i, (at, typ, data) in enumerate(events, 1):
            self.events_list.append({"event_id": i, "type": typ, "occurred_at": at, "data": data})
        self.calls = []

    def log(self, *a, **k):
        pass

    def _tick(self):
        self.request_count += 1
        if self.request_count % 3 == 0:
            self.t += 1
        self.hotel_time = f"{self.t // 60:02d}:{self.t % 60:02d}"
        if self.t >= self.end and self.op:
            self.op.finished = True

    def status(self):
        self._tick(); return {"hotel_time": self.hotel_time}

    def rooms(self):
        self._tick(); return {"hotel_time": self.hotel_time, "rooms": [dict(v) for v in self.rooms_state.values()]}

    def bookings(self):
        self._tick(); return {"hotel_time": self.hotel_time, "bookings": self.report}

    def events(self, after=0):
        self._tick()
        evs = [e for e in self.events_list if e["event_id"] > after and M.minutes(e["occurred_at"]) <= self.t]
        return {"hotel_time": self.hotel_time, "events": evs,
                "next": max([after] + [e["event_id"] for e in evs])}

    def assign(self, bid, room):
        self._tick(); self.calls.append(("assign", bid, room))
        staying = False
        for r in self.rooms_state.values():   # moving out of an old room
            if r["occupied_by"] == bid:
                r["occupied_by"] = None; r["clean"] = False; staying = True
        if staying or bid in getattr(self, "arrived", set()):
            self.rooms_state[room]["occupied_by"] = bid
        return True, {}

    def clean(self, room):
        self._tick(); self.calls.append(("clean", room)); return True, {}

    def repair(self, room):
        self._tick(); self.calls.append(("repair", room)); return True, {}

    def reply(self, mid, text, topics, esc):
        self._tick()
        if self.fail_reply_times > 0:
            self.fail_reply_times -= 1
            self.calls.append(("reply_fail", mid))
            return False, {"status": 503, "transient": True}
        self.calls.append(("reply", mid, tuple(topics), esc, text)); return True, {}


def run(fake):
    op = M.Operator()
    op.pool = _SyncPool()
    op.api = fake
    op.log = fake.log
    op.wait_for_day = lambda: None
    fake.op = op
    with contextlib.redirect_stdout(io.StringIO()) as out:
        op.run()
    return op, fake.calls, out.getvalue()


results = []


def check(name, cond, detail=""):
    results.append((name, cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail}"))


def with_plan(fake, plan, at_min):
    """Apply `plan` once the fake clock reaches at_min (like a notice arriving mid-day)."""
    orig = fake.events

    def events(after=0):
        r = orig(after)
        if fake.t >= at_min and not getattr(fake, "_planned", False) and fake.op:
            fake._planned = True
            fake.op.crisis.apply(plan, "test plan")
        return r
    fake.events = events
    return fake
