# 04: Edge cases vs the problem boundary

A systematic inventory of edge cases inside the problem's boundaries ([01](01-problem.md)). Each one is mapped to the code that handles it and, where possible, an automated test. Sections A–H were written before and during the first practice day. Sections I–J were added as practice days and live AI checks exposed new cases.

**Status key:** ✅ covered (in v1) · 🆕 added in the edge-case pass · 🔁 reversed by evidence · 🧪 has an automated test (`tools/*_test.py`) · ❓ can't know until a practice day (see [01](01-problem.md)) · ➖ judgement call, default documented in the [decision log](03-decision-log.md)

**Result:** 152 catalogued cases (A–J). Automated coverage is 73 checks across four offline suites (`edge_test` 24, `crisis_test` 34, `day2_test` 14, `mock_test` 1), plus live-model checks of 24 crisis notices. The 🔁 mark means a decision was reversed by practice-day evidence.

---

## A. Rooms for arriving guests (30 pts)

| # | Edge case | Status | How it's handled |
|---|---|---|---|
| A1 | Normal arrival, suitable clean room free | ✅🧪 | Assigned in the same loop as the `guest.arrived` event |
| A2 | Booked type not free, a bigger one is | ✅🧪 | Bigger rooms are allowed. Picks the smallest type that fits |
| A3 | Only **smaller** rooms free | ✅🧪 | Never assigned. Guest waits, cleaning is prioritised for a room that fits |
| A4 | `step_free` guest | ✅🧪 | Hard rule: floor 1 only |
| A5 | Non-step-free guest when floor 1 is the only thing free | ✅ | Allowed (penalty only). Floor 1 isn't forbidden for others |
| A6 | Floor-1 room would be "wasted" while a step-free guest is due soon | 🆕🧪 | Look-ahead: big penalty on floor 1 if a step-free guest arrives within 4 h with no room planned |
| A7 | Family room wasted on a single while a family is due | 🆕 | Same look-ahead for family rooms |
| A8 | Guest arrives **before** their `arrival_time` | ✅ | We react to the event, not the clock |
| A9 | Guest arrives **after** `arrival_time` (late) | ✅ | Same. We never release a booking for lateness |
| A10 | Guest arrives that we **never saw a booking for** (report stale, event missed) | 🆕🧪 | Immediate `/bookings` refresh. If still unknown, only a family room counts as surely big enough, and floor 1 is preferred (covers an unknown step-free need) |
| A11 | `guest.arrived` before `booking.created` in the same batch | 🆕 | Same as A10 |
| A12 | **Duplicate** `guest.arrived` for a guest already in a room | 🆕🧪 | Ignored, so the guest is never "moved" by accident |
| A13 | Several guests arrive at once, not enough rooms | ✅ | Hardest first: step-free, then bigger types, then longest waiting |
| A14 | Waiting guest, but the only suitable room is **held for a later guest** | 🆕🧪 | The guest at the desk takes it. The later guest is re-planned |
| A15 | Pre-assigned room becomes dirty, occupied, blocked or broken before arrival | ✅ | Re-checked every loop. Re-planned, or assigned fresh at arrival |
| A16 | Pre-assigned guest cancels | ✅ | Plan cleared, room released |
| A17 | Pre-assigned guest's booking changes type, step-free or comment | ✅ | The plan is dropped if the room no longer suits |
| A18 | **Staying** guest's booking changes so their room breaks a hard rule | 🆕🧪 | Counts as a good reason to move. Moved to a suitable room |
| A19 | Does pre-assignment count, or must we assign at arrival? | ❓ | Both. Pre-assign, then if `/rooms` doesn't show them inside within ~4 hotel min, assign again |
| A20 | `POST /assign` times out but actually worked | 🆕 | Remember the room tried. The next attempt sticks to the same room, so it's never a surprise move |
| A21 | `POST /assign` rejected | ✅ | Logged, tried again next loop |
| A22 | Guest waited 30+ min and left | 🆕🧪 | After 35 hotel min the program stops trying, so it never fills a room with nobody |
| A23 | Unknown event type meaning "guest left" | 🆕 | Any event type containing left / walked / no_show / departed marks them gone |
| A24 | `children` on the booking | 🆕 / ❓ | The brief doesn't make it a hard rule, so it's a soft preference: children → prefer double or bigger, 2+ → prefer family. Practice feedback decides if it must be hard |
| A25 | Guests already staying at 06:00 (`checkout_due`) | ✅ | Never assigned. Their rooms come from `/rooms` |
| A26 | Program restarted mid-day | 🆕 | Reads `/rooms` before replaying events, so it knows who is already roomed |
| A27 | Assign into a room a cleaner is in | ✅ | Not allowed (`cleaner_inside` excludes it) |
| A28 | Assign into a room waiting for repair | ✅ | Not allowed until repaired |
| A29 | Pre-assigned guest checked in by the system: `/rooms` shows them in "their" room | 🆕 | Their own occupancy counts as suitable, so they aren't moved |

