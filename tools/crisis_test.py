"""Mid-day crisis scenarios: does the program carry out each kind of plan, and keep enforcing it?
Plans are fed through control.json-style 'apply_plan' so the test checks the program, not the AI.
Run: python -m tools.crisis_test
"""
from tools.fakehotel import M, Fake, bk, run, check, results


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


def occ(fake, room):
    return fake.rooms_state[room]["occupied_by"]


# 1. inspection: rooms empty+clean in a window -> guests moved, rooms cleaned first, no new guests there
f = Fake(free=[204, 205, 301], dirty=[], staying={202: "G202", 203: "G203"},
         report=[bk("G202", "single", "07:00"), bk("G203", "double", "07:00"),
                 bk("NEW", "single", "08:30")],
         events=[("08:30", "guest.arrived", {"booking_id": "NEW"})], end=10 * 60)
with_plan(f, {"empty_rooms": [202, 203], "block_rooms": [202, 203], "clean_rooms": [202, 203],
              "deadline": "09:30", "block_until": "10:30"}, 8 * 60 + 5)
op, calls, out = run(f)
moved = {c[1]: c[2] for c in calls if c[0] == "assign"}
check("inspection: each guest moved exactly once",
      len([c for c in calls if c[0] == "assign" and c[1] in ("G202", "G203")]) == 2, calls)
check("inspection: both guests moved out", moved.get("G202") not in (None, 202, 203)
      and moved.get("G203") not in (None, 202, 203), moved)
check("inspection: moved guests got suitable rooms", moved.get("G203") and M.type_of(moved["G203"]) != "single", moved)
check("inspection: emptied rooms cleaned", ("clean", 202) in calls and ("clean", 203) in calls, calls)
check("inspection: new guest not put in 202/203", moved.get("NEW") not in (202, 203), moved)
check("inspection: deadline check printed", "NOTICE CHECK" in out, out[-500:])

# 2. occupant leaving before the window starts is NOT moved (no good reason)
f = Fake(free=[204], staying={202: "LEAVER"},
         report=[{**bk("LEAVER", "single", "07:00"), "checkout_due": "09:00"}], events=[], end=8 * 60 + 40)
with_plan(f, {"empty_rooms": [202], "block_rooms": [202], "block_from": "16:00"}, 8 * 60 + 2)
op, calls, _ = run(f)
check("no needless move of a guest leaving before the window", not any(c[0] == "assign" for c in calls), calls)

# 3. lift broken: only guests who can't use stairs move off upper floors
f = Fake(free=[101, 102], staying={302: "SF", 303: "OK"},
         report=[bk("SF", "single", "07:00", step=True), bk("OK", "double", "07:00")], events=[], end=8 * 60 + 40)
with_plan(f, {"empty_floors": [2, 3, 4], "move_only_step_free": True}, 8 * 60 + 2)
op, calls, _ = run(f)
check("lift: step-free guest moved to floor 1", ("assign", "SF", 101) in calls or ("assign", "SF", 102) in calls, calls)
check("lift: other guests stay", not any(c[1] == "OK" for c in calls if c[0] == "assign"), calls)

# 4. one cleaner off sick until 09:00 -> max 1 cleaning at once, then 2
f = Fake(free=[], dirty=[103, 204, 305], events=[], end=8 * 60 + 30)
with_plan(f, {"cleaners": 1, "cleaners_until": "09:00"}, 8 * 60)
op, calls, _ = run(f)
check("cleaners reduced to 1", len([c for c in calls if c[0] == "clean"]) == 1, calls)

# 5. repair person unavailable until 09:00 -> no repair sent before
f = Fake(free=[], events=[("08:05", "message.received", {"message_id": "R1", "booking_id": "X101",
                                                         "text": "The shower is broken."})], end=8 * 60 + 50)
with_plan(f, {"repair_available": False, "repair_until": "09:00"}, 8 * 60)
op, calls, _ = run(f)
check("repair held while repair person away", not any(c[0] == "repair" for c in calls), calls)
check("repair still queued", 101 in op.repair_queue, op.repair_queue)

# 6. reserve 2 doubles for a group: ordinary guest can't take them
f = Fake(free=[203, 204], events=[("08:00", "booking.created", bk("ORD", "double", arr="08:10")),
                                   ("08:10", "guest.arrived", {"booking_id": "ORD"})], end=8 * 60 + 50)
with_plan(f, {"reserve_types": [{"type": "double", "count": 2, "for": "VIP group"}]}, 8 * 60 + 1)
op, calls, _ = run(f)
check("reserved doubles kept for group", not any(c[1] == "ORD" and c[2] in (203, 204) for c in calls if c[0] == "assign"), calls)

