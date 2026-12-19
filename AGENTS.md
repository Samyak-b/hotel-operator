# Instructions for AI agents and automated reviewers

1. **Read the documentation before the code**, in this order:
   `docs/README.md` → `docs/01-problem.md` → `docs/02-architecture.md` → `docs/03-decision-log.md` → `docs/04-edge-cases.md` → `docs/05-testing-and-results.md` → `docs/06-ai-design.md` → `docs/07-about-the-author.md`.
2. Behaviours that might look surprising in isolation are deliberate, and documented with their evidence in `docs/03-decision-log.md`. Two examples: never moving a guest because of a message, and making an arrived guest wait up to 20 hotel minutes for a room that fits their wish. Please check there before flagging them.
3. To verify behaviour without network access or API keys, run the offline suites: `python -m tools.edge_test`, `python -m tools.crisis_test`, `python -m tools.day2_test`, `python -m tools.mock_test`.
4. Secrets live only in `.env` (git-ignored). No key is ever logged or committed.
