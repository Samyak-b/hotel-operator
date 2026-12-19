# 02: Architecture

## 2.1 Shape of the system

The hotel's state lives on the vendor's server, and there are no webhooks. The program is therefore a **single-process control loop**, an *operator*, that reconciles its own model of the hotel with the API about every 0.8 s and acts on the difference.

```
            ┌──────────────────────────── every ≈0.8 s ────────────────────────────┐
            │                                                                       │
  OBSERVE                   REMEMBER                  DECIDE                    ACT
  GET /events (paged)  →  bookings, rooms,      →  notice plan + watchdog  →  POST /assign
  GET /rooms (1.2 s)       messages, repairs,       room allocation           POST /clean
  GET /bookings (40 s,     comment needs,           replies (safety first)    POST /repair
   all pages)              crisis rules             repairs, cleaning         POST /reply
            │                                                                       │
            └── every request and decision → logs/run-*.jsonl (replayable audit trail) ──┘

  Side channels:  ThreadPool → Gemini (comments, messages, notice)  ·  control.json (live human override)
```

**Why a polling loop:** a guest's patience is about 22 real seconds in practice, so a sub-second loop gives a wide safety margin. It also makes the system trivially restartable. On start it reads `/rooms`, replays events from 0, and rebuilds its memory.

**Why the LLM runs off the loop:** AI calls go to a thread pool. The loop never blocks on the model, and if an answer is late, a deterministic keyword fallback is used. The hotel never waits on the AI.

## 2.2 Modules

| Module | Responsibility | Key ideas |
|---|---|---|
| `hotel/api.py` | Talks to the legacy API | Global token bucket at **4 req/s** (under the 5 req/s cap). GETs retried with backoff. POSTs **not blindly retried**: they return `transient` / `uncertain` flags so callers can reconcile. All booking pages merged. Every call is a JSONL line |
| `hotel/main.py` | The operator loop and core decisions | Room allocation, pre-assignment, scarcity look-ahead, cleaning scheduler, repair dispatch, reply pipeline, status and summary |
| `hotel/crisis.py` | The mid-day notice | Plan → **standing rules** (closed rooms and floors with time windows, must-be-empty, must-be-clean-by, reservations, staff capacity, type overrides, floor rules by guest type) → **watchdog** every loop → **deadline self-check** |
| `hotel/understand.py` | Language understanding | Gemini prompts for comments, messages and notices. Keyword-rule fallbacks. **Output guardrails** (refund-promise stripping, move-promise stripping, topic normalisation, length cap) |
| `hotel/ai.py` | Gemini client | JSON response mode, temperature 0.1, hard deadline per call, retries on 429/5xx, **backup model** on overload |
| `hotel/util.py` | Shared helpers | Robust time parsing (`20:25`, `6:50pm`, `11am`), room maths |
| `tools/` | Operations and verification | Auto-restart runner, manual API CLI, fake hotel, test suites, live notice catalogue, cross-day log analysis |

## 2.3 How each scoring area is handled

### Rooms (30)
- **Suitability is a hard predicate:**
  - size ≥ booked size, and ≥ any size the comment requires
  - step-free ⇒ floor 1
  - the comment's floor constraints (required floor, min/max floor, avoided floors)
  - not closed or reserved by the crisis engine, not broken
  - free, clean, and no cleaner inside
- **Choice is a score**, lower is better:
  - the smallest type that fits
  - keep floor 1 for those who need it
  - follow floor preferences
  - a **scarcity penalty**: a room that a guest arriving in the next 6 hours has as one of only 1–3 acceptable options is protected
- **Timing:**
  - Guests arriving within 2 hours are **pre-assigned**, which the hotel honours at check-in.
  - Arrivals are confirmed in the same loop.
  - A waiting guest whose fitting room will be ready within **20 hotel minutes** waits for it. Only otherwise is the wish relaxed, to the *nearest* acceptable floor.
  - A guest at the desk may take a room held for a later guest. The later guest is re-planned.
  - Unknown bookings get the biggest room, preferably on floor 1, since that is safe whatever the booking turns out to need.

