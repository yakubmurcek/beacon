# Review

What a review of a Beacon change flags. `/code-review` reads this file from main.

## Important (blocks the merge)

- A correctness bug you can name: the input or state that goes wrong, with file:line.
- The change does something its description doesn't say, or doesn't do what it says.
- A behaviour change without a test that fails on the old code (CI's `scripts/fail_first.py` checks this too).
- A test weakened, skipped or deleted, or a check in `scripts/check` loosened, to get green.
- Anything personal or machine-specific in code, tests or docs: names, emails, hosts, accounts, clients, paths.
  These come from `hub/settings.py` and `config.example.json`.
- A colour, spacing, radius or timing that isn't from `web/tokens.css`, or a second skin in a page.
- A path named in `CLAUDE.md` or `.claude/` that no longer exists.
- Something that runs by itself and doesn't show on `/machines` (and `/ai` when it calls a model).

## Look hard at

- `hub/` auth, tokens and anything reading secrets.
- `client/task-agent` and `client/tasks`: merging, gating and closing tasks.
- `hub/store.py` schema and anything deleting rows.

## Skip

- Lockfiles and screenshots.
- What CI already checks: lint, types, formatting, layout.
- Style preferences: report as Nit only.

Report five findings at most, most important first.
