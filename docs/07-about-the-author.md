# 07: About the author

**GitHub:** [Samyak-b](https://github.com/Samyak-b) · applying for **Full-Stack Developer, AI Automation & Business Operations** at CBIT PTE LTD.

## What this project says about how I work

Each point below links to evidence in this repository.

- **I start from the business problem, not the code.** Before writing any code I wrote down the problem, the scoring, the time maths (a guest's patience is 22 real seconds) and the risks ([01](01-problem.md)). Then I designed the architecture ([02](02-architecture.md)). Rooms and the notice are 55% of the score, so they got the most engineering.
- **I treat AI as a component with a contract, not magic.** The LLM reads language. Code owns every hard rule and validates every AI output ([06](06-ai-design.md)). When the model was tricked by a prompt-injection message, I fixed it in code so it can't happen again, whatever the model does ([D-07](03-decision-log.md#d-07-untrusted-guest-text-and-code-enforced-refund-policy)).
- **I iterate on evidence.** Each practice day's scorer feedback was traced to a root cause in the logs, fixed generally, and locked in with a regression test. 84 → 91 → 100 → 100 ([05](05-testing-and-results.md)).
- **I change my mind when the data says so.** My first rule for unsafe rooms (move the guest) looked sensible and was wrong for the business. I reversed it and kept the reversal on record ([D-03](03-decision-log.md#d-03-no-room-moves-because-of-messages-reversed)).
- **I design for unreliable systems.** Rate limiting, idempotent retries, reconciling writes that time out yet succeed, de-duplicating events, merging paginated stale reports ([02 §2.4](02-architecture.md#24-reliability-measures-for-the-legacy-api)). That's what integrating with real business systems looks like.
- **I plan for the unknown.** The crisis notice couldn't be known in advance, so I built a general engine, catalogued 21 kinds of crisis, tested them offline and against the live model, and added a human override for whatever is left ([04 §I](04-edge-cases.md)).
- **I document for the next person, human or AI.** Decisions are recorded with alternatives and evidence. The repo has an `AGENTS.md`, so AI reviewers and coding agents start from the docs.
- **I use AI tools to move fast, and stay accountable for the result.** I used AI coding agents throughout (drafting, testing, log analysis, live supervision), while owning the problem framing, the trade-offs and the acceptance of every change.

## Why this role

Operations automation is about turning messy, real-time business signals (bookings, complaints, staff limits, emergencies) into correct, auditable actions. This assignment is a small version of that job, and it is the kind of work I want to do every day: connecting legacy systems, putting AI where it adds judgement, keeping hard rules in code, and measuring whether the business outcome actually improved.

## What I would build next for a real hotel group

1. **Live operations dashboard:** room board, SLA timers for messages and repairs, and crisis status, driven by the existing JSONL event log.
2. **Multi-property operator:** the same engine per hotel, with persistent state and shared staff pools.
3. **Learning from outcomes:** guest satisfaction and complaint resolution fed back to tune allocation weights and reply style.
4. **Approval workflows:** human sign-off for high-impact actions (moves, refunds) through Slack or WhatsApp, with the AI drafting and humans deciding.
