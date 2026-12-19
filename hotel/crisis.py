"""The mid-day notice ("something will go wrong"): turn a plan into standing rules and
KEEP ENFORCING them every loop until their window ends (a watchdog), not just once.

A plan is a dict (from Gemini, the rules fallback, or a human via control.json "apply_plan").
Every field is optional:
  block_rooms / block_floors        no NEW guests there            (+ block_from / block_until)
  unblock_rooms / unblock_floors    lift earlier blocks
  empty_rooms / empty_floors        no guest may be IN them        (move_out_rooms/_floors = same)
  move_only_step_free               for empty_floors: only guests who can't use stairs
  clean_rooms                       must be clean (by deadline); cleaned first
  do_not_clean_rooms                never send cleaners there
  move_guests      [{booking_id|guest, room?}]   move named guests (to room, or best room)
  guest_needs      [{booking_id|guest, floor_required?, min_type?, min_floor?, max_floor?}]
  reserve          [{room, booking_id|guest}]    hold a room for someone
  reserve_types    [{type, count, floor?, for?}] hold N rooms of a type
  unreserve_rooms
  assign           [{booking_id|guest, room}]    explicit assignment
  repair_rooms                      send the repair person, top priority
  cleaners / cleaners_until         cleaner count (temporarily)
  repair_available / repair_until   repair person on/off (temporarily)
  room_type_override [{room, type}] a room counts as another type today
  avoid_floors_for [{who: children|step_free|family|all, floors: [...]}]
  max_requests_per_second
  cancel_previous                   undo earlier notices' rules
  deadline, summary, manual_steps
"""
import json

from .util import TYPE_RANK, floor_of, fmt, minutes, norm_type, room_no, truthy, type_of

ALL_ROOMS = [f * 100 + p for f in range(1, 5) for p in range(1, 6)]
DAY_END = 22 * 60


def _rooms(xs):
    out = []
    for x in xs or []:
        r = room_no(x)
        if r and r in ALL_ROOMS:
            out.append(r)
    return out


def _floors(xs):
    out = []
    for x in xs or []:
        try:
            f = int(x)
            if 1 <= f <= 4:
                out.append(f)
        except (TypeError, ValueError):
            pass
    return out


