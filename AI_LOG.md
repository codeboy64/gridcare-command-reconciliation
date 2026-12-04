# AI Usage Log

Running log of how AI tools were used, what I accepted, what I changed or
rejected, and how I verified the result. Summarized in the README.

## 2026-12-03 — Design exploration (Claude)
- **How I used it:** Sparring partner to pressure-test my reading of the
  scenario and enumerate edge cases in the data before designing.
- **Kept:** Separating controller-reported "applied" from telemetry-
  "confirmed"; checklist of data anomalies (duplicates, late/out-of-order
  records, supersession, event-ID gap).
- **Changed/rejected:** _(fill in as I finalize decisions)_
- **Verified:** Traced each record in sample_scenario.json by hand against
  my final rules.

## 2026-12-03 — Project setup (Claude)
- **How I used it:** Generated the Python project skeleton (pyproject.toml,
  venv, pytest, smoke test).
- **Kept:** Project layout, pyproject.toml, editable install.
- **Corrected:** The AI-suggested smoke test opened `data/sample_scenario.json`
  with a path relative to the current working directory. It passed from the
  terminal but failed under IntelliJ's pytest runner, which runs from `tests/`
  (FileNotFoundError). Changed it to resolve the path from `__file__` so tests
  pass regardless of where they are run from.
- **Verified:** Test passes from both IntelliJ and the terminal (`pytest`).
