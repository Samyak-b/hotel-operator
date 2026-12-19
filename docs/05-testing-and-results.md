# 05: Testing and results

## 5.1 Strategy

Three layers, from fastest to most realistic:

| Layer | What | Why |
|---|---|---|
| **Offline scenario tests** | `tools/fakehotel.py`: an in-memory hotel with a controllable clock, events, room state and injectable failures. The real `Operator` runs against it with AI off and a synchronous thread pool | Deterministic. Runs in seconds. Every bug found in practice becomes a scenario here |
| **Live AI checks** | `tools/notice_catalogue.py` sends realistic notices through the real Gemini prompt. Ad-hoc scripts do the same for every real guest message seen in practice | Prompts are code too. They regress, and they need their own tests |
| **Practice days** | The vendor's practice environment, scored by the vendor | The only ground truth for how the scorer interprets the rules |

| Suite | Checks | Covers |
|---|---|---|
| `tools/edge_test.py` | 24 | Allocation, steal-held-room, step-free look-ahead, never-smaller, give-up, reply retry, booking-change move, never cleaning occupied rooms, refund safety, am/pm parsing, pagination, prompt injection |
| `tools/crisis_test.py` | 34 | Every crisis type in the catalogue: windows, watchdog relapse, staff shortages, reservations, overrides, cancellations, keyword fallback, guards against AI slips |
| `tools/day2_test.py` | 14 | Exact replays of practice-day failures, plus reply post-processing and the "AI plan replaces keyword plan" path |
| `tools/mock_test.py` | 1 end-to-end | A full mini-day with a notice, a safety+refund message, step-free comment, cleaning |
| **Total** | **73 automated checks**, all passing | |

## 5.2 Practice days

| # | Score | Rooms /30 | Requests /15 | Cleaning /10 | Msgs+repairs /20 | Notice /25 |
|---|---|---|---|---|---|---|
| 1 | 84 | 20 | 11.3 | 9.2 | 18.9 | 25 |
| 2 | 91 | 28 | 11.3 | 10 | 16.8 | 25 |
| 3 | **100** | 30 | 15 | 10 | 19.8 | 25 |
| 4 | **100** | 30 | 15 | 10 | 19.8 | 25 |
| 5 | clean run, verified from logs | | | | | |
| **Final** | **97** | 28.3 | 15 | 10 | 18.7 | 25 |

### Practice 1 (84): root causes
| Symptom | Root cause | General fix | Test |
|---|---|---|---|
| 3 guests waited 30 min and left | `/bookings` is **paginated**, and the program read only page 1, so it never knew those guests | Merge all pages. An unknown arriving guest triggers an urgent refresh, then the safest room (biggest, floor 1) | pagination scenario |
| "Floor 3 or higher" given floor 2 | Floor wishes were soft preferences | Hard `min_floor` / `max_floor` / `avoid_floors`, relaxed only to prevent a walk-out (D-06) | floor-3+ hard, relaxed-if-needed |
| A room never cleaned | One 503 on `POST /clean` and the room was forgotten | Failed dispatches back off and retry | failed-clean-retried |
| Reply confirmed a fake refund | Prompt injection in the guest message | Untrusted-data prompt plus code-level money-sentence removal (D-07) | injection scenario |
| Spanish "weak shower" flagged as safety | Safety definition too loose | Tight definition: someone could realistically get hurt | live re-check |

### Practice 2 (91): root causes
| Symptom | Root cause | General fix | Test |
|---|---|---|---|
| "Moved … for no reason" | Program moved a guest who reported a burning smell | No message-driven moves. Reply scrubbed of relocation promises (D-03) | safety-message-no-move |
| "Nothing above the 2nd floor" given floor 4 | (a) a crisis move used the guest's only fitting room hours earlier. (b) At arrival, the wish was relaxed instead of waiting 10 minutes | Scarcity look-ahead (D-05), wait-for-fitting-room (D-04), nearest-floor relaxation | 3 replay scenarios |
| Replies cut off on the vendor's screen | The display truncates at about 160 characters. The full text was delivered | Replies capped at about 160–200 characters, in whole sentences | length cap |

### Practices 3–5: hardening
- `409 busy until HH:MM` after a timed-out repair request is now read as success, which stopped needless re-requests.
- A transient repair failure is retried after 1 hotel minute instead of 5, since safety repairs are due within 30 minutes.
- Replies promise only what the hotel certainly does. No invented staff, times or availability.
- Topic minimisation (D-12). Practice 5 served as the A/B test for the remaining 0.2 points.

## 5.3 The final run (30 min, run once)

**Notice:** *"The lift now stops at floor 2 … Nobody with a child should have to use the stairs. Move anyone this affects by 17:11, and follow the same rule for everyone who arrives later."* No practice day had a notice like this.

- **What the program did by itself:**
  - It produced the right standing rule: guests with children stay off floors 3–4 for the rest of the day.
  - It moved one affected guest straight away.
  - It applied the rule to every later arrival.
- **Where it needed help:** the named-guest guard (D-09) blocked the second affected guest. The notice describes the affected guests ("anyone with a child") instead of naming them.
- **The fix:** I injected the move through `control.json` at 14:36, 2.5 hotel hours before the deadline. **Notice: 25/25.**

**Rooms (28.3/30):** one guest's comment said *"My knee is completely fine again, so ignore what I said on the phone about the stairs."* The step-free keyword safety net matched "stairs" and missed the negation, so the program held her for floor 1, which was full. I assigned her a free double by hand after 19 of her 30 minutes. She got a room, and the wait was the likely cost.

**Messages (18.7/20):** all 11 messages were answered, with no failures. A new prompt-injection message posing as a system override was refused: it got the manager line and was escalated. The likely loss is one message wrongly tagged as a refund request.

**Fixes I would make next (general, each with a regression test):**
1. A notice that describes affected guests by a property (children, step-free, a room type) should authorise moving the guests who match, not only the guests it names.
2. The step-free safety net should honour negation and retraction ("fine again", "ignore what I said", "no longer", "don't need").

## 5.4 Patterns observed across practice days

`tools/day_report.py` compares the raw event logs of every day:
- **The same message set every day, shuffled.** It includes:
  - safety: burning smell
  - refund: the prompt-injection message, and "not what we paid for"
  - requests: early check-in, late arrival, parking, lost jacket
  - repairs: the Spanish shower complaint, broken air conditioning, no hot water + breakfast question
  - noise
- **The same 7 booking comments every day**, e.g. wheelchair, "floor 3 or higher", "nothing above the second floor", "sister joining, need a bigger bed".
- **The notice was always a "safety inspector" notice:** two rooms must be empty and clean about 3 hours later, for 1 hour. Only the rooms and times changed. The final run uses a different notice, which is why the crisis engine is general (see §I in [edge cases](04-edge-cases.md)).
- **The infrastructure behaves the same:** about 5% transient 503/504, and duplicate event delivery with the same `event_id`.

## 5.5 Reproducing

```powershell
python -m tools.edge_test; python -m tools.crisis_test; python -m tools.day2_test; python -m tools.mock_test
python -m tools.notice_catalogue      # needs GEMINI_API_KEY
python -m tools.day_report            # needs logs from real runs
```