class Crisis:
    def __init__(self, op):
        self.op = op
        self.reset()

    def reset(self):
        self.empty = {}            # room -> (from_min, until_min, only_step_free)
        self.must_clean = {}       # room -> (by_min, until_min)
        self.no_clean = set()
        self.type_override = {}    # room -> type
        self.floor_rules = []      # [(who, floors)]
        self.cleaners = None       # (n, until)
        self.repair = None         # (available, until)
        self.checks = []           # [(deadline_min, description)]
        self.last_alert = {}

    # ------------------------------------------------------------ queries used by main
    def rtype(self, room):
        return self.type_override.get(room) or type_of(room)

    def allows(self, b, room):
        """Extra hard rules from notices for putting booking b into room."""
        now = self.op.now or 0
        e = self.empty.get(room)
        if e and e[1] > now:                       # room must be (or become) empty
            if not e[2] or truthy(b.get("step_free")):
                return False
        for who, floors in self.floor_rules:
            if floor_of(room) not in floors:
                continue
            kids = 0
            try:
                kids = int(b.get("children") or 0)
            except (TypeError, ValueError):
                pass
            if who == "all" or (who == "children" and kids > 0) or \
                    (who == "step_free" and truthy(b.get("step_free"))) or \
                    (who == "family" and norm_type(b.get("room_type")) == "family"):
                return False
        return True

    def cleaner_capacity(self, default):
        if self.cleaners:
            n, until = self.cleaners
            if until is None or (self.op.now or 0) < until:
                return n
            self.cleaners = None
        return default

    def repair_ok(self, default):
        if self.repair:
            avail, until = self.repair
            if until is None or (self.op.now or 0) < until:
                return avail
            self.repair = None
        return default

    def clean_priority(self, room):
        """-2 = must be clean for a notice; None = normal."""
        mc = self.must_clean.get(room)
        if mc and (self.op.now or 0) < mc[1]:
            return -2
        return None

    def may_clean(self, room):
        return room not in self.no_clean

    # ------------------------------------------------------------ applying a plan
    def find_booking(self, item):
        op = self.op
        if not isinstance(item, dict):
            return None
        if item.get("booking_id") and str(item["booking_id"]) in op.bookings:
            return op.bookings[str(item["booking_id"])]
        name = str(item.get("guest") or "").strip().lower()
        if not name:
            return None
        cands = [b for b in op.bookings.values() if name in str(b.get("guest", "")).lower()
                 or str(b.get("guest", "")).lower() in name and b.get("guest")]
        # prefer a guest who is here / expected, not one who left
        cands.sort(key=lambda b: (b.get("status") in ("cancelled", "checked_out", "left"),
                                  not op.room_of_guest(b["booking_id"])))
        return cands[0] if cands else None

    def apply(self, plan: dict, source="notice"):
        op = self.op
        now = op.now or 0
        say = op.say
        if not isinstance(plan, dict):
            say(f"!! {source}: plan is not a dict - HANDLE BY HAND"); return
        if truthy(plan.get("cancel_previous")):
            self.reset()
            op.blocked_rooms.clear(); op.blocked_floors.clear(); op.block_until.clear()
            op.reserved.clear()
            say(f"{source}: earlier notice rules cancelled")

        plan = self.normalise(plan)
        text = str(plan.get("_text") or "").lower()
        start = minutes(plan.get("block_from")) or now
        until = minutes(plan.get("block_until")) or DAY_END
        deadline = minutes(plan.get("deadline"))

        # --- unblock first, then block
        for r in _rooms(plan.get("unblock_rooms")):
            op.blocked_rooms.discard(r); op.block_until.pop(r, None); self.empty.pop(r, None)
        for f in _floors(plan.get("unblock_floors")):
            op.blocked_floors.discard(f)
            for r in ALL_ROOMS:
                if floor_of(r) == f:
                    op.blocked_rooms.discard(r); op.block_until.pop(r, None); self.empty.pop(r, None)
        block = set(_rooms(plan.get("block_rooms")))
        only_sf_plan = truthy(plan.get("move_only_step_free"))
        if only_sf_plan:
            sf_floors = sorted(set(_floors(plan.get("block_floors")) + _floors(plan.get("empty_floors"))
                                   + _floors(plan.get("move_out_floors"))))
            if sf_floors:
                self.floor_rules.append(("step_free", sf_floors))
        else:
            for f in _floors(plan.get("block_floors")):
                block |= {r for r in ALL_ROOMS if floor_of(r) == f}
        reserved_now = {room_no(i.get("room")) for i in plan.get("reserve") or [] if isinstance(i, dict)}
        block -= reserved_now          # a room held for someone must stay usable by them
        for r in block:     # block new guests from NOW (anyone put there now would still be there later)
            op.blocked_rooms.add(r)
            op.block_until[r] = until

        # --- rooms that must be empty
        only_sf = truthy(plan.get("move_only_step_free"))
        empty = set(_rooms(plan.get("empty_rooms"))) | set(_rooms(plan.get("move_out_rooms")))
        for f in _floors(plan.get("empty_floors")) + _floors(plan.get("move_out_floors")):
            empty |= {r for r in ALL_ROOMS if floor_of(r) == f}
        for r in empty:
            self.empty[r] = (start, until, only_sf)
            if not only_sf:
                op.blocked_rooms.add(r); op.block_until[r] = until

        # --- cleaning rules
        by = deadline or start
        for r in _rooms(plan.get("clean_rooms")):
            self.must_clean[r] = (by, max(until, by + 1))
        for r in _rooms(plan.get("do_not_clean_rooms")):
            self.no_clean.add(r)
        if plan.get("cleaners") is not None:
            try:
                self.cleaners = (int(plan["cleaners"]), minutes(plan.get("cleaners_until")))
            except (TypeError, ValueError):
                pass
        if plan.get("repair_available") is not None:
            self.repair = (truthy(plan["repair_available"]), minutes(plan.get("repair_until")))

        # --- room types and floor rules
        for item in plan.get("room_type_override") or []:
            if isinstance(item, dict) and room_no(item.get("room")) and norm_type(item.get("type")):
                self.type_override[room_no(item["room"])] = norm_type(item["type"])
        for item in plan.get("avoid_floors_for") or []:
            if isinstance(item, dict) and _floors(item.get("floors")):
                self.floor_rules.append((str(item.get("who", "all")).lower(), _floors(item["floors"])))

        # --- reservations
        for r in _rooms(plan.get("unreserve_rooms")):
            op.reserved.pop(r, None)
        for item in plan.get("reserve") or []:
            if isinstance(item, dict) and room_no(item.get("room")):
                b = self.find_booking(item)
                op.reserved[room_no(item["room"])] = (b["booking_id"] if b else None) or \
                    item.get("booking_id") or item.get("guest") or "notice"
        specific = reserved_now - {None}
        for item in plan.get("reserve_types") or []:
            if not isinstance(item, dict):
                continue
            # rooms already named in "reserve" count towards this request; top up the rest
            same = [r for r in specific if self.rtype(r) == norm_type(item.get("type"))]
            try:
                left = int(item.get("count") or 0) - len(same)
            except (TypeError, ValueError):
                left = 0
            if left > 0:
                self.reserve_type({**item, "count": left})

        # --- repairs (top priority)
        for r in _rooms(plan.get("repair_rooms")):
            if r not in op.repair_queue and r != op.repair_room:
                op.repair_queue[r] = {"deadline": deadline or now, "safety": True, "since": now}

        # --- guest-level instructions
        for item in plan.get("guest_needs") or []:
            if text and not self.named_in(item, text):
                say(f"(ignored guest_needs for {item.get('guest') or item.get('booking_id')}: not named in the notice)")
                continue
            b = self.find_booking(item)
            if not b:
                say(f"!! {source}: can't find guest {item} - HANDLE BY HAND"); continue
            need = dict(op.needs_of(b))
            for k in ("floor_required", "min_type", "min_floor", "max_floor"):
                if item.get(k) not in (None, "", "null"):
                    need[k] = item[k]
            op.needs[str(b["booking_id"])] = need
            b["_planned_room"] = None
            cur = op.room_of_guest(b["booking_id"])
            if cur and not op.room_suits(b, cur, ignore_state=True):
                self.move(b, None, f"{source}: guest needs changed")
        for item in (plan.get("assign") or []) + (plan.get("move_guests") or []):
            if not isinstance(item, dict):
                continue
            if text and not self.named_in(item, text):
                # not named in the notice: the empty-room rules move occupants when needed
                say(f"(ignored move for {item.get('guest') or item.get('booking_id')}: not named in the notice)")
                continue
            b = self.find_booking(item)
            if not b:
                say(f"!! {source}: can't find guest {item} - HANDLE BY HAND"); continue
            self.move(b, room_no(item.get("room")), f"{source} instruction")

        if plan.get("max_requests_per_second"):
            try:
                rps = max(0.5, min(4.0, float(plan["max_requests_per_second"]) * 0.8))
                op.api.limiter.min_gap = 1.0 / rps
                say(f"{source}: request rate lowered to {rps:.1f}/s")
            except (TypeError, ValueError, AttributeError):
                pass

        # planned (not yet arrived) rooms that are no longer allowed: drop them
        for b in op.bookings.values():
            pr = b.get("_planned_room")
            if pr and not b.get("_roomed") and (op.blocked(pr) or not self.allows(b, pr)):
                b["_planned_room"] = None
                b["_confirmed"] = None
        if deadline:
            self.checks.append((deadline, plan.get("summary") or "notice"))
        self.enforce()
        if plan.get("manual_steps"):
            say(f"!! NOTICE MANUAL STEPS: {plan['manual_steps']}")

    @staticmethod
    def named_in(item, text):
        if not isinstance(item, dict):
            return False
        bid = str(item.get("booking_id") or "").lower()
        if bid and bid in text:
            return True
        name = str(item.get("guest") or "").lower().strip()
        if not name:
            return False
        parts = [p for p in name.replace(".", " ").split() if len(p) > 2 and p not in ("mr", "mrs", "ms", "the")]
        return any(p in text for p in parts)

    @staticmethod
    def normalise(plan):
        """Fix common AI slips: times in boolean/number fields, strings for numbers."""
        plan = dict(plan)
        ra = plan.get("repair_available")
        if isinstance(ra, str) and minutes(ra) is not None and ra.strip().lower() not in ("true", "false"):
            plan["repair_until"] = plan.get("repair_until") or ra
            plan["repair_available"] = False
        c = plan.get("cleaners")
        if isinstance(c, str):
            try:
                plan["cleaners"] = int(c.strip())
            except ValueError:
                if minutes(c) is not None:
                    plan["cleaners_until"] = plan.get("cleaners_until") or c
                plan["cleaners"] = None
        if plan.get("repair_available") is None and plan.get("repair_until"):
            plan["repair_available"] = False        # "away until 16:30" with only the time given
        for k in ("deadline", "block_from", "block_until", "cleaners_until", "repair_until"):
            if isinstance(plan.get(k), str):
                plan[k] = plan[k].strip() or None
        return plan

    def reserve_type(self, item):
        op = self.op
        if not isinstance(item, dict):
            return
        typ = norm_type(item.get("type")) or "double"
        try:
            count = max(1, min(10, int(item.get("count") or 1)))
        except (TypeError, ValueError):
            count = 1
        floor = item.get("floor")
        label = item.get("for") or item.get("guest") or "notice group"
        held = set(op.reserved) | op.held_rooms()
        cands = [r for r in ALL_ROOMS if self.rtype(r) == typ and r not in held and not op.blocked(r)
                 and not op.rooms.get(r, {}).get("occupied_by")]
        cands.sort(key=lambda r: (floor is not None and str(floor_of(r)) != str(floor),
                                  not op.rooms.get(r, {}).get("clean", False), r))
        got = cands[:count]
        for r in got:
            op.reserved[r] = label
        op.say(f"reserved {got} ({typ}) for {label}" + ("" if len(got) == count else
                                                        f" - ONLY {len(got)} of {count} available"))

    def move(self, b, room, reason):
        op = self.op
        # just moved: give the system a few hotel minutes to show it before trying again
        if b.get("_moved_at") is not None and (op.now or 0) - b["_moved_at"] < 3:
            return True
        cur = op.room_of_guest(b["booking_id"])
        if room is None:
            room = op.best_room(b, allow_steal=True) if not cur else op.best_room(b)
        if room is None:
            self.alert(("move", b["booking_id"]), f"!! no suitable room to move {b['booking_id']} "
                                                  f"({b.get('guest')}) - HANDLE BY HAND")
            return False
        if room == cur:
            return True
        return op.do_assign(b, room, reason, move=bool(cur))

    # ------------------------------------------------------------ watchdog (every loop)
    def alert(self, key, msg, every=10):
        now = self.op.now or 0
        if now - self.last_alert.get(key, -999) >= every:
            self.last_alert[key] = now
            self.op.say(msg)

    def enforce(self):
        op = self.op
        now = op.now or 0
        for r, (start, until, only_sf) in list(self.empty.items()):
            if now >= until:
                self.empty.pop(r, None)
                op.say(f"notice window over for room {r}")
                continue
            occ = op.rooms.get(r, {}).get("occupied_by")
            if not occ:
                continue
            b = op.booking(occ)
            if only_sf and not (truthy(b.get("step_free")) or op.needs_of(b).get("floor_required") == 1):
                continue
            # leaving anyway before the window starts? then don't move them (no good reason)
            co = minutes(b.get("checkout_due"))
            if co is not None and co <= start - 5 and now < start - 30:
                continue
            self.move(b, None, f"notice: room {r} must be empty")
        for r, (by, until) in list(self.must_clean.items()):
            if now >= until:
                self.must_clean.pop(r, None)
                continue
            info = op.rooms.get(r, {})
            if info and not info.get("clean") and not info.get("occupied_by") and now >= by - 5:
                self.alert(("clean", r), f"!! notice: room {r} must be clean by {fmt(by)} and isn't yet")
        for deadline, what in list(self.checks):
            if now >= deadline - 15:
                self.checks.remove((deadline, what))
                problems = []
                for r, (s, u, sf) in self.empty.items():
                    if op.rooms.get(r, {}).get("occupied_by") and not sf:
                        problems.append(f"{r} occupied")
                for r, (by, u) in self.must_clean.items():
                    if not op.rooms.get(r, {}).get("clean"):
                        problems.append(f"{r} not clean")
                op.say(f"NOTICE CHECK before {fmt(deadline)} ({what}): " +
                       ("OK" if not problems else "PROBLEMS: " + ", ".join(problems)))

    def describe(self):
        return json.dumps({"empty": {r: [fmt(a), fmt(b), c] for r, (a, b, c) in self.empty.items()},
                           "must_clean": {r: [fmt(a), fmt(b)] for r, (a, b) in self.must_clean.items()},
                           "no_clean": sorted(self.no_clean), "type_override": self.type_override,
                           "floor_rules": self.floor_rules, "cleaners": self.cleaners,
                           "repair": self.repair})
