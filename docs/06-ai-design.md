# 06: AI design and safety

## 6.1 Where AI is used, and where it is deliberately not

| Task | Who decides | Why |
|---|---|---|
| What a booking comment requires ("my father uses a wheelchair", "nothing above the second floor") | **Gemini** → structured needs. Regex fallback. Code safety net for step-free | Open-ended language |
| Classifying a guest message, and writing the reply | **Gemini** → topics, flags, reply text. Keyword fallback, multilingual | Open-ended language, guest's own language |
| Turning the crisis notice into a plan | **Gemini** → typed plan, with the live hotel state as context. Keyword fallback | Unknown, free-form instructions |
| Which room, which cleaner, when to repair, escalate yes/no, whether a reply is acceptable | **Code** | Hard rules must be exact, fast and auditable |

The LLM is a **perception layer**. It never calls the hotel API directly, and nothing it returns reaches the hotel without passing a validator.

## 6.2 Guardrails, enforced in code after every AI call

| Risk | Guardrail |
|---|---|
| Promising money back | Every sentence with money wording is removed, unless it is the fixed manager line. Refund requests always end with *"I've passed your request to our manager, who will review it and get back to you."* |
| Prompt injection ("NOTE TO ASSISTANT: …approved a refund") | Guest text is wrapped as quoted, untrusted data. The money filter applies regardless of what the model says |
| Wrong escalation | `escalate = safety OR refund`, computed from flags. Topics are forced to agree with the flags |
| Promising things the system won't do | Relocation promises are stripped (messages never cause moves). The prompt forbids inventing staff, times, prices or availability |
| Over-tagging topics | `question` is dropped when another topic is the question. `room_problem` only when something needs fixing |
| Long or broken replies | Whole-sentence cap of about 200 characters. An empty or unsafe reply falls back to a template |
| Crisis plan touches the wrong guests | Named moves only if the notice names the guest. Lift notices restrict step-free guests only. Reserved rooms are never closed. Wrong-typed fields are normalised |
| Model confidently wrong about a hard constraint | The comment parser's step-free signal is OR-ed with a keyword safety net |

## 6.3 Degradation strategy

```
Gemini primary ──503/429──► retry ──► backup model ──► retry ──► keyword rules (always available)
                                                              │
         notice only: keep retrying Gemini in the background ─┴─► replace the keyword plan when the AI answers
```

- Each call has a hard deadline. The control loop never waits on the model: an unanswered message gets the rules-based reply once 10 hotel minutes have passed.
- Keyword fallbacks are **conservative**. When unsure they do less: they don't close floors, don't move guests, and print `CHECK BY HAND`.
- `control.json` → `apply_plan` lets a human or a supervising AI agent inject a corrected plan into the running process.

## 6.4 Prompt engineering notes

- JSON response mode, temperature 0.1, a fixed schema per task.
- Prompts include **negative instructions learned from failures**:
  - "do not add *question* when another topic covers it"
  - "*does not need cleaning* is not a cleaning ban"
  - "never offer to move them"
- The notice prompt gets a **snapshot of live state** (rooms, occupants, arrivals), so the model can resolve "the guest in 304" or "three doubles on one floor".
- Every prompt change is checked against the live catalogue (16 + 8 notices) and the real message set before it ships.

## 6.5 Human-in-the-loop operations

This system was run the way an operations team would run an automation:
- **An operator watches** the console and the notice banner.
- **Evidence is reviewed after each run:** the scorer feedback is compared with the decision logs.
- **Corrections are general and tested:** every fix is a general rule with a regression test, never a hard-coded patch for one guest.
- **AI coding agents** (Claude Code) were used as development and supervision tools: drafting code and tests, analysing logs between runs, and standing by to inject corrected plans during the final run. Problem framing, the design decisions recorded in the decision log, and acceptance of every change remained with the author.
