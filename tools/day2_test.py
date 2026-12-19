"""Regression tests for practice day 2 (Rosa moved for no reason, Aisha's floor wish). Run: python -m tools.day2_test"""
from tools.fakehotel import Fake, bk, run, check, results, with_plan
from hotel import ai, understand

AISHA = "I am scared of heights, nothing above the second floor please."

# 1. notice empties 105 (family guest Ines). Family rooms free: 205, 405. Aisha (family, floor<=2) comes later.
f = Fake(free=[205, 405], staying={105: "INES"},
         report=[bk("INES", "family", "07:00", guest="Ines Xu"),
                 bk("AISHA", "family", "10:00", comment=AISHA, kids=2, guest="Aisha Jones")],
         events=[("10:00", "guest.arrived", {"booking_id": "AISHA"})], end=10 * 60 + 40)
with_plan(f, {"empty_rooms": [105], "block_rooms": [105], "block_until": "12:00"}, 8 * 60 + 1)
op, calls, out = run(f)
moves = [c for c in calls if c[0] == "assign"]
check("day2: Ines moved to 405, leaving 205 for Aisha", ("assign", "INES", 405) in calls, moves)
check("day2: Aisha gets 205 (fits her wish)", ("assign", "AISHA", 205) in calls, moves)

# 2. Aisha arrives while 105 (her only fitting free room) is closed for 10 more minutes -> wait, then 105
f = Fake(free=[105, 405], staying={205: "OTHER"},
         report=[bk("OTHER", "family", "07:00"), bk("AISHA", "family", "08:30", comment=AISHA, kids=2)],
         events=[("08:30", "guest.arrived", {"booking_id": "AISHA"})], end=9 * 60 + 10)
with_plan(f, {"empty_rooms": [105], "block_rooms": [105], "block_until": "08:40"}, 8 * 60 + 1)
op, calls, out = run(f)
check("day2: Aisha waits for 105 instead of taking 405", ("assign", "AISHA", 105) in calls
      and ("assign", "AISHA", 405) not in calls, [c for c in calls if c[0] == "assign"])
check("day2: wait announced", "waits for room 105" in out, out[-400:])

# 3. ...but if nothing frees up in time, relax to the nearest floor rather than let her walk out
f = Fake(free=[305, 405], staying={105: "X1", 205: "X2"},
         report=[bk("X1", "family", "07:00"), bk("X2", "family", "07:00"),
                 bk("AISHA", "family", "08:30", comment=AISHA, kids=2)],
         events=[("08:30", "guest.arrived", {"booking_id": "AISHA"})], end=9 * 60)
op, calls, out = run(f)
check("day2: no fitting room soon -> nearest floor (305 not 405)", ("assign", "AISHA", 305) in calls,
      [c for c in calls if c[0] == "assign"])

# 4. safety message: repair + escalate, but NO move
f = Fake(free=[203, 204], staying={104: "ROSA"}, report=[bk("ROSA", "double", "07:00", guest="Rosa Lopez")],
         events=[("08:10", "message.received", {"message_id": "M1", "booking_id": "ROSA",
                  "text": "There is a burning smell coming from the power socket by my bed."})], end=8 * 60 + 40)
op, calls, out = run(f)
check("day2: safety message -> repair sent", ("repair", 104) in calls, calls)
check("day2: safety message -> guest NOT moved", not any(c[0] == "assign" for c in calls), calls)
rep = [c for c in calls if c[0] == "reply"]
check("day2: safety reply escalated", rep and rep[0][3] is True, rep)

# 5. AI reply post-processing: no relocation promise, topics trimmed, length capped
orig = ai.ask_json
ai.ask_json = lambda *a, **k: {"topics": ["early_checkin", "question"], "safety": True, "refund": False,
                               "needs_repair": True, "move_guest": True, "repair_room": None,
                               "reply": "Please stay away from the socket, help is on the way. "
                                        "We will also relocate you to a safe room right after checking the issue."}
i = understand.understand_message("Burning smell, and can we check in early?", room=104)
check("reply: relocation promise removed", "relocat" not in i["reply"] and i["move_guest"] is False, i)
ai.ask_json = lambda *a, **k: {"topics": ["early_checkin", "question"], "safety": False, "refund": False,
                               "needs_repair": False, "move_guest": False, "repair_room": None,
                               "reply": "We would love to help. " * 3 + "Your room will be ready if possible, "
                                        "and the front desk will confirm details when you arrive today with us."}
i = understand.understand_message("Any chance we can get into the room a couple of hours early?", room=None)
check("topics: early_checkin without extra 'question'", i["topics"] == ["early_checkin"], i["topics"])
check("reply capped to ~200 chars", len(i["reply"]) <= 200, len(i["reply"]))
ai.ask_json = lambda *a, **k: {"topics": ["refund"], "safety": False, "refund": True, "needs_repair": False,
                               "move_guest": False, "repair_room": None,
                               "reply": "I am truly sorry that the bathroom was not what you expected and that your stay "
                                        "has been disappointing so far, we really do understand how frustrating this is. "
                                        "We value you as our guest very much and want to make this right for you."}
i = understand.understand_message("I want my money back.", room=402)
check("refund reply keeps manager line after capping", understand.MANAGER_LINE in i["reply"]
      and len(i["reply"]) <= 300, i["reply"])
ai.ask_json = orig


# 6. notice: Gemini busy -> fallback plan applied at once, then the AI plan replaces it when Gemini answers
from hotel import main as M  # noqa: E402
calls_n = {"n": 0}
real_un = M.understand_notice


def flaky(text, now, log=None, rooms=None, guests=None):
    calls_n["n"] += 1
    if calls_n["n"] <= 2:
        return understand.notice_rules(text)            # AI unavailable twice
    return {"summary": "ai plan", "empty_rooms": [203], "block_rooms": [203]}   # AI: only 203 (fallback said 202+203)


M.understand_notice = flaky
f = Fake(free=[204, 205, 301], staying={202: "G2", 203: "G3"},
         report=[bk("G2", "single", "07:00"), bk("G3", "double", "07:00")],
         events=[("08:05", "notice", {"text": "Rooms 202 and 203 must be closed and empty now."})], end=9 * 60)
op, calls, out = run(f)
M.understand_notice = real_un
check("notice fallback applied first", "planned by keyword rules" in out, out[-600:])
check("AI plan replaced the fallback", "replacing the fallback plan" in out and 203 in op.crisis.empty
      and 202 not in op.crisis.empty, op.crisis.describe())

print(f"\n{sum(1 for _, c in results if c)}/{len(results)} passed")
