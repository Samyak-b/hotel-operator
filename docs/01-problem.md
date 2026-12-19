# 01: The problem

## 1.1 In one paragraph

Write a program that **runs a 20-room hotel by itself for one hotel day (06:00–22:00)**. During the day, guests book, cancel, arrive, check out, and send free-text messages. The program observes all of this through a REST API and decides, continuously:
- which room each guest gets
- which room gets cleaned next
- when to send the single repair person
- how to answer each message

Around midday an **unannounced crisis notice** arrives in plain English, with a deadline. It is different in the final run than in practice. Any tools are allowed, including AI at runtime, and the operator may intervene by hand during the day.

This is a realistic model of **operations automation**: an always-on agent that turns a stream of business events into correct, timely actions under hard constraints, unreliable infrastructure and ambiguous human input.

## 1.2 Time

| | Practice | Final |
|---|---|---|
| Real duration | ≈ 12 min | ≈ 30 min |
| 1 hotel hour | ≈ 45 real seconds | ≈ 1 min 52 s |
| 30 hotel minutes (guest patience) | ≈ 22 s | ≈ 56 s |
| Attempts | unlimited | **one** |
| Guests, messages, notice | sample | **different** |

At practice speed, a guest without a room walks out in about **22 real seconds**. That sets the program's reaction-time budget.

## 1.3 The hotel

- 20 rooms, 4 floors, 5 rooms per floor. Room `304` is floor 3, position 4.
- The last digit gives the type: `1–2` single (8 rooms), `3–4` double (8), `5` family (4). Size order: single < double < family.
- A guest may be given a **bigger** room than booked, **never a smaller one**.
- `step_free` guests **must** be on floor 1. Only 5 rooms qualify, so floor 1 is a scarce resource.

## 1.4 Rules and scoring (100 points)

| Area | Points | Rule | Hard numbers |
|---|---|---|---|
| Rooms for arriving guests | 30 | Every arriving guest gets a **free, clean, suitable** room | Without one, the guest waits 30 hotel minutes, then leaves |
| Following guest comments | 15 | If a booking comment changes which room suits the guest, follow it | e.g. "My father uses a wheelchair" ⇒ floor 1 |
| Cleaning | 10 | A vacated room is dirty and must be cleaned **within 4 hours**. Never clean a room with a guest in it | 2 cleaners, 30 min per room |
| Messages and repairs | 20 | Reply within **2 h** (**30 min** if someone could get hurt). Send repair for broken items within 2 h | 1 repair person, 45 min per job. One reply per message |
| The notice | 25 | Deal with it before its deadline | Unknown in advance |
| All areas | | **Don't move guests without a good reason** | |
| All areas | | **Never promise money back.** `escalate = true` if the guest wants money back or someone could get hurt | |

Reply topics (all that apply): `room_problem`, `noise`, `late_arrival`, `early_checkin`, `refund`, `lost_property`, `safety`, `question`.

## 1.5 The API: a deliberately unreliable legacy system

Base: `https://ai-interview.azzurrohotels.com/api/hotel/v1`. Auth: `Authorization: Bearer <key>`. **Max 5 requests per second.** The brief warns: *"It is an old system, so treat it with care."*

| Endpoint | Purpose | Quirks found in practice |
|---|---|---|
| `GET /status` | Is the day running? | 409 before a day starts. After it ends, still 200 with `finished: true` |
| `GET /rooms` | Live room state: `occupied_by`, `clean`, `cleaner_inside` | The source of truth. No "broken" field, so broken rooms are tracked by the program |
| `GET /bookings` | Booking report | **Paginated** (`page`/`pages`) and **refreshed only hourly**, so it can be stale |
| `GET /events?after=N` | Event stream, at most 50 per call | **Duplicate delivery**: the same `event_id` can arrive again under a new `seq` |
| `POST /assign` | Give a booking a room. **If the guest is staying, this moves them** | "The system does not check whether your choice makes sense." All validation is on us |
| `POST /clean`, `POST /repair` | Dispatch staff | `409 busy until HH:MM`. A 504 timeout may still have succeeded |
| `POST /reply` | Answer a message, **once** | |

Across all calls, about **5% fail transiently** (503 *"not responding"*, 504 *"took too long"*). Times arrive both as `20:25` and as `6:50pm`.

## 1.6 What "good" looks like

1. No guest ever walks out, and none is given an unsuitable room.
2. Free-text wishes ("nothing above the second floor") are honoured as hard constraints when possible, and relaxed minimally when not.
3. Cleaning keeps up with demand and never enters an occupied room.
4. Every message gets one fast, accurate, safe reply. Nothing is invented, no refund is promised, and the program can't be tricked into either.
5. The crisis is understood, acted on before its deadline, and **kept** true for its whole window.
6. Guests are never moved without a reason the scorer accepts.