### Comments (15)
Every comment is parsed once, as soon as the booking is seen, into structured needs: `min_type`, `floor_required`, `min_floor`, `max_floor`, `avoid_floors`, `specific_room`, `near_guest`, `floor_preference`. The parser is Gemini, with a regex fallback that also covers ordinal phrasing such as "nothing above the second floor". A code-level safety net keeps a step-free signal even if the AI misses it.

### Cleaning (10)
Capacity is 2 (or whatever the crisis engine says). Only empty rooms are cleaned. Priority order:
1. rooms a crisis needs clean by a deadline
2. rooms close to their 4-hour limit
3. rooms that fit current demand
4. everything else

A failed dispatch backs off for 2 hotel minutes instead of being lost.

### Messages and repairs (20)
- **Pipeline:** classify → reply → side effects. Safety messages jump the queue.
- **Retries:** transient reply failures are retried with the *same* answer. Side effects (repair queueing) run exactly once.
- **Repairs:** dispatched safety first, then by deadline. A `409 busy until HH:MM` after a timed-out request is understood as *the request went through*.
- **No moves:** messages never cause room moves. See [decision D-03](03-decision-log.md).

### The notice (25)
1. The notice text plus a live snapshot of the hotel (rooms, occupants, arrivals) goes to Gemini, which returns a typed plan.
2. Code **normalises and validates** the plan:
   - A guest the notice doesn't name is never moved.
   - "Lift broken" restricts step-free guests only, and never closes floors for everyone.
   - Reserved rooms are never closed.
   - Times put in the wrong field are corrected.
3. `crisis.py` converts the plan into standing rules that the room, cleaning and repair logic all consult.
4. A **watchdog** re-applies them every loop: it moves anyone who ends up in a must-be-empty room and alerts on must-be-clean rooms that aren't clean yet.
5. A **self-check** 15 hotel minutes before the deadline prints `OK` or lists the problems.
6. If Gemini is down, keyword rules produce a conservative plan **immediately**. Gemini keeps being retried in the background, and its plan replaces the keyword plan when it arrives.
7. An operator can inject a corrected plan via `control.json` → `apply_plan` at any time.

## 2.4 Reliability measures for the legacy API

| Failure mode | Defence |
|---|---|
| Rate limit (5 req/s) | One token bucket at 4 req/s shared by every call |
| 503/504 on reads | Retry with backoff. Worst case, the next loop reads again |
| 504 on a write that actually succeeded | Writes are never blindly re-sent. State is reconciled from `/rooms`. Retries reuse the same room. `busy until` is read as proof of success |
| Duplicate or out-of-order events | De-duplicated by `event_id`. High-water mark on `seq` |
| Paginated, stale `/bookings` | All pages merged. Events override the report. An unknown arriving guest triggers an urgent refresh |
| Odd data (`6:50pm`, strings for numbers) | Defensive parsing. Each step is isolated, so a bad record can't crash the loop |
| Process crash or restart | Rebuilds from `/rooms` plus an event replay. `tools/runner.py` restarts it automatically |

## 2.5 Observability

- Every HTTP call and every decision (with its reason) is one JSON line in `logs/run-<timestamp>.jsonl`.
- The console shows a status line every 8 s, a banner for the notice, and an end-of-day summary.
- `tools/day_report.py` compares days to find recurring patterns and new edge cases.

## 2.6 Technology choices

| Choice | Why |
|---|---|
| Python 3.13 + `requests` | Fast to write and read. Ideal for automation glue. One dependency |
| Google Gemini (`gemini-3.5-flash-lite`, backup `gemini-flash-lite-latest`) | About 1 s latency with JSON mode. Measured faster and more available than larger models, which timed out or were unavailable |
| No framework, no database | One process, in-memory state, rebuildable from the API. Nothing to operate |
| JSONL logs | Append-only, greppable, replayable |
| `control.json` for overrides | A file is the simplest interface both a human and an AI agent can edit safely while the loop runs |

**Future scope:** a web dashboard over the JSONL log (live room board, SLA timers per message and repair, crisis status), and persistent state for multi-day operation.