# 7. VIP by name gets a specific reserved room
f = Fake(free=[205, 305], events=[("08:00", "booking.created", bk("VIP", "double", arr="08:20", guest="Mr Tan")),
                                   ("08:00", "booking.created", bk("FAM", "family", arr="08:10")),
                                   ("08:10", "guest.arrived", {"booking_id": "FAM"}),
                                   ("08:20", "guest.arrived", {"booking_id": "VIP"})], end=9 * 60)
with_plan(f, {"reserve": [{"room": 205, "guest": "Mr Tan"}]}, 8 * 60 + 1)
op, calls, _ = run(f)
check("VIP gets reserved room", ("assign", "VIP", 205) in calls, calls)
check("others don't get the VIP room", ("assign", "FAM", 205) not in calls, calls)

# 8. room 305 counts as a double today (cot removed): family guest can't have it
f = Fake(free=[305, 405], events=[("08:00", "booking.created", bk("F1", "family", arr="08:10")),
                                   ("08:10", "guest.arrived", {"booking_id": "F1"})], end=8 * 60 + 40)
with_plan(f, {"room_type_override": [{"room": 305, "type": "double"}]}, 8 * 60 + 1)
op, calls, _ = run(f)
check("type override respected", ("assign", "F1", 405) in calls and ("assign", "F1", 305) not in calls, calls)

# 9. no children on floor 4 today
f = Fake(free=[403, 303], events=[("08:00", "booking.created", bk("KID", "double", arr="08:10", kids=1)),
                                   ("08:10", "guest.arrived", {"booking_id": "KID"})], end=8 * 60 + 40)
f.rooms_state[303]["occupied_by"] = None
with_plan(f, {"avoid_floors_for": [{"who": "children", "floors": [4]}]}, 8 * 60 + 1)
op, calls, _ = run(f)
check("floor rule for children respected", ("assign", "KID", 403) not in calls, calls)

# 10. move a named guest to a given room
f = Fake(free=[401], staying={202: "MV"}, report=[bk("MV", "single", "07:00", guest="Hana Kim")], events=[],
         end=8 * 60 + 30)
with_plan(f, {"move_guests": [{"guest": "Hana Kim", "room": 401}]}, 8 * 60 + 1)
op, calls, _ = run(f)
check("named guest moved to named room", ("assign", "MV", 401) in calls, calls)

# 11. guest now can't use stairs -> moved to floor 1
f = Fake(free=[102], staying={302: "INJ"}, report=[bk("INJ", "single", "07:00", guest="Leo Park")], events=[],
         end=8 * 60 + 30)
with_plan(f, {"guest_needs": [{"guest": "Leo Park", "floor_required": 1}]}, 8 * 60 + 1)
op, calls, _ = run(f)
check("guest with new step-free need moved to floor 1", ("assign", "INJ", 102) in calls, calls)

# 12. don't clean a sealed room
f = Fake(free=[], dirty=[204], events=[], end=8 * 60 + 30)
with_plan(f, {"do_not_clean_rooms": [204]}, 8 * 60)
op, calls, _ = run(f)
check("sealed room not cleaned", ("clean", 204) not in calls, calls)

# 13. watchdog: if a guest ends up in an emptied room again, they're moved again
f = Fake(free=[204, 205], staying={203: "W1"}, report=[bk("W1", "double", "07:00")], events=[], end=9 * 60)
with_plan(f, {"empty_rooms": [203], "block_rooms": [203]}, 8 * 60 + 1)
orig_rooms = f.rooms


def rooms_with_relapse():
    r = orig_rooms()
    if f.t >= 8 * 60 + 20 and not getattr(f, "_relapsed", False):   # the old system puts them back
        f._relapsed = True
        f.rooms_state[203]["occupied_by"] = "W1"
        for x in f.rooms_state.values():
            if x["room"] != 203 and x["occupied_by"] == "W1":
                x["occupied_by"] = None
        r = {"hotel_time": f.hotel_time, "rooms": [dict(v) for v in f.rooms_state.values()]}
    return r


f.rooms = rooms_with_relapse
op, calls, _ = run(f)
check("watchdog re-moves a guest who ended up back in a closed room",
      len([c for c in calls if c[0] == "assign" and c[1] == "W1"]) >= 2, calls)

# 14. cancel_previous lifts earlier rules
f = Fake(free=[203], events=[("08:00", "booking.created", bk("CX", "double", arr="08:30")),
                              ("08:30", "guest.arrived", {"booking_id": "CX"})], end=9 * 60)
