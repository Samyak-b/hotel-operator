"""The hotel operator: observe -> update memory -> decide -> act, about once a second.

Run from the project root:   python -m hotel.main
Start the day on the CBIT page first (or start this first; it waits for the day).
Live overrides: edit control.json while it runs (see README).
"""
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from . import ai, config
from .api import HotelApi, ApiError
from .crisis import Crisis
from .understand import understand_comment, understand_message, understand_notice
from .util import (TYPE_RANK, as_list, floor_of, fmt, minutes, norm_type, room_no,
                   truthy, type_of)

ALL_ROOMS = [f * 100 + p for f in range(1, 5) for p in range(1, 6)]
CONTROL = config.ROOT / "control.json"
DEFAULT_CONTROL = {"apply_plan": None, "blocked_rooms": [], "blocked_floors": [], "cleaners": None,
                   "repair_available": None, "pause_assign": False, "pause_clean": False,
                   "pause_repair": False, "pause_reply": False}

ARRIVED = "arrived"
GONE = {"cancelled", "checked_out", "left", "no_show", "departed", "canceled", "gone", "walked_out"}
WAIT_FOR_ROOM = 20   # hotel minutes an arrived guest may wait for a room that fits their wish
GIVE_UP_AFTER = 35   # hotel minutes: a guest without a room leaves after 30


