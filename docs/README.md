# Documentation: start here

Read in this order. Each document is self-contained, but they build on each other.

| # | Document | Read it to understand |
|---|---|---|
| 01 | [Problem](01-problem.md) | The business problem, the rules, how it is scored, and the constraints of the legacy API |
| 02 | [Architecture](02-architecture.md) | The control loop, the module boundaries, and how each scoring area is handled |
| 03 | [Decision log](03-decision-log.md) | Judgement calls in ADR style: context, decision, alternatives, evidence |
| 04 | [Edge cases](04-edge-cases.md) | The full edge-case inventory inside the problem boundary, mapped to code and tests |
| 05 | [Testing and results](05-testing-and-results.md) | Test strategy, the five practice days, root-cause analyses, and what each one changed |
| 06 | [AI design and safety](06-ai-design.md) | Where an LLM is used and where it is not. Guardrails, prompt-injection defence, degradation strategy |
| 07 | [About the author](07-about-the-author.md) | Who built this and how they approach operations automation |

**Summary for reviewers in a hurry.** The program is an autonomous operator for a simulated hotel day. Hard rules are code. Language understanding is an LLM, behind validation. The unknown mid-day crisis is handled by a plan-to-standing-rules engine with a watchdog and a self-check. Each failure found on a practice day was fixed generally and locked in with a regression test. Practice scores went 84 → 91 → 100 → 100. **Final run: 97/100**, with 25/25 on a kind of notice never seen in practice.
