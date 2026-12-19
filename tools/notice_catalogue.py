"""Live check: Gemini plans for many kinds of mid-day notice. Run: python -m tools.notice_catalogue"""
import json
from concurrent.futures import ThreadPoolExecutor

from hotel.understand import understand_notice

ROOMS = json.dumps({101: "B1 (Ana Lee)", 102: "free", 103: "B3 (Tom Bell)", 104: "free, dirty", 105: "B5 (Kim family)",
                    201: "free", 202: "B7 (Will Jones)", 203: "B8 (Umar Gupta)", 204: "free", 205: "B9 (Arjun Rossi)",
                    301: "B10 (Hugo Ito)", 302: "free", 303: "free", 304: "B12 (Sara Diaz)", 305: "free, dirty",
                    401: "free", 402: "B14 (Olga Quinn)", 403: "free", 404: "free", 405: "free"})
GUESTS = json.dumps([{"booking_id": "B20", "guest": "Mr Tan", "room_type": "double", "status": "expected", "arrival_time": "15:00"},
                     {"booking_id": "B12", "guest": "Sara Diaz", "room_type": "double", "status": "in_house", "step_free": False}])
NOTICES = {
    "inspection": "A safety inspector is coming. Rooms 202 and 203 must be empty and clean at 16:51 and stay that way for one hour. Guests in those rooms need to be moved.",
    "leak": "Water is leaking from the ceiling in room 304. Move the guest out now; the room is closed for the rest of the day.",
    "floor power": "Power cut on floor 3 until 17:00. Nobody can stay on floor 3 until then.",
    "lift": "The lift is broken until 18:00. Guests who cannot use stairs must not be above floor 1.",
    "cleaner sick": "One of our two cleaners has gone home sick. Only one cleaner until the end of the day.",
    "no repair": "The repair person has an emergency elsewhere and is unavailable until 16:30.",
    "vip room": "VIP guest Mr Tan arrives at 15:00 and must be given room 405. Keep it free for him.",
    "group": "A wedding party is arriving at 17:00 and needs three double rooms kept free on the same floor.",
    "move named": "Sara Diaz has complained about the smell of paint. Please move her to another room as soon as possible.",
    "pest": "Bed bugs found in room 103. Move the guest, close the room and do NOT send cleaners in; a specialist will treat it.",
    "type change": "The sofa bed in room 305 is broken, so today it can only be sold as a double room.",
    "children rule": "The balconies on floor 4 are being repaired. Do not put any guests with children on floor 4 today.",
    "deep clean": "A guest on floor 2 had norovirus. All empty rooms on floor 2 must be cleaned again by 15:30.",
    "cancel": "Update: the safety inspection has been cancelled. Rooms 202 and 203 can be used normally again.",
    "slow system": "Our booking system is overloaded. Please make no more than 2 requests per second until 16:00.",
    "fire alarm": "Fire alarm fault on floor 2: move all guests on floor 2 to other floors by 15:00 while it is checked.",
}


def run(item):
    name, text = item
    return name, text, understand_notice(text, "13:45", None, ROOMS, GUESTS)


KEYS = ["deadline", "block_from", "block_until", "block_rooms", "block_floors", "unblock_rooms", "empty_rooms",
        "empty_floors", "move_only_step_free", "clean_rooms", "do_not_clean_rooms", "move_guests", "reserve",
        "reserve_types", "unreserve_rooms", "repair_rooms", "cleaners", "cleaners_until", "repair_available",
        "repair_until", "room_type_override", "avoid_floors_for", "max_requests_per_second", "cancel_previous",
        "guest_needs", "assign", "manual_steps"]
with ThreadPoolExecutor(4) as ex:
    for name, text, plan in ex.map(run, NOTICES.items()):
        short = {k: plan.get(k) for k in KEYS
                 if plan.get(k) not in (None, [], False, "", {}) and not (isinstance(plan.get(k), list) and
                 all(isinstance(x, dict) and not any(v for v in x.values()) for x in plan[k]))}
        print(f"\n## {name}\n{text}\n-> {json.dumps(short, ensure_ascii=False)}")