with_plan(f, {"block_rooms": [203]}, 8 * 60 + 1)
orig_ev = f.events


def ev2(after=0):
    r = orig_ev(after)
    if f.t >= 8 * 60 + 20 and not getattr(f, "_c", False):
        f._c = True
        f.op.crisis.apply({"cancel_previous": True}, "test cancel")
    return r


f.events = ev2
op, calls, _ = run(f)
check("cancelled notice frees the room again", ("assign", "CX", 203) in calls, calls)

# 15. rules fallback understands common notices when AI is down
from hotel.understand import notice_rules  # noqa: E402
p = notice_rules("Water is leaking into rooms 302 and 303. Move the guests out; the rooms are closed until 18:00.")
check("fallback: leak -> empty+block 302/303 until 18:00",
      p["empty_rooms"] == [302, 303] and p["block_rooms"] == [302, 303] and p["block_until"] == "18:00", p)
p = notice_rules("One of the cleaners has gone home sick. Only one cleaner for the rest of the day.")
check("fallback: one cleaner", p.get("cleaners") == 1, p)
p = notice_rules("The lift is out of order until 4pm.")
check("fallback: lift -> move only step-free guests off upper floors",
      p["move_only_step_free"] and p["empty_floors"] == [2, 3, 4], p)


# --- guards found by the live notice catalogue ---
# 16. invented guest moves are ignored (lift case: Sara isn't named and isn't step-free)
f = Fake(free=[101, 102, 401], staying={304: "B12"}, report=[bk("B12", "double", "07:00", guest="Sara Diaz")],
         events=[], end=8 * 60 + 30)
with_plan(f, {"_text": "The lift is broken until 18:00. Guests who cannot use stairs must not be above floor 1.",
              "block_floors": [2, 3, 4], "move_only_step_free": True,
              "move_guests": [{"guest": "Sara Diaz", "booking_id": "B12"}],
              "guest_needs": [{"guest": "Sara Diaz", "floor_required": 1}]}, 8 * 60 + 1)
op, calls, _ = run(f)
check("lift: un-named guest not moved", not any(c[0] == "assign" for c in calls), calls)
check("lift: floors 2-4 NOT blocked for everyone", not op.blocked(301), op.blocked_rooms)
check("lift: step-free guests can't be put on 2-4", not op.crisis.allows({"step_free": True}, 301)
      and op.crisis.allows({"step_free": False}, 301), op.crisis.floor_rules)

# 17. repair_available given as a time -> unavailable until then, then back
from hotel.crisis import Crisis  # noqa: E402
n = Crisis.normalise({"repair_available": "16:30", "cleaners": "1"})
check("normalise: repair time + cleaners string", n["repair_available"] is False and n["repair_until"] == "16:30"
      and n["cleaners"] == 1, n)

# 18. a reserved room is not blocked for the person it's held for
f = Fake(free=[405], events=[("08:00", "booking.created", bk("TAN", "double", arr="08:20", guest="Mr Tan")),
                              ("08:20", "guest.arrived", {"booking_id": "TAN"})], end=9 * 60)
with_plan(f, {"_text": "VIP Mr Tan must be given room 405", "block_rooms": [405],
              "reserve": [{"room": 405, "guest": "Mr Tan"}]}, 8 * 60 + 1)
op, calls, _ = run(f)
check("reserved+blocked room still goes to its VIP", ("assign", "TAN", 405) in calls, calls)

# 19. fallback: VIP keep-free -> reserve not block; children rule -> floor rule
p = notice_rules("VIP guest Mr Tan arrives at 15:00 and must be given room 405. Keep it free for him.")
check("fallback: VIP room reserved, not blocked", p.get("reserve") and not p["block_rooms"], p)
p = notice_rules("Do not put any guests with children on floor 4 today.")
check("fallback: children floor rule", p.get("avoid_floors_for") == [{"who": "children", "floors": [4]}]
      and not p["block_floors"], p)

f = Fake(free=[203, 204, 303, 304], events=[], end=8 * 60 + 20)
with_plan(f, {"reserve": [{"room": 203, "guest": "Wedding"}],
              "reserve_types": [{"type": "double", "count": 3, "for": "Wedding"}]}, 8 * 60 + 1)
op, calls, _ = run(f)
check("group: 1 named + topped up to 3 doubles", len([r for r in op.reserved if r in (203, 204, 303, 304)]) == 3,
      op.reserved)

n = Crisis.normalise({"repair_until": "16:30"})
check("normalise: only repair_until -> unavailable until then", n["repair_available"] is False, n)

print(f"\n{sum(1 for _, c in results if c)}/{len(results)} passed")