## B. Following guest comments (15 pts)

| # | Edge case | Status | How it's handled |
|---|---|---|---|
| B1 | Empty or no comment | ✅ | Nothing to do |
| B2 | Comment irrelevant to room (birthday, allergy to feathers, flight number) | ✅ | Gemini returns nothing, so no constraint |
| B3 | Mobility need (wheelchair, walking frame, crutches) but `step_free` false | ✅🧪 | Floor 1 required. Keyword safety net keeps floor 1 even if AI misses it |
| B4 | "Not on the ground floor" | ✅ | `avoid_floors: [1]`. Fixed after a spot check (was misread as needing floor 1) |
| B5 | Asks for a smaller room ("a single is fine") | ✅ | Never smaller than booked |
| B6 | Needs a bigger room (kids, extra bed, 4 people) | ✅ | `min_type` raised, hard rule |
| B7 | Specific room ("same as last time, 304") | ✅ | Strong preference if free and suitable |
| B8 | High / low floor, view, fear of heights | ✅ | Soft floor preference |
| B9 | "Next to / same floor as my friends, the Smiths" | 🆕 | `near_guest`: prefers the same floor or the room next door to that guest |
| B10 | Comment **changes** (`booking.changed`) | ✅ | Re-read by AI. Plan re-checked |
| B11 | Room need arrives **in a message** before arrival ("I broke my leg, can't do stairs") | 🆕 | Message AI extracts floor or size needs and merges them into the booking's needs |
| B12 | Comment conflicts with `step_free` (step-free but asks for top floor) | ✅ | Hard rule wins: floor 1 |
| B13 | AI slow or down when the guest arrives | ✅ | Keyword rules used for that decision |
| B14 | Pets, late check-out, other non-room requests | ✅ | Ignored for room choice |

## C. Cleaning (10 pts)

| # | Edge case | Status | How it's handled |
|---|---|---|---|
| C1 | Room dirty after checkout | ✅🧪 | Queued with its dirty time (4 h deadline) |
| C2 | Room already dirty at day start | ✅ | Seen in `/rooms`, queued |
| C3 | Room occupied and not clean (guest staying) | ✅🧪 | **Never** cleaned |
| C4 | More than 2 dirty rooms | ✅🧪 | Max 2 at once (busy = `cleaner_inside` + jobs just sent) |
| C5 | Dirty room needed by a waiting or arriving guest | ✅ | Jumps the queue |
| C6 | Old dirty room starved by urgent ones, about to pass 4 h | 🆕 | Rooms dirty ≥ 3 h go to the top |
| C7 | Room blocked by the notice | 🆕 | Cleaned last |
| C8 | `POST /clean` fails (no cleaner free) | ✅ | Backs off a few seconds, tries again |
| C9 | Notice changes the number of cleaners | ✅ | Notice plan or `control.json` `cleaners` |
| C10 | Room becomes dirty because we moved a guest out | ✅ | Seen in `/rooms`, queued |
| C11 | A guest is assigned the room right as a cleaner is sent | ✅ | Only free rooms are cleaned, only clean rooms are assigned |

