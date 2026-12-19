"""Small defensive parsing helpers (the API is an "old system": expect odd data)."""
import re

TYPE_RANK = {"single": 1, "double": 2, "family": 3}


def as_list(data, *keys):
    """Return the list inside a response, whatever it's called."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in keys:
            if isinstance(data.get(k), list):
                return data[k]
        for v in data.values():
            if isinstance(v, list):
                return v
    return []


def room_no(x):
    try:
        return int(str(x).strip())
    except (TypeError, ValueError):
        return None


def floor_of(room):
    return room // 100


def type_of(room):
    last = room % 10
    return "single" if last in (1, 2) else "double" if last in (3, 4) else "family"


def norm_type(t):
    t = str(t or "").strip().lower()
    for k in TYPE_RANK:
        if k in t:
            return k
    return None


def minutes(t):
    """Hotel time -> minutes since midnight. Accepts 'HH:MM', ISO datetimes, numbers."""
    if t is None:
        return None
    if isinstance(t, (int, float)):
        return float(t)
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\b", str(t), re.I)
    if m:   # 6:50pm, 1:45 PM, 11am
        h = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
        return h * 60 + int(m.group(2) or 0)
    m = re.search(r"(\d{1,2}):(\d{2})", str(t))
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def fmt(mins):
    if mins is None:
        return "--:--"
    mins = int(mins)
    return f"{mins // 60:02d}:{mins % 60:02d}"


def truthy(v):
    if isinstance(v, str):
        return v.strip().lower() in ("true", "yes", "1", "y")
    return bool(v)
