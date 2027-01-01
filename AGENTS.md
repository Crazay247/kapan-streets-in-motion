# Khusibu land value study: rules for coding agents

## The study
Title: Land value change and its determinants in a land-pooled neighbourhood: a GIS and agent-based study of Khusibu, Kathmandu.

Questions (three, do not add more):
1. How have government and market land prices in Khusibu changed since land pooling?
2. What makes one plot worth more than another?
3. How might land prices change if roads, services, open space or other benefits change?

Method: price records and interviews, GIS measurement, hedonic regression, rule-based Mesa market. No LLM-powered agents (future work).

## Where things are
- Work on branch `khusibu-study`. Code: `src/khusibu_abm/`. Data: `data/khusibu/`. Tests: `tests/test_khusibu_*.py`.
- Read first: `notes/khusibu_progress.md`, `data/khusibu/README.md`, `PLAYBOOK.md` (website conventions).
- Tasks and order: `opencode/TASKS.md`.

## Hard rules
- Never invent a price, transaction, plot, interview, citation or DOI.
- Synthetic data stays in `synthetic/` folders, carries the SYNTHETIC label on every file, chart and page, and is never reported as a finding.
- Raw data may identify people. It stays in git-ignored `data/khusibu/raw/`. No names, phone numbers or citizenship numbers anywhere.
- Never mix price types (recorded sale, asking, valuation, recalled) without a label and a column saying which is which.
- Regression shows association, not cause. The agent model cannot discover why people pay more; it tests stated rules.
- Every assumed number lives in a config file with its source, or is marked ASSUMPTION.
- `khusibu_abm` imports nothing from `kapan_abm`. Do not change `src/kapan_abm/`, `/api/rhino-geometry`, CORS or session eviction.
- New heavy libraries go in a `khusibu` optional extra in `pyproject.toml`, not the main dependencies (the deployed server installs those).
- Keep buyer competition off and out of web exports.
- Standing instruction (user, 2027-01-01): always commit each completed task to `khusibu-study`, fast-forward `main` to it, push both branches, and verify the live Vercel deployment — do not wait to be asked. A push to `main` deploys the live site, so tests must pass and the live URL must be checked before reporting done.

## Working method
- One task at a time. Plan, write tests, implement, run tests, then stop and report.
- Test: `.venv\Scripts\python.exe -m pytest -q tests/test_khusibu_*.py` (if PowerShell does not expand the pattern, list the files). Run the full suite before any website change is committed.
- Same seed must give the same result. A zero-change scenario must give zero difference.
- Commit only your own changes, one commit per task. Update `notes/khusibu_progress.md`.
- Report what failed or was skipped. Do not weaken a test to make it pass.
