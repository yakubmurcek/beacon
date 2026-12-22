# Review rules for Beacon

Read by Claude's Code Review, `/code-review` and Beacon's own merge gate (from the base branch). Project
context lives in CLAUDE.md; this file only says what a review reports.

## What counts as a real problem here
- A behaviour change with no test that fails without it, or a test that asserts nothing real.
- Anything personal or machine-specific in code, tests or docs: names, emails, hosts, machines, accounts,
  clients or paths that should come from `hub/settings.py` / `config.example.json` (pages get them from `/config.js`).
- A background job, loop, timer or agent that does not show on `/machines` or never alarms when broken; one that
  calls a model and does not show on `/ai`; a limit (hours, daily cap) copied instead of read live in `hub/limits.py`.
- A new code file under `hub/`, `client/`, `collector/` or `jobsearch/` that joins no feature in `web/features.json`.
- Colours, spacing, radii or timings outside `web/tokens.css`, a second skin, or a `:not(#x)` override.
- A page that loads more than its entry module, or JS that `tsc -p web` would reject.
- The nav edited anywhere but `scripts/nav.py`.
- New Czech UI text (English only).
- A secret, token or key in the diff, or a check loosened to pass.

## Do not report
- Formatting, import order and anything ruff, tsc or `scripts/check` already enforce.
- Generated files: page headers written by `scripts/nav.py`, lockfiles, screenshots.
- Style preferences with no effect on behaviour. At most three nits per review.
