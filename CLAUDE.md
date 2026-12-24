# Beacon

A one-person hub for a studio run by AI agents: tasks, decisions, usage, machines and results in one web app
(Python standard library server in `hub/`, plain JS pages in `web/`, collectors in `collector/`, agent CLIs in `client/`).
`docs/reference.md` has the architecture, the APIs and how to run it; `README.md` is the short front page.

Before any work here, read `~/.config/beacon/notes.md` when it exists: the deployment owner's own notes (who uses
the hub, how it must look and read, past decisions). They win over defaults; they are kept outside the repo.

## Rules

- Nothing personal or machine-specific in code, tests or docs: names, emails, hosts, machines, accounts, clients
  and paths come from the settings (`hub/settings.py`, `config.example.json`; pages get them from `/config.js`).
  Tests run on `config.example.json` only.
- The nav lives only in `scripts/nav.py`: edit it there and run it; it rewrites every page's header (and the
  header copies in the sibling budget and Lighthouse checkouts, when present).
- Several sessions edit this repo at once: work in a worktree (`git worktree add ../beacon-<topic>`), rebase on
  `origin/main` right before pushing, never touch another session's uncommitted files, pick a free port for a local server.
- Deploy: the server's checkout is the live app. `git pull --rebase` there; `web/` shows on reload, `hub/` changes
  need a restart of the hub's service.
- Check: `scripts/check` is the one check (lint, types, ratchets, tests, layout); the pre-push hook runs `--fast`, and so does the end of every turn that leaves uncommitted changes (`.claude/settings.json` Stop hook).
  For a small change run its own tests (`python3 -m unittest tests.test_<area>`), then push its branch. Screenshot web changes
  at 390 px and desktop and look at them before calling them done.
- Merge: every change is a short branch and one PR into `main`, titled `type(scope): summary` (feat, fix, refactor, docs,
  test, ci, build, chore, perf, revert); squash merge. Handed over with `tasks ready`, never merged by its author; one
  touching a `deny_paths` entry in `.agent/automerge.json` waits for the owner, and the gate says so on its task.
  The gate merges 9-21 with no daily cap (his call 2026-12-15); a fix the hub needs at night waits for his own merge.
- Instructions name only files that exist: `scripts/instructions_check.py` fails the check on a stale path here or in
  `.claude/`, and the nightly run reads the owner notes and memories too. Rename a file → fix the lines naming it.
- Repo rules (ruleset, required checks, gate file): `scripts/repo-standard apply|check` (docs/reference.md).
- Look: colours, spacing, radii and timings only from `web/tokens.css` (both themes); shared parts in `web/app.css`,
  no second skin or `:not(#x)` override (`tests/test_design.py` fails on both).
- English only: add no Czech UI lines (docs/reference.md "Czech").
- Pages are ES modules: a page's HTML lists only its entry module, which imports the shared ones (`web/shared.js` …);
  `tsc -p web` (JSDoc types, `web/tsconfig.json`) checks every import and type.
- Anything that runs on its own (loop, timer, agent) must show on `/machines` and alarm when broken; one that calls
  a model also shows on `/ai`. When it may act shows too (its hours and daily caps, on the Jobs tab): read live in
  `hub/limits.py` from the file the job reads; `tests/test_limits.py` flags a new one in the hub or the task agent.
- Bulk model runs (evals, labeling): the cheapest model that works and a hard cap.
- A view he asks to see in Beacon is a place in the nav (`scripts/nav.py`); its numbers are also a Labs source (`hub/labs.py`) he can ask about.

## Map

| What | Where |
|---|---|
| Architecture, APIs, collectors | `docs/reference.md` (`README.md` is the front page) |
| The Week page: done, open and waiting on him from the session transcripts (ai-corpus) and tasks | `hub/week.py`, docs/reference.md "Week" |
| Every session ending as a card in the Decisions feed (hook, tap back into the session, nightly backstop) | `hub/endings.py`, docs/reference.md "Endings" |
| Deployment settings and what reads them | `hub/settings.py`, `config.example.json` |
| Outdated copies on any machine (checkouts, files, tool versions, dead hooks) | `hub/freshness.py`, docs/reference.md "Outdated copies" |
| Jobs that run a model by themselves, their model and cost | `hub/aijobs.py`, docs/reference.md "AI jobs" |
| Phone pings and the inbox: what buzzes, caps, digest, Web Push | `hub/notify.py`, `hub/webpush.py`, docs/reference.md "Inbox and phone pings" |
| The one way any agent starts: policy table, run record, merge gate | `client/agentrun.py`, docs/reference.md "One start for every agent" |
| Live agents Beacon starts: answers pushed into the chat that asked (channel, dialog hook, reopen) | `client/beacon-agent`, docs/reference.md "Live agents" |
| Beacon map: every thing Beacon does as a star, its live state, flow, knobs and code (`/beacon-map`, a Labs experiment); a new code file (hub/, client/, collector/, jobsearch/) must join a feature there or `tests/test_featuremap.py` fails; every job and pipeline in the workflow registry shows by itself ("Runs by itself"), so a new background job needs only its registry entry | `web/features.json`, `hub/featuremap.py`, docs/reference.md "Beacon map" |
| Bad decision cards: the lint every ask passes, his 👎 flags, the one log | `hub/questions.py` (`lint`, `flag`, `bad`), docs/reference.md "Bad questions" |
