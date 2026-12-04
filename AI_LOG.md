# AI Usage Log

Running log of how AI tools were used, what I accepted, what I changed or
rejected, and how I verified the result. Summarized in the README.

## 2026-12-03 — Exercise breakdown and design brainstorming (Claude)
- **Asked:** Explain the assignment, walk through sample_scenario.json, and
  draft functional/non-functional requirements, clarifying questions, and
  assumptions.
- **Used:** Requirement list; distinction between controller-reported
  "applied" and telemetry-"confirmed"; list of data traps (duplicates,
  late/out-of-order records, supersession, missing ctl-008).
- **Changed/rejected:** _(fill in as I review the assumptions)_
- **Verified:** Traced every record in sample_scenario.json by hand against
  the proposed rules.

## 2026-12-03 — Project setup (Claude)
- **Asked:** Python project skeleton (pyproject.toml, venv, pytest, smoke test).
- **Used:** Project layout, pyproject.toml, editable install.
- **Corrected:** The AI-suggested smoke test opened `data/sample_scenario.json`
  with a path relative to the current working directory. It passed from the
  terminal but failed under IntelliJ's pytest runner, which runs from `tests/`
  (FileNotFoundError). Changed it to resolve the path from `__file__` so tests
  pass regardless of where they are run from.
- **Verified:** Test passes from both IntelliJ and the terminal (`pytest`).