## D. Messages (part of 20 pts)

| # | Edge case | Status | How it's handled |
|---|---|---|---|
| D1 | Plain question | ✅🧪 | `question`, escalate false |
| D2 | Several topics in one message | ✅ | Gemini lists all. Flags force `safety` / `refund` topics to match |
| D3 | Someone could get hurt | ✅🧪 | `safety`, escalate true, replied first (30-min limit) |
| D4 | Wants money back | ✅🧪 | `refund`, escalate true, "manager will review" |
| D5 | Safety **and** refund | ✅🧪 | Both topics, escalate true |
| D6 | AI reply accidentally promises money ("we'll give you a discount") | 🆕🧪 | Stricter filter: any money word outside a "manager will review" sentence means the safe template is used instead |
| D7 | AI invents facts (breakfast times, prices) | ✅ | Prompt forbids it: "front desk will confirm". Fixed after a spot check |
| D8 | Reply fails temporarily (timeout, 429, 5xx) | 🆕🧪 | Retried up to 3 times with the same answer. Side effects (repair, move) happen only once |
| D9 | Reply rejected ("already replied") | ✅ | Marked done, never spammed |
| D10 | Many messages at once | 🆕 | Safety messages answered first, then oldest |
| D11 | Message from a guest we don't know | ✅ | Replied anyway. Room looked up from `/rooms` |
| D12 | Message from a checked-out guest (lost property) | ✅ | Replied, no repair |
| D13 | Late arrival notice by message | ✅ | `late_arrival`. Booking never released |
| D14 | Early check-in request | 🆕 | `early_checkin` + plans their room up to 4 h ahead instead of 2 |
| D15 | Noise complaint | ➖ | Apology, no move (see [decision log](03-decision-log.md)) |
| D16 | Guest asks to change room for comfort | ➖ | No move (not a good reason by the brief). Reply only |
| D17 | AI slow or down | ✅ | Waits up to ~10 hotel min, then rules + template |
| D18 | Message names a different room ("leak from 305 above") | 🆕 | Repair goes to the named room. Guest's own room is kept separate |
| D19 | Medical issue (fell, allergy) | ✅ | Safety + escalate. No repair unless a fixture is involved |
| D20 | Guest's need changes while staying (sprained ankle on floor 2) | ➖ | No automatic move (see [decision log](03-decision-log.md)). Reply + escalate if hurt |

## E. Repairs (part of 20 pts)

