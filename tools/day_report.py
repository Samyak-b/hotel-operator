"""Compare practice days from logs/run-*.jsonl: what repeats (pattern) and what's new (edge cases).
Run: python -m tools.day_report [N most recent runs, default all]"""
import glob
import json
import sys
from collections import Counter


def load(path):
    rows = []
    for line in open(path, encoding="utf-8"):
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    return rows


def summarize(path):
    rows = load(path)
    s = {"path": path, "notice": [], "messages": [], "comments": set(), "errors": Counter(),
         "decisions": Counter(), "relaxed": [], "walked": [], "bookings": 0, "event_types": Counter()}
    seen = set()
    for r in rows:
        if r.get("kind") == "http":
            if r.get("status") not in (200, None):
                err = (r.get("response") or {}).get("error") if isinstance(r.get("response"), dict) else None
                s["errors"][f"{r.get('method')} {r.get('path')} {r.get('status')}: {str(err)[:60]}"] += 1
            resp = r.get("response") or {}
            if r.get("path") == "/events" and isinstance(resp, dict):
                for ev in resp.get("events") or []:
                    s["event_types"][ev.get("type")] += 1
                    d = ev.get("data") or {}
                    if ev.get("type") == "notice":
                        s["notice"].append((ev.get("occurred_at"), d.get("text") if isinstance(d, dict) else d))
                    if ev.get("type", "").startswith("message"):
                        s["messages"].append((ev.get("occurred_at"), d.get("text")))
                    if isinstance(d, dict) and d.get("comment"):
                        s["comments"].add(d["comment"])
            if r.get("path") == "/bookings" and isinstance(resp, dict):
                for b in resp.get("bookings") or []:
                    seen.add(b.get("booking_id"))
                    if b.get("comment"):
                        s["comments"].add(b["comment"])
        if r.get("kind") == "decision":
            s["decisions"][r.get("action")] += 1
    s["bookings"] = len(seen)
    return s


paths = sorted(glob.glob("logs/run-*.jsonl"))
paths = [p for p in paths if sum(1 for _ in open(p, encoding="utf-8")) > 200]
if len(sys.argv) > 1:
    paths = paths[-int(sys.argv[1]):]
days = [summarize(p) for p in paths]
for d in days:
    print(f"\n=== {d['path']}  bookings={d['bookings']}  events={dict(d['event_types'])}")
    for at, t in d["notice"]:
        print(f"  NOTICE {at}: {t}")
    print(f"  messages ({len(d['messages'])}):")
    for at, t in d["messages"]:
        print(f"    {at} {t}")
    print(f"  comments: {sorted(d['comments'])}")
    print(f"  decisions: {dict(d['decisions'])}")
    for e, n in d["errors"].most_common(8):
        print(f"  err x{n}: {e}")
if len(days) > 1:
    msg_sets = [set(t for _, t in d["messages"]) for d in days]
    com_sets = [d["comments"] for d in days]
    print("\n=== PATTERN across days")
    print(f"  messages in every day: {len(set.intersection(*msg_sets))} / ~{len(msg_sets[-1])}")
    print(f"  messages only in latest day: {sorted(msg_sets[-1] - set.union(*msg_sets[:-1]))}")
    print(f"  comments in every day: {sorted(set.intersection(*com_sets))}")
    print(f"  comments only in latest day: {sorted(com_sets[-1] - set.union(*com_sets[:-1]))}")
    print(f"  notices: {[d['notice'] for d in days]}")