class Operator:
    ROOMS_EVERY = 1.2      # real seconds between /rooms reads (tests set 0)

    def __init__(self):
        self.api = HotelApi(log_name="run")
        self.log = self.api.log
        self.pool = ThreadPoolExecutor(max_workers=6)
        self.now = None                      # hotel minutes since midnight
        self.after = 0
        self.seen_events = set()
        self.bookings = {}                   # id -> dict
        self.rooms = {}                      # room -> dict from /rooms
        self.dirty_since = {}                # room -> minute it became dirty
        self.clean_sent = {}                 # room -> real time we sent a cleaner
        self.clean_backoff = {}              # room -> hotel minute before which we don't retry
        self.repair_busy_until = None        # hotel minute
        self.repair_room = None
        self.repair_queue = {}               # room -> {"deadline", "safety", "since"}
        self.repaired_recently = {}          # room -> minute
        self.messages = {}                   # id -> {"booking_id","text","at","future","done"}
        self.comment_jobs = {}               # booking id -> future
        self.needs = {}                      # booking id -> parsed comment needs
        self.notices = []                    # [{"text","at","future","plan","done"}]
        self.blocked_rooms = set()
        self.block_until = {}                # room -> minute it unblocks (notice "until HH:MM")
        self.reserved = {}                   # room -> booking id or guest name it's held for (notice)
        self.last_urgent_bookings = 0.0      # real time of last on-demand /bookings refresh
        self.blocked_floors = set()
        self.cleaners = 2
        self.repair_available = True
        self.control = dict(DEFAULT_CONTROL)
        self.crisis = Crisis(self)
        self._scarce_cache = None
        self.applied_plans = set()
        self.last = {"rooms": 0, "bookings": 0, "status": 0, "print": 0, "control": 0}
        self.stats = {"assigned": 0, "moves": 0, "cleans": 0, "repairs": 0, "replies": 0,
                      "reply_fail": 0, "assign_fail": 0, "events": 0}
        self.finished = False
        if not CONTROL.exists():
            CONTROL.write_text(json.dumps(DEFAULT_CONTROL, indent=2), encoding="utf-8")

    # ================================================================ helpers
    def say(self, msg):
        line = f"[{fmt(self.now)}] {msg}"
        print(line, flush=True)
        self.log("say", msg=msg)

    def tick_time(self):
        m = minutes(self.api.hotel_time)
        if m is not None:
            self.now = m

    def booking(self, bid):
        bid = str(bid)
        if bid not in self.bookings:
            self.bookings[bid] = {"booking_id": bid}
        return self.bookings[bid]

    def merge_booking(self, data: dict, overwrite=True):
        bid = data.get("booking_id") or data.get("id")
        if bid is None:
            return None
        b = self.booking(bid)
        for k, v in data.items():
            if overwrite or b.get(k) in (None, ""):
                b[k] = v
        if b.get("comment") and str(bid) not in self.comment_jobs:
            self.comment_jobs[str(bid)] = self.pool.submit(understand_comment, dict(b), self.log)
        return b

    def needs_of(self, b):
        bid = str(b["booking_id"])
        if bid in self.needs:
            return self.needs[bid]
        fut = self.comment_jobs.get(bid)
        if fut and fut.done():
            try:
                self.needs[bid] = fut.result()
            except Exception as e:
                self.log("comment_error", error=repr(e))
                from .understand import comment_rules
                self.needs[bid] = comment_rules(b.get("comment"))
            self.log("comment_needs", booking=bid, comment=b.get("comment"), needs=self.needs[bid])
            if any(v for k, v in self.needs[bid].items() if k != "notes"):
                self.say(f"comment {bid}: {b.get('comment')!r} -> {self.needs[bid]}")
            return self.needs[bid]
        if fut:  # not ready yet: use rules for now (don't cache)
            from .understand import comment_rules
            return comment_rules(b.get("comment"))
        return {}

    # ================================================================ observe
    def poll_events(self):
        for _ in range(20):
            page = self.api.events(self.after)
            batch = as_list(page, "events", "items", "data")
            for ev in batch:
                eid = ev.get("event_id")
                if eid in self.seen_events:
                    continue
                self.seen_events.add(eid)
                self.stats["events"] += 1
                try:
                    self.handle_event(ev)
                except Exception as e:
                    self.log("event_error", event=ev, error=repr(e))
                    self.say(f"!! could not handle event {ev}: {e!r}")
            nxt = page.get("next") if isinstance(page, dict) else None
            if nxt is not None:
                self.after = nxt
            elif batch:
                self.after = max(self.after, max(int(e.get("event_id", 0)) for e in batch))
            if len(batch) < 50:
                break
        self.tick_time()

    def handle_event(self, ev):
        typ = ev.get("type")
        data = ev.get("data") or {}
        at = minutes(ev.get("occurred_at")) or self.now
        self.log("event", event=ev)
        if typ == "booking.created":
            b = self.merge_booking(data if isinstance(data, dict) else {})
            if b:
                self.say(f"new booking {b['booking_id']}: {b.get('room_type')} "
                         f"step_free={b.get('step_free')} arr={b.get('arrival_time')} "
                         f"comment={b.get('comment')!r}")
        elif typ == "booking.changed":
            bid = data.get("booking_id")
            changes = data.get("changes") or data.get("changed") or {
                k: v for k, v in data.items() if k != "booking_id"}
            if isinstance(changes, dict):
                b = self.booking(bid)
                b.update(changes)
                if "comment" in changes:
                    self.needs.pop(str(bid), None)
                    self.comment_jobs[str(bid)] = self.pool.submit(understand_comment, dict(b), self.log)
                # a planned (not yet arrived) room may no longer suit
                if b.get("_planned_room") and not b.get("_roomed") and \
                        not self.room_suits(b, b["_planned_room"], ignore_state=True):
                    b["_planned_room"] = None
                    b["_confirmed"] = None
                # a staying guest whose room now breaks a hard rule: that's a good reason to move
                cur = self.room_of_guest(bid)
                if cur and not self.room_suits(b, cur, ignore_state=True, check_block=False):
                    new = self.best_room(b)
                    if new:
                        self.do_assign(b, new, f"booking change: room {cur} no longer suitable", move=True)
            self.say(f"booking {bid} changed: {changes}")
        elif typ == "booking.cancelled":
            b = self.booking(data.get("booking_id"))
            b["status"] = "cancelled"
            b["_planned_room"] = None
            self.say(f"booking {b['booking_id']} cancelled")
        elif typ == "guest.arrived":
            b = self.booking(data.get("booking_id"))
            already_in = self.room_of_guest(b["booking_id"])
            if b.get("status") == ARRIVED and (b.get("_roomed") or already_in):
                self.say(f"(duplicate arrival for {b['booking_id']} ignored)")
                return
            b["status"] = ARRIVED
            b["_arrived_at"] = at
            b["_roomed"] = bool(already_in)
            if not b.get("room_type"):
                self.urgent_bookings_refresh()     # G1: we don't know this guest yet
            self.say(f"ARRIVED {b['booking_id']} ({b.get('room_type')}, step_free={b.get('step_free')})")
            self.assign_arrivals()     # react in the same loop
        elif typ == "guest.checked_out":
            b = self.booking(data.get("booking_id"))
            b["status"] = "checked_out"
            r = room_no(data.get("room") or b.get("room"))
            if r:
                self.dirty_since.setdefault(r, at)
                if r in self.rooms:
                    self.rooms[r]["clean"] = False
                    self.rooms[r]["occupied_by"] = None
            self.say(f"checked out {b['booking_id']} from {r}")
        elif typ == "message.received":
            mid = data.get("message_id")
            bid = data.get("booking_id")
            b = self.bookings.get(str(bid), {})
            room = room_no(b.get("room")) or self.room_of_guest(bid)
            m = {"message_id": mid, "booking_id": bid, "text": data.get("text", ""), "at": at,
                 "room": room, "done": False}
            m["future"] = self.pool.submit(understand_message, m["text"], room, self.log)
            self.messages[mid] = m
            self.say(f"MESSAGE {mid} from {bid} (room {room}): {m['text']!r}")
        elif typ == "cleaning.finished":
            r = room_no(data.get("room"))
            self.dirty_since.pop(r, None)
            self.clean_sent.pop(r, None)
            if r in self.rooms:
                self.rooms[r]["clean"] = True
                self.rooms[r]["cleaner_inside"] = False
            self.say(f"cleaned {r}")
        elif typ == "repair.finished":
            r = room_no(data.get("room"))
            self.repair_busy_until = None
            self.repair_room = None
            self.repair_queue.pop(r, None)
            self.repaired_recently[r] = self.now
            self.say(f"repaired {r}")
        elif typ == "notice":
            text = data.get("text") if isinstance(data, dict) else str(data)
            self.on_notice(text)
        else:
            self.say(f"(unknown event type {typ}: {data})")
            if isinstance(data, dict) and data.get("booking_id") and typ and \
                    any(w in typ for w in ("left", "gave_up", "walked", "no_show", "departed")):
                b = self.booking(data["booking_id"])
                b["status"] = "left"
                b["_planned_room"] = None

    def refresh_rooms(self):
        data = self.api.rooms()
        self.tick_time()
        for r in as_list(data, "rooms"):
            n = room_no(r.get("room"))
            if n is None:
                continue
            r["room"] = n
            r["clean"] = truthy(r.get("clean"))
            r["cleaner_inside"] = truthy(r.get("cleaner_inside"))
            occ = r.get("occupied_by")
            r["occupied_by"] = occ if occ not in ("", None, False, "null") else None
            self.rooms[n] = r
            if not r["clean"] and not r["occupied_by"] and n not in self.dirty_since:
                self.dirty_since[n] = self.now if self.now is not None else 6 * 60
            if r["clean"]:
                self.dirty_since.pop(n, None)
            if r["cleaner_inside"] or r["clean"]:
                self.clean_sent.pop(n, None)
        # bookings occupying rooms
        for n, r in self.rooms.items():
            if r["occupied_by"]:
                b = self.bookings.get(str(r["occupied_by"]))
                if b:
                    b["_roomed"] = True
                    b["room"] = n

    def refresh_bookings(self):
        data = self.api.bookings()
        self.tick_time()
        for b in as_list(data, "bookings"):
            self.merge_booking(b, overwrite=False)
            # status and room from the report are useful for bookings we haven't heard about by event
            known = self.bookings[str(b.get("booking_id"))]
            if known.get("status") in (None, "") and b.get("status"):
                known["status"] = b["status"]

    def urgent_bookings_refresh(self):
        """A guest arrived whom we know nothing about: re-read the report (max every 5 s)."""
        if time.monotonic() - self.last_urgent_bookings < 5:
            return
        self.last_urgent_bookings = time.monotonic()
        try:
            self.refresh_bookings()
        except Exception as e:
            self.log("urgent_bookings_error", error=repr(e))

    def room_of_guest(self, bid):
        for n, r in self.rooms.items():
            if str(r.get("occupied_by")) == str(bid):
                return n
        return None

    # ================================================================ rules about rooms
    def blocked(self, room):
        until = self.block_until.get(room)
        if until is not None and self.now is not None and self.now >= until:
            self.blocked_rooms.discard(room)
            self.block_until.pop(room, None)
        return (room in self.blocked_rooms or floor_of(room) in self.blocked_floors
                or room in set(self.control.get("blocked_rooms") or [])
                or floor_of(room) in set(self.control.get("blocked_floors") or []))

    def broken(self, room):
        return room in self.repair_queue or room == self.repair_room

    def room_suits(self, b, room, ignore_state=False, check_block=True, relax=False):
        """Hard rules: size, step-free, comment requirements, not blocked; + free/clean if not ignore_state.
        relax=True drops the comment's floor wishes (only used when nothing else fits)."""
        # unknown booking (never seen): any size passes here; room_score then prefers the biggest
        want = norm_type(b.get("room_type")) or "single"
        need = self.needs_of(b)
        min_type = norm_type(need.get("min_type")) or want
        if TYPE_RANK[min_type] < TYPE_RANK[want]:
            min_type = want
        if TYPE_RANK[self.crisis.rtype(room)] < TYPE_RANK[min_type]:
            return False
        if check_block and not self.crisis.allows(b, room):
            return False
        if truthy(b.get("step_free")) and floor_of(room) != 1:
            return False
        fr = need.get("floor_required")
        if fr and floor_of(room) != fr:
            return False
        if not relax:
            if floor_of(room) in (need.get("avoid_floors") or []):
                return False
            try:
                if need.get("min_floor") and floor_of(room) < int(need["min_floor"]):
                    return False
                if need.get("max_floor") and floor_of(room) > int(need["max_floor"]):
                    return False
            except (TypeError, ValueError):
                pass
        if check_block and self.blocked(room):
            return False
        held_for = self.reserved.get(room)
        if check_block and held_for and str(held_for) not in (str(b["booking_id"]), str(b.get("guest"))):
            return False
        if ignore_state:
            return True
        r = self.rooms.get(room)
        if not r:
            return False
        mine = r["occupied_by"] is not None and str(r["occupied_by"]) == str(b["booking_id"])
        return ((r["clean"] or mine) and (not r["occupied_by"] or mine) and not r["cleaner_inside"]
                and not self.broken(room))

    def room_score(self, b, room):
        """Lower is better: smallest fitting type, keep floor 1 for those who need it, follow preferences."""
        need = self.needs_of(b)
        want = norm_type(need.get("min_type")) or norm_type(b.get("room_type")) or "single"
        s = (TYPE_RANK[self.crisis.rtype(room)] - TYPE_RANK[want]) * 10
        needs_floor1 = truthy(b.get("step_free")) or need.get("floor_required") == 1
        if floor_of(room) == 1 and not needs_floor1:
            s += 6
        pref = need.get("floor_preference")
        if pref == "high":
            s += (4 - floor_of(room)) * 2
        elif pref == "low":
            s += (floor_of(room) - 1) * 2
        if need.get("specific_room") == room:
            s -= 50
        if room in self.repaired_recently:
            s += 1
        if not b.get("room_type"):
            s -= TYPE_RANK[type_of(room)] * 20   # unknown size: biggest room is safest
            if floor_of(room) != 1:
                s += 5      # floor 1 also covers a possible step-free need
        # G6: children -> prefer a bigger room (soft; brief doesn't make it a hard rule)
        try:
            kids = int(b.get("children") or 0)
        except (TypeError, ValueError):
            kids = 0
        if kids >= 1 and type_of(room) == "single":
            s += 8
        if kids >= 2 and type_of(room) != "family":
            s += 4
        # G5: keep scarce rooms for guests who will need them soon
        if floor_of(room) == 1 and not needs_floor1 and self.upcoming_need("floor1"):
            s += 15
        if type_of(room) == "family" and want != "family" and self.upcoming_need("family"):
            s += 15
        # J6: don't take the only rooms a later guest strictly needs
        s += self.scarcity_penalty(b, room)
        # J8: when a wish must be relaxed, stay as close to it as possible
        try:
            mx, mn = need.get("max_floor"), need.get("min_floor")
            if mx and floor_of(room) > int(mx):
                s += (floor_of(room) - int(mx)) * 6
            if mn and floor_of(room) < int(mn):
                s += (int(mn) - floor_of(room)) * 6
        except (TypeError, ValueError):
            pass
        if floor_of(room) in (need.get("avoid_floors") or []):
            s += 6
        # G7: an earlier assign of this room may have worked (uncertain reply) - stick with it
        if b.get("_last_try") == room:
            s -= 100
        # G9: wants to be near another guest
        near = need.get("near_guest")
        if near:
            for other in self.bookings.values():
                if str(near).lower() in str(other.get("guest", "")).lower() and other is not b:
                    oroom = self.room_of_guest(other["booking_id"]) or other.get("_planned_room")
                    if oroom:
                        s -= 8 if floor_of(oroom) == floor_of(room) else 0
                        s -= 4 if abs(oroom - room) == 1 and floor_of(oroom) == floor_of(room) else 0
        return s

    def scarce_rooms(self):
        """room -> list of (booking, n) for guests arriving in the next 6 h (or waiting) who have
        only n (<=3) acceptable rooms in the whole hotel. Cached for half a second."""
        now_t = time.monotonic()
        if self._scarce_cache and now_t - self._scarce_cache[0] < 0.5:
            return self._scarce_cache[1]
        out = {}
        if self.now is not None:
            for g in self.bookings.values():
                if g.get("status") in GONE or g.get("_roomed") or g.get("_planned_room"):
                    continue
                arr = minutes(g.get("arrival_time"))
                if g.get("status") != ARRIVED and (arr is None or not (self.now - 30 <= arr <= self.now + 360)):
                    continue
                ok = [r for r in ALL_ROOMS if self.room_suits(g, r, ignore_state=True, check_block=False)]
                if 0 < len(ok) <= 3:
                    for r in ok:
                        out.setdefault(r, []).append((str(g["booking_id"]), len(ok)))
        self._scarce_cache = (now_t, out)
        return out

    def scarcity_penalty(self, b, room):
        pen = 0
        for gid, n in self.scarce_rooms().get(room, []):
            if gid != str(b["booking_id"]):
                pen += 40 // n
        return pen

    def ready_soon(self, b):
        """J7: an acceptable room (strict wishes) that will be usable within the wait budget."""
        if self.now is None:
            return None
        arrived = b.get("_arrived_at") if b.get("_arrived_at") is not None else self.now
        budget_end = arrived + WAIT_FOR_ROOM
        held = self.held_rooms(except_bid=b["booking_id"])
        for r in ALL_ROOMS:
            if r in held or not self.room_suits(b, r, ignore_state=True, check_block=False):
                continue
            info = self.rooms.get(r) or {}
            occ = info.get("occupied_by")
            if (occ and str(occ) != str(b["booking_id"])) or self.broken(r):
                continue
            # when does the notice stop blocking it?
            free_at = self.now
            if self.blocked(r):
                until = self.block_until.get(r)
                if until is None:
                    continue
                free_at = max(free_at, until)
            e = self.crisis.empty.get(r)
            if e and e[0] <= self.now < e[1]:
                free_at = max(free_at, e[1])
            if not self.crisis.allows(b, r) and not e:
                continue
            held_for = self.reserved.get(r)
            if held_for and str(held_for) not in (str(b["booking_id"]), str(b.get("guest"))):
                continue
            if not info.get("clean"):
                if not (info.get("cleaner_inside") or r in self.clean_sent):
                    continue
                free_at = max(free_at, self.now + 30)
            if free_at <= budget_end:
                return r, free_at
        return None

    def upcoming_need(self, kind):
        """Is a guest who needs floor 1 / a family room arriving in the next 4 h without a plan?"""
        if self.now is None:
            return False
        for b in self.bookings.values():
            if b.get("status") in GONE or b.get("_roomed") or b.get("_planned_room"):
                continue
            arr = minutes(b.get("arrival_time"))
            if b.get("status") != ARRIVED and (arr is None or not (self.now - 30 <= arr <= self.now + 240)):
                continue
            need = self.needs_of(b)
            if kind == "floor1" and (truthy(b.get("step_free")) or need.get("floor_required") == 1):
                return True
            if kind == "family" and ((norm_type(b.get("room_type")) == "family")
                                     or norm_type(need.get("min_type")) == "family"):
                return True
        return False

    def held_rooms(self, except_bid=None):
        return {b["_planned_room"] for bid, b in self.bookings.items()
                if b.get("_planned_room") and bid != str(except_bid)
                and b.get("status") not in GONE and not b.get("_roomed")}

    def best_room(self, b, allow_steal=False):
        held = self.held_rooms(except_bid=b["booking_id"])
        options = [r for r in ALL_ROOMS if r not in held and self.room_suits(b, r)]
        if options:
            return min(options, key=lambda r: self.room_score(b, r))
        if allow_steal:
            soon = self.ready_soon(b)
            if soon:
                if b.get("_waiting_for") != soon[0]:
                    b["_waiting_for"] = soon[0]
                    self.say(f"{b['booking_id']} waits for room {soon[0]} (fits their wish, ready ~{fmt(soon[1])})")
                return None
            stealable = [r for r in held if self.room_suits(b, r)]
            if stealable:
                return self._steal(b, stealable)
        if allow_steal:   # guest is at the desk: a room off their floor wish beats no room
            options = [r for r in ALL_ROOMS if r not in held and self.room_suits(b, r, relax=True)]
            if options:
                room = min(options, key=lambda r: self.room_score(b, r))
                self.say(f"(floor wish relaxed for {b['booking_id']}: nothing on requested floors)")
                return room
        if not allow_steal:
            return None
        return None

    def _steal(self, b, stealable):
        # G4: a guest standing at the desk beats a guest arriving later
        room = min(stealable, key=lambda r: self.room_score(b, r))
        for other in self.bookings.values():
            if other.get("_planned_room") == room and other is not b and not other.get("_roomed"):
                other["_planned_room"] = None
                other["_confirmed"] = None
                self.say(f"room {room} taken from future guest {other['booking_id']} for waiting {b['booking_id']}")
        return room

    # ================================================================ decide + act
    def do_assign(self, b, room, reason, move=False):
        ok, resp = self.api.assign(b["booking_id"], room)
        self.log("decision", action="assign", booking=b["booking_id"], room=room, reason=reason,
                 ok=ok, resp=resp)
        if ok:
            b["_planned_room"] = room
            b["_confirmed"] = room
            b["room"] = room
            self.stats["moves" if move else "assigned"] += 1
            self.say(f"{'MOVE' if move else 'ASSIGN'} {b['booking_id']} -> {room} ({reason})")
            if b.get("status") == ARRIVED or move:
                b["_roomed"] = True
                # keep our memory in step right away (the next /rooms read may be a second away)
                for info in self.rooms.values():
                    if str(info.get("occupied_by")) == str(b["booking_id"]) and info["room"] != room:
                        info["occupied_by"] = None
                        info["clean"] = False
                        self.dirty_since.setdefault(info["room"], self.now or 0)
                if room in self.rooms:
                    self.rooms[room]["occupied_by"] = b["booking_id"]
            b["_moved_at"] = self.now
        else:
            self.stats["assign_fail"] += 1
            b["_last_try"] = room   # if it actually worked, retrying the same room is harmless
            self.say(f"!! assign {b['booking_id']} -> {room} failed: {resp}")
        return ok

    def assign_arrivals(self):
        if self.control.get("pause_assign"):
            return
        waiting = []
        for b in self.bookings.values():
            if b.get("status") != ARRIVED or b.get("_roomed"):
                continue
            if self.room_of_guest(b["booking_id"]):
                b["_roomed"] = True
                continue
            if self.now is not None and b.get("_arrived_at") is not None and \
                    self.now - b["_arrived_at"] > GIVE_UP_AFTER:
                b["status"] = "left"          # G8: they've walked out; don't fill a room with nobody
                self.say(f"!! {b['booking_id']} waited too long and left")
                continue
            waiting.append(b)
        # hardest to place first: step-free, bigger rooms, longest waiting
        waiting.sort(key=lambda b: (not truthy(b.get("step_free")),
                                    -TYPE_RANK.get(norm_type(b.get("room_type")) or "single", 1),
                                    b.get("_arrived_at") or 0))
        for b in waiting:
            planned = b.get("_planned_room")
            if planned and self.room_suits(b, planned):
                # pre-assigned room is ready. The system should check them in by itself;
                # if /rooms doesn't show them inside after ~4 hotel minutes, assign again.
                waited = (self.now or 0) - (b.get("_arrived_at") or self.now or 0)
                if b.get("_confirmed") != planned or (waited >= 4 and not b.get("_reconfirmed")):
                    if self.do_assign(b, planned, "arrived: confirm planned room"):
                        b["_reconfirmed"] = True
                continue
            room = self.best_room(b, allow_steal=True)
            if room:
                self.do_assign(b, room, "arrived")
            else:
                if not b.get("_warned"):
                    self.say(f"!! no suitable clean room for arrived {b['booking_id']} "
                             f"({b.get('room_type')}, step_free={b.get('step_free')}) - cleaning priority")
                    b["_warned"] = True

    def plan_upcoming(self):
        """Pre-assign rooms to guests arriving within ~2 hotel hours, if a ready room exists."""
        if self.control.get("pause_assign") or self.now is None:
            return
        upcoming = []
        for b in self.bookings.values():
            if b.get("status") in GONE or b.get("status") == ARRIVED or b.get("_roomed"):
                continue
            arr = minutes(b.get("arrival_time"))
            window = 240 if b.get("_early") else 120
            if arr is None or arr - self.now > window or arr < self.now - 60:
                continue
            if b.get("checkout_due") and not b.get("arrival_time"):
                continue
            upcoming.append((arr, b))
        upcoming.sort(key=lambda x: x[0])
        for arr, b in upcoming:
            planned = b.get("_planned_room")
            if planned and self.room_suits(b, planned):
                continue
            room = self.best_room(b)
            if room:
                self.do_assign(b, room, f"pre-assign, arriving {fmt(arr)}")

    def demand_types(self):
        """Room needs of guests waiting or arriving soon who have no ready room."""
        out = []
        for b in self.bookings.values():
            if b.get("status") in GONE or b.get("_roomed"):
                continue
            planned = b.get("_planned_room")
            if planned and self.room_suits(b, planned):
                continue
            arr = minutes(b.get("arrival_time"))
            if b.get("status") == ARRIVED:
                out.append((0, b))
            elif arr is not None and self.now is not None and arr - self.now <= 180:
                out.append((1, b))
        return out

    def cleaning(self):
        if self.control.get("pause_clean"):
            return
        capacity = self.control.get("cleaners") or self.crisis.cleaner_capacity(self.cleaners)
        busy = sum(1 for r in self.rooms.values() if r.get("cleaner_inside"))
        busy += sum(1 for r, t in self.clean_sent.items()
                    if not self.rooms.get(r, {}).get("cleaner_inside"))
        free = capacity - busy
        if free <= 0:
            return
        now_rt = time.monotonic()
        for r, t in list(self.clean_sent.items()):     # accepted but never started: try again
            if now_rt - t > 20:
                self.clean_sent.pop(r, None)
        dirty = [r for r, info in self.rooms.items()
                 if not info["clean"] and not info["occupied_by"] and not info["cleaner_inside"]
                 and r not in self.clean_sent and (self.now or 0) >= self.clean_backoff.get(r, -1)
                 and self.crisis.may_clean(r)]
        if not dirty:
            return
        demand = self.demand_types()

        def prio(room):
            since = self.dirty_since.get(room, self.now or 0)
            age = (self.now or 0) - since
            if self.crisis.clean_priority(room) is not None:   # a notice needs it clean
                return (-2, since)
            if age >= 180:          # within an hour of the 4-hour limit: top priority
                return (-1, since)
            urgent = 2
            for level, b in demand:
                if self.room_suits(b, room, ignore_state=True):
                    urgent = min(urgent, level)
            if self.blocked(room):
                urgent = 3
            return (urgent, since)

        for room in sorted(dirty, key=prio)[:free]:
            ok, resp = self.api.clean(room)
            self.log("decision", action="clean", room=room, ok=ok, resp=resp, prio=prio(room))
            if ok:
                self.clean_sent[room] = time.monotonic()
                self.stats["cleans"] += 1
                self.say(f"CLEAN {room} (dirty since {fmt(self.dirty_since.get(room))})")
            else:
                self.say(f"!! clean {room} failed: {resp}")
                self.clean_backoff[room] = (self.now or 0) + 2   # retry in 2 hotel minutes

    def repairs(self):
        if self.control.get("pause_repair"):
            return
        avail = self.control.get("repair_available")
        if avail is False or (avail is None and not self.crisis.repair_ok(self.repair_available)):
            return
        if self.repair_busy_until is not None and self.now is not None and self.now < self.repair_busy_until:
            return
        if not self.repair_queue:
            return
        room = min(self.repair_queue, key=lambda r: (not self.repair_queue[r]["safety"],
                                                     self.repair_queue[r]["deadline"]))
        ok, resp = self.api.repair(room)
        self.log("decision", action="repair", room=room, ok=ok, resp=resp)
        if ok:
            self.repair_room = room
            self.repair_busy_until = (self.now or 0) + 45
            self.repair_queue.pop(room, None)
            self.stats["repairs"] += 1
            self.say(f"REPAIR {room}")
        else:
            self.say(f"!! repair {room} failed: {resp}")
            # transient (503/504/network): try again in a hotel minute; anything else: 5 minutes
            transient = isinstance(resp, dict) and resp.get("transient")
            self.repair_busy_until = (self.now or 0) + (1 if transient else 5)
            body = resp.get("body") if isinstance(resp, dict) else None
            err = str(body.get("error", "")) if isinstance(body, dict) else ""
            m = re.search(r"busy until (\d{1,2}:\d{2})", err)
            if m and minutes(m.group(1)) is not None:
                # "busy until HH:MM": don't ask again before then. If our previous try for this room
                # timed out, it most likely went through - the repair person is in this room now.
                self.repair_busy_until = minutes(m.group(1))
                if self.repair_queue.get(room, {}).get("_uncertain"):
                    self.repair_room = room
                    self.repair_queue.pop(room, None)
                    self.say(f"(repair {room} had gone through; repair person busy until {m.group(1)})")
            elif isinstance(resp, dict) and resp.get("transient") and room in self.repair_queue:
                self.repair_queue[room]["_uncertain"] = True

    def replies(self):
        if self.control.get("pause_reply"):
            return
        from .understand import message_rules
        pending = [m for m in self.messages.values() if not m["done"]
                   and (time.monotonic() >= m.get("_retry_at", 0)
                        or (self.now or 0) >= m.get("_retry_min", 0))]
        pending.sort(key=lambda m: (not message_rules(m["text"])["safety"], m["at"] or 0))
        for m in pending:
            fut = m["future"]
            waited = (self.now or 0) - (m["at"] or 0)
            if not fut.done() and waited < 10:
                continue  # give the AI a moment (10 hotel min ~ 7 s in practice)
            if fut.done():
                try:
                    info = fut.result()
                except Exception as e:
                    self.log("message_error", error=repr(e))
                    info = None
            else:
                info = None
            if info is None:
                from .understand import message_rules, template_reply
                info = message_rules(m["text"])
                info["escalate"] = bool(info["safety"] or info["refund"])
                info["reply"] = template_reply(info)
            if m.get("_handled"):
                info = m["info"]           # retry: keep the same answer, side effects already done
            ok, resp = self.api.reply(m["message_id"], info["reply"], info["topics"], info["escalate"])
            self.log("decision", action="reply", message=m["message_id"], info=info, ok=ok, resp=resp)
            m["info"] = info
            transient = (not ok) and isinstance(resp, dict) and bool(resp.get("transient"))
            m["_tries"] = m.get("_tries", 0) + 1
            if transient and m["_tries"] < 4:
                m["_retry_at"] = time.monotonic() + 1
                m["_retry_min"] = (self.now or 0) + 1
                self.say(f"!! reply {m['message_id']} failed ({resp}); will retry")
            else:
                m["done"] = True
            if m.get("_handled"):
                continue
            m["_handled"] = True
            if ok:
                self.stats["replies"] += 1
                self.say(f"REPLY {m['message_id']} topics={info['topics']} escalate={info['escalate']} "
                         f"[{info.get('source')}]: {info['reply'][:100]}")
            else:
                self.stats["reply_fail"] += 1
                self.say(f"!! reply {m['message_id']} failed: {resp}")
            room = info.get("room") or m.get("room") or self.room_of_guest(m["booking_id"])
            b = self.bookings.get(str(m["booking_id"]))
            # G10: message changes what room suits a guest who isn't in a room yet
            if b and not b.get("_roomed") and (info.get("floor_required") or info.get("min_type")):
                need = dict(self.needs_of(b))
                if info.get("floor_required"):
                    need["floor_required"] = info["floor_required"]
                if info.get("min_type"):
                    need["min_type"] = info["min_type"]
                self.needs[str(b["booking_id"])] = need
                b["_planned_room"] = None
                self.say(f"room needs for {b['booking_id']} updated from message: {need}")
            if b and "early_checkin" in info.get("topics", []):
                b["_early"] = True
            repair_room = info.get("repair_room") or room
            if info.get("needs_repair") and repair_room:
                room = repair_room
            if info.get("needs_repair") and room:
                if room not in self.repair_queue and room != self.repair_room:
                    self.repair_queue[room] = {"deadline": (m["at"] or self.now or 0) + 120,
                                               "safety": info["safety"], "since": m["at"]}
                    self.say(f"repair queued for {room} (safety={info['safety']})")
            # J1: never move a guest because of a message (scored as "moved for no reason").
            # Safety -> repair + escalate; the reply tells them to stay safe.

    # ================================================================ notice
    def on_notice(self, text):
        banner = "!" * 70
        print(f"\n{banner}\nNOTICE at {fmt(self.now)}: {text}\n{banner}\n", flush=True)
        print("\a", end="", flush=True)
        (config.LOG_DIR / "NOTICE.txt").write_text(f"{fmt(self.now)}\n{text}\n", encoding="utf-8")
        self.log("notice", text=text)
        n = {"text": text, "at": self.now, "done": False}
        rooms = {r: (f"{i['occupied_by']} ({self.bookings.get(str(i['occupied_by']), {}).get('guest', '?')})"
                     if i.get("occupied_by") else "free") + ("" if i.get("clean") else ", dirty")
                 for r, i in sorted(self.rooms.items())}
        guests = [{k: b.get(k) for k in ("booking_id", "guest", "room_type", "step_free", "children",
                                         "status", "arrival_time", "checkout_due")}
                  for b in self.bookings.values() if b.get("status") not in GONE][:60]
        n["future"] = self.pool.submit(understand_notice, text, fmt(self.now), self.log,
                                       json.dumps(rooms), json.dumps(guests, default=str))
        self.notices.append(n)

    def _replan_notice(self, text):
        time.sleep(4)
        return understand_notice(text, fmt(self.now), self.log, None, None)

    def handle_notices(self):
        for n in self.notices:
            if n["done"] or not n["future"].done():
                continue
            n["done"] = True
            try:
                plan = n["future"].result()
            except Exception as e:
                self.say(f"!! notice planning failed: {e!r}. HANDLE BY HAND (control.json apply_plan / tools.manual)")
                continue
            fallback = str(plan.get("summary", "")).startswith("rules fallback")
            if n.get("_fallback_applied") and fallback:
                if n.get("_ai_tries", 0) < 8:            # still no AI: try again
                    n["_ai_tries"] = n.get("_ai_tries", 0) + 1
                    n["done"] = False
                    n["future"] = self.pool.submit(self._replan_notice, n["text"])
                else:
                    self.say("!! NOTICE: Gemini never answered; the rules-fallback plan stays. CHECK BY HAND")
                continue
            if n.get("_fallback_applied") and not fallback:
                plan = dict(plan)
                plan["cancel_previous"] = True           # replace the fallback plan with the AI plan
                self.say("NOTICE: Gemini answered - replacing the fallback plan with the AI plan")
            n["plan"] = plan
            self.say(f"NOTICE PLAN: {json.dumps(plan, ensure_ascii=False)}")
            (config.LOG_DIR / "NOTICE.txt").write_text(
                f"{fmt(n['at'])}\n{n['text']}\n\nPLAN:\n{json.dumps(plan, indent=2)}\n", encoding="utf-8")
            plan = dict(plan)
            plan["_text"] = n["text"]       # lets the code check that named guests are really in the notice
            self.crisis.apply(plan, "notice")
            self.say(f"notice rules now: {self.crisis.describe()}")
            if fallback:
                n["_fallback_applied"] = True
                n["_ai_tries"] = 1
                n["done"] = False
                n["future"] = self.pool.submit(self._replan_notice, n["text"])
                self.say("!! NOTICE planned by keyword rules (AI busy) - still asking Gemini in the background")

    # ================================================================ control + status
    def read_control(self):
        try:
            c = json.loads(CONTROL.read_text(encoding="utf-8"))
            merged = dict(DEFAULT_CONTROL)
            merged.update(c)
            merged["blocked_rooms"] = [room_no(r) for r in merged.get("blocked_rooms") or [] if room_no(r)]
            if merged != self.control:
                self.say(f"control.json changed: {merged}")
            self.control = merged
            plan = merged.get("apply_plan")
            if isinstance(plan, dict):
                key = json.dumps(plan, sort_keys=True)
                if key not in self.applied_plans:
                    self.applied_plans.add(key)
                    self.say(f"applying plan from control.json: {key}")
                    self.crisis.apply(plan, "manual plan")
        except Exception as e:
            self.log("control_error", error=repr(e))

    def check_status(self):
        try:
            st = self.api.status()
        except ApiError as e:
            if e.status == 409:
                self.finished = True
            return
        self.tick_time()
        text = json.dumps(st).lower()
        if any(s in text for s in ['"finished": true', '"done": true', '"over": true',
                                   '"running": false', '"status": "finished"', '"status": "ended"',
                                   '"day_finished": true', '"ended": true']):
            self.finished = True

    def print_status(self):
        waiting = [b["booking_id"] for b in self.bookings.values()
                   if b.get("status") == ARRIVED and not b.get("_roomed")]
        dirty = [r for r, i in self.rooms.items() if not i["clean"] and not i["occupied_by"]]
        cleaning = [r for r, i in self.rooms.items() if i["cleaner_inside"]]
        occ = sum(1 for i in self.rooms.values() if i["occupied_by"])
        pend = sum(1 for m in self.messages.values() if not m["done"])
        print(f"  -- {fmt(self.now)} | occupied {occ}/20 | waiting {waiting} | dirty {dirty} | "
              f"cleaning {cleaning} | msgs pending {pend} | repair q {list(self.repair_queue)} "
              f"busy={self.repair_room} | reqs {self.api.request_count} errs {self.api.error_count}",
              flush=True)

    # ================================================================ loop
    def wait_for_day(self):
        print("Waiting for a hotel day to start...", flush=True)
        while True:
            try:
                st = self.api.status()
                if isinstance(st, dict) and truthy(st.get("finished")):
                    time.sleep(1)       # the previous day is still shown as finished: keep waiting
                    continue
                self.tick_time()
                print(f"Day is running. hotel_time={self.api.hotel_time} | AI={'on: ' + ai.MODEL if ai.ENABLED else 'off'}",
                      flush=True)
                return
            except ApiError as e:
                if e.status not in (409, 410):
                    print("Unexpected:", e, flush=True)
            except Exception as e:
                print("Network:", e, flush=True)
            time.sleep(1)

    def step(self, name, fn):
        try:
            fn()
        except ApiError as e:
            self.log("step_error", step=name, status=e.status, body=e.body)
            if e.status == 409 and "no hotel day" in json.dumps(e.body).lower():
                self.finished = True
        except Exception as e:
            self.log("step_error", step=name, error=repr(e))
            self.say(f"!! {name} error: {e!r}")

    def run(self):
        self.wait_for_day()
        self.step("rooms", self.refresh_rooms)
        self.step("bookings", self.refresh_bookings)
        self.last["bookings"] = time.monotonic()
        while not self.finished:
            t0 = time.monotonic()
            if t0 - self.last["control"] > 1:
                self.read_control(); self.last["control"] = t0
            self.step("events", self.poll_events)
            if t0 - self.last["rooms"] > self.ROOMS_EVERY:
                self.step("rooms", self.refresh_rooms); self.last["rooms"] = t0
            if t0 - self.last["bookings"] > 40:
                self.step("bookings", self.refresh_bookings); self.last["bookings"] = t0
            self.step("notices", self.handle_notices)
            self.step("notice watchdog", self.crisis.enforce)
            self.step("assign", self.assign_arrivals)
            self.step("replies", self.replies)
            self.step("repairs", self.repairs)
            self.step("plan", self.plan_upcoming)
            self.step("cleaning", self.cleaning)
            if t0 - self.last["status"] > 15:
                self.step("status", self.check_status); self.last["status"] = t0
            if t0 - self.last["print"] > 8:
                self.print_status(); self.last["print"] = t0
            time.sleep(max(0.2, 0.8 - (time.monotonic() - t0)))
        self.summary()

    def summary(self):
        unreplied = [m["message_id"] for m in self.messages.values() if not m["done"]]
        lines = ["", "=" * 60, "END OF DAY SUMMARY", "=" * 60,
                 f"Bookings seen: {len(self.bookings)}  Events: {self.stats['events']}",
                 f"Assigned: {self.stats['assigned']}  Moves: {self.stats['moves']}  "
                 f"Assign failures: {self.stats['assign_fail']}",
                 f"Cleans sent: {self.stats['cleans']}  Repairs sent: {self.stats['repairs']}",
                 f"Replies: {self.stats['replies']}  Reply failures: {self.stats['reply_fail']}  "
                 f"Unreplied: {unreplied}",
                 f"Notices: {[n['text'] for n in self.notices]}",
                 f"API requests: {self.api.request_count}  errors: {self.api.error_count}",
                 f"Log: {self.api.log_path}"]
        print("\n".join(lines), flush=True)
        self.log("summary", stats=self.stats, unreplied=unreplied)


if __name__ == "__main__":
    try:
        Operator().run()
    except KeyboardInterrupt:
        print("Stopped by hand.")
        sys.exit(0)