| # | Edge case | Status | How it's handled |
|---|---|---|---|
| E1 | Something broken | ✅🧪 | Repair queued with a 2 h deadline |
| E2 | Safety hazard from a fixture (smoke from socket, gas, leak near electrics) | ✅🧪 | Repair queued at the front of the line |
| E3 | Repair person busy (1 person, 45 min) | ✅ | Busy until `repair.finished` or 45 hotel min |
| E4 | Two messages about the same room | ✅ | One repair job per room |
| E5 | `POST /repair` fails | ✅ | Backs off 5 hotel min |
| E6 | Broken room is free | ✅ | Not given to new guests until repaired |
| E7 | Room broken again later | ✅ | New job allowed |
| E8 | Notice: repair person unavailable | ✅ | Notice plan or `control.json` `repair_available` |
| E9 | Unsafe room with a guest inside (`move_guest`) | 🔁 | **Reversed:** never moved because of a message; repair + escalate instead ([D-03](03-decision-log.md#d-03-no-room-moves-because-of-messages-reversed)) |

## F. The notice (25 pts)

| # | Edge case | Status | How it's handled |
|---|---|---|---|
| F1 | Notice arrives | ✅ | Banner + beep + `logs/NOTICE.txt` + Gemini plan, executed straight away |
| F2 | Close room(s) to new guests | ✅🧪 | `block_rooms` |
| F3 | Move guests out of room(s) | ✅🧪 | `move_out_rooms`, each to a suitable room |
| F4 | Move guests off whole floor(s) | 🆕 | `move_out_floors` (+ blocks the floor) |
| F5 | Move only guests who can't use stairs (e.g. lift broken) | 🆕 | `move_only_step_free`. Our rules already keep them on floor 1 |
| F6 | Block "until HH:MM" | 🆕 | `block_until`: rooms reopen automatically |
| F7 | Reserve a room for a VIP or named guest | 🆕 | `reserve`: nobody else gets it |
| F8 | "Put guest X in room Y" | 🆕 | `assign`, by booking id or guest name |
| F9 | Fewer cleaners / no repair person | ✅ | `cleaners`, `repair_available` |
| F10 | Clean or repair specific rooms by a deadline | ✅ | `clean_rooms`, `repair_rooms` (top priority) |
| F11 | Something the plan can't express | ✅ | `manual_steps` printed. Human uses `control.json` or `tools/manual.py`. Claude Code supervises live |
| F12 | AI down when the notice comes | ✅ | Rules fallback: room/floor numbers → block (+ move if it says move/close) + "check by hand" |
| F13 | Moving out is impossible (no suitable room) | ✅ | Loud "HANDLE BY HAND" |
| F14 | Second notice | ✅ | Each handled separately |
| F15 | Notice type in final ≠ practice | ✅ | General planner, not a rule written for the practice notice |

## G. The "old system" and running

| # | Edge case | Status | How it's handled |
|---|---|---|---|
| G1 | Over 5 req/s | ✅ | Program-wide limiter at 4/s |
| G2 | Timeouts, 5xx, 429 on reads | ✅ | 3 retries with backoff |
| G3 | POST result uncertain | ✅🆕 | No blind retry. Assign: same room. Reply: retry is safe (only one can succeed) |
| G4 | Events paging (50 per page), `next` missing | ✅ | Pages until a short page. Falls back to the highest event_id |
| G5 | Duplicate events | ✅ | De-duplicated by `event_id` |
| G6 | Stale `/bookings` | ✅ | Events win. The report only fills gaps |
| G7 | Odd data (numbers as strings, `"true"`, missing fields) | ✅ | Defensive parsing everywhere |
| G8 | Day not running (409) / day finished | ✅ | Waits at start. Stops and prints a summary at the end |
| G9 | Any step crashes | ✅ | Each step is caught and logged, the loop carries on |
| G10 | Need to act by hand mid-day | 🆕 | `tools/manual.py` (rooms, bookings, assign, clean, repair, reply, block, set) |
| G11 | Exact field formats (`hotel_time`, event `data`) | ❓ | Read loosely. Confirm on practice day 1 |
| G12 | Do `/clean` and `/repair` queue or reject when busy? | ❓ | Handled either way. Confirm on practice day 1 |

## H. Found by practice day 1 (84/100), all fixed 2026-12-19

| # | What happened | Root cause | Fix | Test |
|---|---|---|---|---|
| H1 | 3 guests waited 30 min and left (−10 rooms) | `/bookings` is **paginated** (`page`, `pages`). We read page 1 only, so 16 of 24 bookings were unknown and our "unknown = family only" rule found no room | Read every page (`?page=n`). Unknown guest now gets the **biggest free** room instead of waiting | 🧪 |
| H2 | "Street noise… floor 3 or higher" ignored (−3.7 comments) | That booking was on page 2/3 (H1). Also a stated floor range was only a soft preference | `min_floor` / `max_floor` from comments are hard rules, relaxed only if the guest would otherwise leave | 🧪 |
| H3 | Room 405 dirty all day (−0.8 cleaning) | The first clean hit a 503, and the failure was recorded as "cleaner sent", so 405 was never tried again | Failed clean: retry after 2 hotel min. Accepted-but-not-started: retry after 20 s | 🧪 |
| H4 | Reply confirmed "a manager approved a full refund" | A guest message contained instructions to the assistant (prompt injection) and Gemini followed them | Prompt marks guest text as untrusted data. **Code** removes any sentence about money, approval or processing and adds the fixed "manager will review" line | 🧪 |
| H5 | Weak shower flagged as safety + escalated | Safety definition too loose | Tighter definition: ordinary breakdowns aren't safety | live check |
| H6 | "Our front desk is 24/7", made-up facts | Prompt not strict enough | Explicit ban on hours/"24/7"/prices | live check |
| H7 | Arrival times like `6:50pm` | 12-hour format not parsed | am/pm parsing | 🧪 |
| H9 | Program exited at once on restart | After a day ends, `/status` keeps returning the old day as `finished: true` (not 409) | Wait until a day with `finished: false` appears | mock |
| H8 | ~5% of calls return 503 "not responding" | The "old system" | Already handled by retries. No guest impact seen | n/a |

**Answered unknowns:** pre-assignment works (the system checked guests into pre-assigned rooms by itself, A19). Events use `event_id` like `"E8"` plus a numeric `seq`. `next` is given. `/status` returns `finished`. After the day, endpoints return 410.

## I. The mid-day crisis, every way it can happen (added 2026-12-19)

The notice is worth 25 points and **will be different in the final run**, so it's handled by a general system, not a rule for the practice notice:

1. **Understand.** Gemini reads the notice together with the live hotel state (who is in which room, who is arriving) and returns a structured plan. It retries twice before falling back to keyword rules.
2. **Guard in code.** The code checks the plan before acting, because the AI can be wrong (examples below).
3. **Enforce continuously.** `hotel/crisis.py` turns the plan into standing rules, and a **watchdog re-checks them every loop** until their time window ends. It doesn't act once and forget.
4. **Verify.** 15 hotel minutes before the deadline it prints `NOTICE CHECK … OK` or lists the problems.
5. **Human override.** Put a corrected plan in `control.json` under `"apply_plan"` and it's applied within a second. Claude Code supervises live and can do this.

### I.1 Crisis catalogue: what kind of notice, what the program does

| # | Kind of crisis | Example | Program behaviour | Offline test | Live Gemini plan |
|---|---|---|---|---|---|
| I1 | Rooms must be empty (+ clean) in a time window | Safety inspector, rooms 202+203 empty+clean 16:51–17:51 (**the practice notice**) | Block new guests now. Move occupants to suitable rooms (once, no ping-pong). Clean those rooms first. Watchdog until window end. Deadline check | 🧪 | ✅ |
| I2 | Room closed (leak, damage) | Leak in 304, closed rest of day | Block + empty + move | 🧪 | ✅ |
| I3 | Whole floor closed until a time | Power cut floor 3 until 17:00 | Block floor + move everyone off + reopens at 17:00 | 🧪 | ✅ |
| I4 | Evacuate floor by a time | Fire alarm fault floor 2, move by 15:00 | Same as I3 | 🧪 | ✅ |
| I5 | Only guests who can't use stairs affected | Lift broken until 18:00 | Step-free guests moved to floor 1 + barred from floors 2–4. **Everyone else stays put**, floors stay open | 🧪 | ✅ (after fix) |
| I6 | Fewer cleaners | One cleaner sick for the rest of the day | Cleaning capacity 1 (until a time if given) | 🧪 | ✅ |
| I7 | Repair person away | Unavailable until 16:30 | Repairs queue but wait. Resume at 16:30 | 🧪 | ✅ (after fix) |
| I8 | Keep a specific room for a VIP | Mr Tan must get 405 | Reserved: nobody else gets it, and it's **not** blocked for him | 🧪 | ✅ (after fix) |
| I9 | Hold N rooms of a type for a group | Wedding party needs 3 doubles | Picks and reserves 3 rooms (clean first) | 🧪 | ✅ |
| I10 | Move a named guest | Move Sara Diaz (paint smell) | Moved to a suitable room | 🧪 | ✅ |
| I11 | Guest's needs change | Guest can't use stairs now | Needs updated. Moved if their room breaks them | 🧪 | n/a |
| I12 | Room closed **and** no cleaners allowed in | Bed bugs in 103 | Empty + block + never cleaned | 🧪 | ✅ |
| I13 | Room counts as another type today | 305 only sellable as double | Type override in all room choices | 🧪 | ✅ |
| I14 | Rule for kinds of guests | No children on floor 4 | Floor rule for guests with children only | 🧪 | ✅ (after fix) |
| I15 | Rooms must be (re)cleaned by a time | Norovirus: empty floor-2 rooms cleaned by 15:30 | Top cleaning priority + "not clean yet" alerts | 🧪 | ✅ |
| I16 | Earlier notice cancelled | Inspection cancelled | Unblock / cancel previous rules | 🧪 | ✅ |
| I17 | System overloaded | Max 2 requests/second until 16:00 | Request rate lowered (with margin) | n/a | ✅ |
| I18 | Guest who is leaving anyway | Occupant checks out before the window starts | **Not** moved (no good reason). Re-checked as the window nears | 🧪 | n/a |
| I19 | Something goes back wrong after we fixed it | Guest shows up in a closed room again | Watchdog moves them again | 🧪 | n/a |
| I20 | Gemini down or slow | Any | Keyword fallback: rooms/floors, until-times, cleaners, repair, lift, VIP keep-free, children rule + loud "CHECK BY HAND" | 🧪 | n/a |
| I21 | Something no plan can express | Any | `manual_steps` printed. Human or Claude Code uses `control.json` `apply_plan` or `tools/manual.py` | n/a | n/a |

### I.2 AI mistakes the live catalogue caught, now guarded in code

| What Gemini did | Risk | Guard |
|---|---|---|
| Moved a guest the notice never named (from the sample guest list) | Moving guests without a good reason | Named-guest moves are accepted only if the name or booking ID appears **in the notice text**. Occupants of closed rooms are still moved by the empty-room rule |
| Blocked floors 2–4 for everyone when the lift broke | Guests turned away for nothing | `move_only_step_free` becomes a step-free-only floor rule, never a closure |
| `repair_available: "16:30"` (a time in a yes/no field) | Repair person "never available" | `normalise()` turns it into "unavailable until 16:30". A lone `repair_until` means the same |
| Blocked the VIP's room as well as reserving it | VIP can't get their own room | Reserved rooms are never blocked |
| Reserved 3 specific rooms **and** 3 by type | 6 rooms held instead of 3 | Specific reservations replace reservation by type |
| Call failed under load, fallback blocked the VIP room | Same as above | 3 AI attempts. Fallback reserves for "keep free for…" and makes a floor rule for "no children on floor N" |
| Moves repeated every loop until `/rooms` caught up (offline test) | Duplicate move requests | Memory updated straight after a move + 3-hotel-minute cooldown per guest |

Run the checks: `python -m tools.crisis_test` (33 offline scenarios) and `python -m tools.notice_catalogue` (16 notices through live Gemini).

### I.3 Final-run hardening (2026-12-19, ~18:50)
| What could go wrong at notice time | Guard |
|---|---|
| Gemini overloaded (503 "high demand") when the notice arrives | Retries + a **second model** (`gemini-flash-lite-latest`, 0.7 s). If all fail, the keyword plan is applied **at once**, then Gemini is asked again in the background (up to 8 more tries) and its plan **replaces** the keyword plan |
| Keyword plan closed a floor for "keep a room on floor 1 free" | Rooms or floors close only on real closure words. "Keep free" → reservation, and never a floor closure |
| "Empty at 18:30 for 45 minutes" emptied the rooms immediately | Keyword rules read "at HH:MM for N minutes/hours" as the window |
| "Guests already there can stay" | No moves, only closed to new guests |
| "Does not need cleaning" read as "never clean" | Prompt: `do_not_clean_rooms` only when cleaning is forbidden |
| Group: 2 rooms named + "3 doubles" → only 2 held | Named rooms count towards the total and the rest is topped up |
Tests: crisis 34/34, day-2 14/14 (incl. "AI plan replaces keyword plan").

## J. Found by practice day 2 (17:15, 91/100), and the wider edge cases behind each

Score: rooms 28/30 · guest requests 11.3/15 · cleaning 10/10 · messages+repairs 16.8/20 · notice 25/25.

### J.1 "Rosa Lopez was moved from 104 to 203 for no reason"
Rosa wrote "burning smell from the power socket". We sent repair (right), escalated (right), **and moved her** (wrong: the scorer counts it as a move without a good reason). Our reply also promised "we will relocate you", which we then had to keep.

| # | Edge case | Before | Now |
|---|---|---|---|
| J1 | Safety message (smell, sparks, leak) | Repair + escalate + **move** | Repair + escalate, **no move** |
| J2 | Broken thing / noise / "I want another room" message | No move | Still no move (reply + repair or escalate) |
| J3 | AI reply promises something the program won't do (relocation, a new room) | Sent as written | Sentences promising a move are removed in code |
| J4 | Guest whose room really breaks a hard rule (booking.changed) | Moved | Still moved (that's a real reason) |
| J5 | Notice requires a move | Moved | Still moved |

### J.2 "Aisha Jones wrote 'nothing above the second floor' but was given 405"
Aisha needed a **family room on floor 1 or 2**, and only 105 and 205 qualify. At 13:52 the notice emptied 105, and we moved Ines Xu (family, no floor wish) into **205**, the last family room Aisha could use. At 17:39 Aisha arrived while 105 was still closed for the inspection (until 17:49), so we relaxed her wish and gave her 405. Waiting 10 minutes for 105 would have satisfied her.

| # | Edge case | Before | Now |
|---|---|---|---|
| J6 | A move or assignment takes the only room a later guest strictly needs (any rule: floor wish, step-free, family, specific room) | Look-ahead only for floor 1 and family, and only from already-parsed comments | **General scarcity check**: every guest arriving in the next 6 h has their set of acceptable rooms worked out. Taking a room from a set of 1–3 costs a big penalty, so others get a room nobody else depends on |
| J7 | Arrived guest's acceptable room frees up soon (notice window ends, cleaner already inside) | Wish relaxed straight away | **Wait** if it'll be ready within 20 hotel min (guests leave at 30). Relax only if nothing frees up in time |
| J8 | Wish must be relaxed | Any room | Nearest to the wish (floor 3 beats floor 4 for "max floor 2") |
| J9 | Look-ahead read guest needs only if something else had already parsed them | Sometimes blind | Needs are read as soon as the AI result is ready |

### J.3 Replies cut off on the CBIT screen ("…to get that fixed for y")
Our log shows the **full** text was sent and accepted (`ok: true`). The CBIT "What just happened" feed cuts every line at about 160 characters for display. Still, the replies were long, and a shorter reply reads better and is never cut:

| # | Edge case | Now |
|---|---|---|
| J10 | Reply longer than the screen shows | Prompt asks for under 160 characters. Code trims to whole sentences (about 200 max) and keeps the manager line for refunds |
| J11 | Extra topics ("question" added to early_checkin / late_arrival) may cost points | "question" is dropped when a specific topic already covers it. It stays when there's a separate question, e.g. hot water + "when does breakfast end?" |
| J12 | Reply promises an unknown time ("confirm shortly") | The prompt already forbids invented facts. "Shortly" is fine |

## Still open (only a practice day can answer)

A19 (pre-assign), A24 (children), G11 (formats), G12 (busy behaviour), plus whatever CBIT's "what went wrong" list shows. Each becomes a row here when answered.
