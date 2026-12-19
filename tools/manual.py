"""Hand controls for use DURING a day (e.g. for the notice). Uses the same careful API client.

Run from the project root, in a second terminal:
  python -m tools.manual rooms                         # show every room
  python -m tools.manual bookings                      # show the booking report
  python -m tools.manual assign <booking_id> <room>    # give / move a guest
  python -m tools.manual clean <room>
  python -m tools.manual repair <room>
  python -m tools.manual reply <message_id> "<text>" <topic,topic> <true|false>
  python -m tools.manual block <room> [<room> ...]     # program stops using these rooms
  python -m tools.manual unblock <room> [<room> ...]
  python -m tools.manual set cleaners 1                # any control.json key
"""
import json
import sys

from hotel import config
from hotel.api import HotelApi

CONTROL = config.ROOT / "control.json"


def control_update(fn):
    c = json.loads(CONTROL.read_text(encoding="utf-8")) if CONTROL.exists() else {}
    fn(c)
    CONTROL.write_text(json.dumps(c, indent=2), encoding="utf-8")
    print("control.json =", json.dumps(c))


def main(argv):
    if not argv:
        print(__doc__); return
    cmd, args = argv[0], argv[1:]
    if cmd in ("block", "unblock"):
        rooms = [int(a) for a in args]
        def f(c):
            cur = set(c.get("blocked_rooms") or [])
            c["blocked_rooms"] = sorted(cur | set(rooms) if cmd == "block" else cur - set(rooms))
        control_update(f); return
    if cmd == "set":
        key, val = args[0], json.loads(args[1]) if args[1] not in ("null",) else None
        control_update(lambda c: c.__setitem__(key, val)); return
    api = HotelApi(log_name="manual")
    if cmd == "rooms":
        data = api.rooms()
        rooms = data.get("rooms", data) if isinstance(data, dict) else data
        print("hotel_time", api.hotel_time)
        for r in rooms:
            print(f"  {r.get('room')}  {str(r.get('type')):7} occ={r.get('occupied_by')}  "
                  f"clean={r.get('clean')}  cleaner={r.get('cleaner_inside')}")
    elif cmd == "bookings":
        print(json.dumps(api.bookings(), indent=1, ensure_ascii=False)[:20000])
    elif cmd == "assign":
        print(api.assign(args[0], int(args[1])))
    elif cmd == "clean":
        print(api.clean(int(args[0])))
    elif cmd == "repair":
        print(api.repair(int(args[0])))
    elif cmd == "reply":
        topics = [t for t in args[2].split(",") if t]
        print(api.reply(args[0], args[1], topics, args[3].lower() == "true"))
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
