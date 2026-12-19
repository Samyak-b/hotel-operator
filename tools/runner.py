"""Keep the operator running across days: when a day ends, start a fresh one that waits for the next day.
Each day's full console goes to logs/console-<stamp>.txt; this script prints one line per day event.
Run: python -u -m tools.runner"""
import datetime
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "logs"
LOGS.mkdir(exist_ok=True)
KEY = ("Day is running", "END OF DAY SUMMARY", "Traceback", "NOTICE at", "!! ", "Log: ")

while True:
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    console = LOGS / f"console-{stamp}.txt"
    print(f"[runner {stamp}] operator started, waiting for a day; console -> {console.name}", flush=True)
    with open(console, "w", encoding="utf-8") as out:
        p = subprocess.Popen([sys.executable, "-u", "-m", "hotel.main"], cwd=ROOT, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        for line in p.stdout:
            out.write(line); out.flush()
            if any(k in line for k in KEY):
                print(f"[runner] {line.rstrip()}", flush=True)
        code = p.wait()
    print(f"[runner] operator exited code={code} console={console.name}", flush=True)
    time.sleep(2)
