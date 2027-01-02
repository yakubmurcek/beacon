# Beacon: the full reference

A one-person hub for a studio where AI coding agents do most of the work. Every agent session on every machine
reports in; the hub turns that into the few things a product owner needs on a phone: what to work on next
(**Tasks**), what only they can decide (**Decisions**, one card at a time), what the agents shipped and what it cost
(**Team**, **Usage**, **AI jobs**), and whether the machines and background jobs are healthy (**Machines**).

<p>
  <img src="tasks.png" width="300" alt="Tasks on a phone: the one task to do now and the decisions waiting">
  <img src="decisions.png" width="300" alt="Decisions on a phone: one question, its options as buttons">
</p>

- **No dependencies (for now).** The live hub is a Python standard library HTTP server over SQLite; the pages are
  plain JS and CSS with no build step. It is moving to TypeScript and Postgres in stages (see Test, below).
- **Agents are first-class users.** They write tasks and ask questions through the same JSON API (and the `tasks`
  CLI in `client/`); an approval gate holds risky actions (sends, deploys, deletes) until the owner says yes.
- **Collectors, not scrapers.** `collector/collect.py` runs on each machine, reads local agent logs (Claude Code,
  Codex, OpenCode, Hermes) and pushes new events plus a live snapshot every 10 s.

```
 laptop ──┐   collector/collect.py (every 10 s)        hub/server.py
 gamer  ──┤
 devbox ──┼── reads local agent logs, POSTs new ──────▶ SQLite + JSON API + web/
 cloud  ──┘   events + a live snapshot (bearer token)  127.0.0.1:4829 ◀─ tailscale serve
```

## Run it

Python 3.11+, nothing to install.

```sh
TASKS_TOKEN=demo USAGE_TOKEN=demo python3 hub/server.py   # http://127.0.0.1:4829
TASKS_TOKEN=demo python3 scripts/demo.py                    # made-up tasks and decisions to look at
# made-up collector data for every page too: only on a throwaway hub (USAGE_PORT=4830 ... hub/server.py), never 4829
HUB=http://127.0.0.1:4830 TASKS_TOKEN=demo USAGE_TOKEN=demo python3 scripts/demo.py --usage
python3 collector/collect.py --dry-run                      # what this machine's collector would send
```

Open http://127.0.0.1:4829/tasks and http://127.0.0.1:4829/decisions.

## Test

```sh
scripts/check                       # everything below, in order; red = not done
scripts/check --fast                # all but the tests and the page checks; seconds on files that passed it last
scripts/check --tests               # the tests, coverage and fail-first alone; --layout: the page checks alone
python3 scripts/run_tests.py        # only the tests, on every core (TEST_JOBS=2 on a busy box)
python3 -m unittest tests.test_week # one area, while you work on it
git config core.hooksPath .githooks # once per clone: every push runs `scripts/check --fast` first
```

`scripts/check` (needs Python 3.12+, [uv](https://docs.astral.sh/uv/) and Node for `npx`):

| Step | Tool | Rule |
|---|---|---|
| Lint | `ruff check` (`ruff.toml`) | zero findings: syntax errors, undefined and unused names |
| Quality ratchet | `scripts/ratchet.py`: ruff with `ruff.strict.toml` (complexity 15, size limits, bugbear, security, imports, modern syntax) and Biome on `web/` (`biome.json`) | new code meets the strict rules; old code may not get worse. Findings are counted per rule in `quality-baseline.json`; a fix lowers the count with `scripts/ratchet.py --update` (the check fails until that is committed: a baseline above the real count hides the next finding), nothing ever raises it |
| Type errors | `scripts/scores.py types`: pyright, basic mode (`pyrightconfig.json`) | errors counted per area (hub, collector, client, scripts) in `quality-baseline.json` `at_most`, may only go down; a count below its baseline fails too until `scripts/scores.py types --update` is committed (slack hides the next error); a new module starts with `# pyright: strict` |
| Copy-paste | `jscpd` (`.jscpd.json`) | under 1% duplicated lines (0.27% on 2026-11-24) |
| Checks not loosened | git diff against `origin/main` | a change may not delete or skip tests, add `noqa` / `biome-ignore` / `type: ignore` / `pyright: ignore`, edit a check's config or loosen the baseline (a count up, a score down), unless a commit line `Quality-exception: <why>` puts the reason on record; on a PR the line must stand in the description too, the only text the squash commit keeps |
| Tests and coverage | `scripts/run_tests.py --coverage`: every test `unittest discover -s tests` finds, handed to one process per core a dozen at a time; red when fewer ran than it found; a class held to a tight time limit says `run_alone` and runs after the rest; it names the slowest classes (`.coveragerc`, coverage pinned in `requirements-dev.txt`), then `scripts/scores.py coverage` | runs on `config.example.json` only; line and branch coverage per area (hub, collector, client) in `quality-baseline.json` `at_least`, may only go up; a floor more than half a point behind the measure fails until it is updated |
| Layout | `scripts/layout_check.py`: a throwaway hub, once full of `scripts/demo.py` data (many items, the longest text agents write) and once empty, every page drawn in Chrome (`playwright-core`, pinned in `package.json`) at 390 px and 1280 px, in Paper and Night, with the shell's run-time states forced (a three-digit Decisions count, its pulse) and every fly-in finished. `node scripts/layout_check.mjs <hub> --pages /team` looks at one page; it reads the hub signed in as an agent (`TASKS_TOKEN`, else `secrets get`), through `scripts/signed_in.mjs`, which refuses every write, and stops at once when the hub does not know it. The same script runs nightly on the live data, and names its five slowest pages | the shared header has the same boxes on every page; no header pill wider than its text; no sideways scroll; no text in a system font (it differs per device, so wrapping does too); no progress bar that disagrees with its "N of M"; no missing value drawn as a word (`null`, `undefined`, `NaN`). From the AI reviewer's findings (below): no header button on a row of its own; no control stuck under another pinned layer (wherever it is pinned, or at the end of the page); no broken sentence ("never ago", a doubled word, a line starting with "of" with no amount before it); no placeholder longer than its field; no text cut without "…" or running out of its picture; no text under 9 px; no table that is only a header; no button without a name; count chips (`data-total`) add up. The feedback pen's picture, on a page scrolled 500 px, holds every pinned part (the header, the phone's tab bar) where the window shows it. `tests/test_shell_isolation.py` adds the static half: a page's own sheet may not style the shared header's classes by accident |
| User paths | `scripts/paths_check.mjs`, run by `scripts/layout_check.py` beside the pages, on a hub of its own that knows one made-up device as the owner's (`scripts/hub_as_him.py`; it refuses any database but the throwaway one) | what he does, start to finish, by the words on the page: a task written in one line, found by search and done; one taken back with Undo; a card answered from a ping, one in the pile, an urgent one on top when he comes back and a mail fixed on its card; an alarm that shows and clears; a week of usage that adds up and one project of it. Each ends on proof: what the hub now holds, or for the alarm and usage what the page shows. Why start to finish: "If you have to focus on one test type, pick end-to-end" ([the Claude Code team](https://claude.dev/blog/how-the-claude-code-team-thinks-about-verification/)). A new thing he does every day gets its path here; prove it red once by breaking the code it walks |

### What a good test is

A test is worth its run time only if it goes red when the code breaks, and never by chance.

| Rule | Why, and what it looks like here |
|---|---|
| It fails when the code is wrong | write it first and see it red, or break the line by hand once. `scripts/fail_first.py` asks it of a PR that changes code and tests: they must fail on the old code |
| Exact values, not limits | "at most 8 pings" also passes with none: say how many. A cap's test sends more than the cap |
| Name the thing, not the count | "one phone is left" passes when the wrong phone went: check which one |
| Through the front door | call the route or the public method with a real database in a temp folder (`LiveHub` in `tests/test_tasks.py`); fake only what is outside: GitHub, the phone, ssh, tailscaled |
| Nothing from this machine | the clock, process numbers, the home folder and the network are given by the test: `now=`, `mock.patch`, a temp folder, a server on port 0 |
| The whole path first | for a page or a flow, a test in a real browser on a throwaway hub (`scripts/answer_check.mjs`) is worth more than ten of its parts: it is the hardest to fool |
| No fixed sleep | wait for the event, or look again in a loop with a deadline |
| Every route says who may read it | `tests/test_auth.py` lists each GET as open or private and asks the private ones, and every kind of POST, as a stranger and with a forged login |
| Order does not matter | what a test changes for everyone (a cache, a class attribute, the clock) it puts back |

`tests/test_tests.py` fails on the slips a machine can see: a test that checks nothing, an assertion that is true
whatever the code does, a fixed sleep written in a test or its `setUp`. It is a net, not proof: whoever reviews still asks
"which break would this catch?". A test that was both green and red on the same code is fixed or taken out of
the check with a task the same day; it is never run again until green.

Measured on 2026-12-24 by breaking 397 random lines of ten core `hub/` files, one at a time: the tests noticed 291
(73%), and 329 (83%) once the gaps worth closing had tests. The second number is on the same breaks, so a fresh draw
will come out a little lower. What still slips through is mostly a length limit off by one, a log line, a tie.

Read for this (2026-12-24): how teams whose agents write the code check it,
[the Claude Code team](https://claude.dev/blog/how-the-claude-code-team-thinks-about-verification/) ("If you have to focus
on one test type, pick end-to-end"; "If a change can modify the check that judges it, the check is broken"),
[Stripe](https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents) and
[StrongDM](https://factory.strongdm.ai/); and the classics,
[Software Engineering at Google](https://abseil.io/resources/swe-book/html/ch11.html), chapters 11 to 13, and
[Eradicating Non-Determinism in Tests](https://martinfowler.com/articles/nonDeterminism.html).

### The TypeScript workspace (`ts/apps/`, `ts/packages/`)

Beacon is moving to TypeScript and Postgres in stages ([design note](design/2026-11-ts-migration.md)). Until the
move ends, the Python hub above is the live app; the new one grows beside it in one npm workspace:

| Folder | What |
|---|---|
| `ts/apps/web` | Next.js pages, built as a static export (`out/`, served under `/next/` until a page switches) |
| `ts/apps/api` | the Fastify API (`src/server.ts`, `127.0.0.1:4832`) and the background worker (`src/worker.ts`, `:4833`); each answers `GET /healthz` |
| `ts/packages/contracts` | Zod schemas of every request and response, shared by pages and API |
| `ts/packages/db` | the Postgres pool (`BEACON_DATABASE_URL`; unset = no database, health says `db: "off"`) |

```sh
npm ci --ignore-scripts             # the whole workspace, lockfile only, nothing newer than 7 days
scripts/check-ts                    # tsc strict, typescript-eslint strictTypeChecked, Biome format, knip, Vitest + coverage floors, the builds
node ts/apps/api/build.mjs && node ts/apps/api/bundle/server.js   # http://127.0.0.1:4832/healthz
```

`scripts/check` runs `scripts/check-ts --fast` locally; CI runs it as its own job.

CI runs the same `scripts/check` once per push to a pull request and once per merge into `main`
(`.github/workflows/ci.yml`), its three parts (`--fast`, `--tests`, `--layout`) side by side; the job named `check (...)`
is the one the ruleset requires and is green only when all three are. Nothing is picked by what a change touched: every
change gets every check. A page is drawn once it has asked for nothing for half a second (`quiet()`,
`scripts/browser.mjs`); one that never goes quiet costs 20 s a look and prints a `note:`. Dependabot keeps the Actions
current.

### AI UI review: the bugs no rule names yet (task 1998)

Rules catch only what someone already named. `scripts/ui_review.py` is the sensor for the rest: a throwaway hub
(the layout check's, kept off the box's real models, tailnet and notes) in its data states, every page at phone and
desktop size, plus the moments a tap opens (a decision mid-answer):

| State | Data (`scripts/demo.py`) | Looks |
|---|---|---|
| empty | none: a first run | light, dark |
| normal | `--usage`: 5 tasks, 3 decisions, and what collectors send: two weeks of agent sessions on the example boxes, live sessions, each box's stats and jobs, two AI jobs, 5 notices, a month of outside numbers | light English |
| stale | `--usage --stale`: the same, but every collector last reported 5 h ago (the hub's arrival stamps aged in the throwaway SQLite), the App Store source failing, one job failed; only the pages that read collectors | light English |
| full | `--many --long --usage`: 38 tasks, 36 decisions, three times the sessions, the longest text agents write | light, dark |

Power (a meter on another box, no write API) and Knowledge (notes and calls the hub reads as files) stay empty in
every state. `scripts/ui_states.mjs` saves each as screen-sized pictures with the page's text and controls,
and taps every button to list the ones that change nothing. Then one Sonnet call per page, state and look reads both
sizes against the brief in `.claude/agents/ui-reviewer.md` (numbers add up, nothing clipped or overlapping, readable
contrast, honest empty states, controls that act) and answers findings as JSON.

```sh
scripts/ui_review.py                         # 76 reviews; UI_REVIEW_CAP (60) keeps the first by state name, so
                                             # normal and stale need UI_REVIEW_CAP=80 (~$3 of subscription use)
scripts/ui_review.py --only /decisions       # one page
scripts/ui_review_seeded.py key.json         # plant known bugs (patches + a key), review each, score
```

- Seeded test (2026-11-24): 5 bugs planted blind by an agent that never saw the brief (dark-look contrast, a
  heading count off, clipped text, an English button in Czech, buttons under a card at 390 px): 4 caught, twice,
  each hit checked by eye against its planted bug (the scorer matches page + kind, so it also credits a finding of
  that kind that was there before). The miss: a heading count that needs adding up the rows under it.
- False alarms: of 20 sure findings sampled evenly from a run on main and checked by eye against the pictures and
  page text, 17 were real (the 3 others: two deliberate "…" shortenings on the phone graph, a toast that shows for a
  moment). Low-confidence findings are not posted.
- First run on main: 199 findings (71 sure), among them the Outreach page printing "nullnull", the header's
  language button wrapping to a second row at 1280 px on System pages, English text left on Rank, Team and Usage in
  Czech, a hint pointing to an "Up next" section that no longer exists.
- The rules are the gate, the AI is the sensor: a real finding is fixed and becomes a rule in
  `scripts/layout_check.mjs` plus a canary, so it never needs a model again (first one: no missing value drawn as
  a word, which then also found a "null" node in the Machines graph on phones). Second batch (2026-11-29): the ten
  rules listed under Layout above, each with a canary that runs the layout step alone (`"run": "layout"`).
- What the reviewer gets wrong, so far: a picture taken while something still flies in (the Machines map read as
  boxes missing and labels too small; the shots now wait for every animation to end), content that scrolls under the
  phone's tab bar or the floating feedback button, and a column a phone leaves out on purpose.
- Runs on the home server (`beacon-ui-review` timer, every 30 min, `scripts/ui_review_job.py`): nightly, and after a
  push that changed `web/`, at most 3 runs a day. CI has no model login, so it never runs there. New sure findings
  become one checklist note on the findings task (`$UI_REVIEW_TASK`).

### Quality baseline (2026-11-24)

The strict rules arrived after 36k lines were written, so the old findings are held by the ratchet rather
than fixed in one big rewrite: 2,696 findings across 63 rules on day one, 2,286 across 62 by the evening.
The same day's refactors, each proven byte-for-byte on a copy of the live database or pinned by a test first:
`do_GET` became a route table (complexity 79 → 17), `AIJobs.build` named steps (114 → 17), `aggregate` a
`Period` accumulator (58 → 24 at most per step), `Questions.create` validate-then-write (56 → 19), the task agent's
`finish` five steps (71 → 29). Errors go through `logging`; broad excepts are narrowed where the failure is
known and log why where they stay. The biggest debts left: `client/tasks`' `main` (187), the collectors'
`collect_claude` / `collect_opencode` (~65), `Machines.machine` (64). Each fix lowers the baseline for good.

Coverage and type errors joined the ratchet the same day. First measures (CI, Python 3.12): coverage hub
79.1%, client 78.3%, collector 50.0% (the collectors probe the machine they run on, so a box with more tools
covers more of them); pyright errors hub 266, client 141, collector 9, scripts 4. A better number is written
back with `scripts/scores.py types --update`; coverage, after `scripts/check` left its data:
`uv run --no-project --with-requirements requirements-dev.txt python scripts/scores.py coverage --update`.

A baseline that lags is slack a regression hides in: by 2026-11-28 pyright client was held at 114 while the real
count went 87 → 95 unseen, and the `type error` and `coverage drop` canaries stayed green. So the check now also
fails when a baseline is behind: a lint count or a type error count at any distance (the pre-push hook measures
both), coverage once it is more than half a point above its floor (`COVERAGE_SLACK` in `scripts/scores.py`; most changes move coverage
a little, and only the full run measures it, so a push that lifts coverage past the half point passes the pre-push hook and turns CI red until the floor is updated). The message gives the `--update` command to run (with the pinned tools on PATH) and commit. pyright counts for Linux on every machine
(`pythonPlatform` in `pyrightconfig.json`), so a Mac or Windows checkout measures what CI does.
The collector floor is exempt from "behind" (the machine moves it); it still fails on a drop.

The privacy test (`tests/test_no_personal_data.py`) runs everywhere: the deployment's names are committed only as
salted hashes (`tests/fixtures/personal-words.json`) and every word in the tracked files is checked against them.

## Configure

Everything that belongs to one deployment (the owner's name, machines and their roles, neighbour apps, paths,
project names, accounts) lives in a settings file, never in the code:

- `config.example.json` (committed) holds made-up values, so a fresh clone runs as is.
- A deployment copies it to `~/.config/beacon/config.json` (or points `BEACON_CONFIG` at its own) and keeps only
  the sections it changes; each top-level section replaces the example's (`hub/settings.py`).
- A machine marked `"manual": true` in `machines` is outside the loop: the owner explores there by hand. Its
  sessions post no ending cards, file no decisions (`tasks ask` refuses there), are never held by the Stop hook,
  and the nightly backstop skips them; their first prompt is told so once.
- `timezone` sets the hub's days and clock times everywhere (store, collectors, pages); `USAGE_TZ` overrides it.
- Pages get the part they need from `/config.js`. Secrets stay in the environment: `USAGE_TOKEN` (collectors),
  `TASKS_TOKEN` (agents), `TASKS_OWNER` (the tailnet login allowed to write from a browser).
- Two switches set what the hub does by itself. `HUB_ALARMS=1` (the live hub only) sends alarms and phone pings.
  `HUB_LOOPS=0` starts it with every job of its own off: the machines and notify watches, the titles, narrator,
  studio and progress loops, the start-up picture harvest and warm-up. Then only HTTP requests write (work a
  request starts, like a card's reword, still runs); the TypeScript move's data harness and cut-over rely on it.
  Unset or `1`, everything runs as before.
- The `tasks` CLI waits out a `503` with `Retry-After` (the hub frozen for a move): each wait at most 120 s, five
  minutes in all (`TASKS_RETRY_BUDGET` seconds), one line on stderr per wait. Other gateway errors keep the short
  1/3/8 s retries.

The hub binds to loopback and is meant to sit behind `tailscale serve`: reads need no login, so it must never be
exposed to the public internet.

The sections below describe each page and API in detail.

## Labs (http://beacon/labs)

Labs is where every experiment lives (the owner, 2026-12-14); the tiles on top open each one (the Beacon map is
another). Its first one, Ask Beacon: ask in words (typed, or by voice on the hub's HTTPS name (settings `hub.https`), where the browser allows the mic) and the
answer streams in as cards. `hub/labs.py` hands Sonnet (`claude -p`, his subscription, 200 answers a day, 2 at once) a
compact digest of every data source and a small card catalog; the model answers in JSONL, one card per line, and the
page draws each card with `textContent` (`web/labs.js`). Cards bind to named sources (`spend_days`, `machines`,
`decisions_open`, `users_days`…), so every saved answer (`labs_views`) re-renders with live numbers and no model
call. A question close to a saved one shows that view at once, then the model refreshes it, keeping the layout and
adding or dropping a card when the facts call for it (what it changed is said on the answer). `POST /api/labs/ask`
(NDJSON stream), `GET /api/labs/views`, `POST /api/labs/forget`: his login or the token only.

### Sales scoreboard (`hub/sales.py`, task 2394)

Four numbers a week for the client and job lanes, nobody logs anything: mail he sent (the iCloud Sent folder), replies
to it (INBOX mail whose In-Reply-To or References names one of his sent Message-IDs, one per sender a day), recorded
calls (transcribe's CALLS.md) and Kč other people paid him (the budget's income rows). `collector/rank.py` sends them
hourly with the rank's numbers (`emails_sent`, `replies`, `calls`, `bank_in` in `rank_days`); `hub/sales.py` adds them
up per local Monday-Sunday week. A week its source never read shows "—" with why, never a 0 (bank statements stop
where the last import did). It is a seeded Labs view (`sales-scoreboard`, the `sales_*_weeks` sources), opened by
`/labs?q=Weekly+sales+scoreboard`; on Friday from 15:00 the first rank ingest of the live hub (`HUB_ALARMS=1`) posts
one normal notice with this week's and last week's numbers, keyed by the week so later ingests only count repeats.
Not counted: visits in person, mail from other mailboxes, applications sent through a web form.

### Talk mode (`hub/talk.py`, task 1914)

Talk to Beacon out loud, the same way on a phone, a desk or an always-on wall screen. Say "brief me": a filler line
plays at once, then a brief built from live data with no model call (what finished since the last brief, the top three
decisions waiting, who is working) that ends on "What first?". After Beacon speaks, the mic reopens by itself; 20 s
of quiet hangs up. His answer goes through Labs, so it is drawn as cards and read aloud.

- Start: tap the mic, press Space on a keyboard, open `/labs?talk` from a phone Shortcut (one tap starts it), or keep
  `/labs?listen=wake` open on a screen with a mic and say "Hey Beacon …".
- Listening and the voice run on the hub, so every browser behaves the same: the page records each turn with its own
  voice detection (echo cancel on, mic off while Beacon speaks) and posts it to `POST /api/talk/hear` (OpenAI
  `gpt-4o-mini-transcribe`); `POST /api/talk/say` speaks through `TALK_TTS_URL` when set, else OpenAI
  `gpt-4o-mini-tts` (`TALK_VOICE`, `TALK_VOICE_STYLE`). The key comes from `OPENAI_API_KEY` or the box's `secrets`.
- Own voice: `TALK_TTS_URL` gets `{"text"}` with `Authorization: Bearer $TALK_TTS_TOKEN` and returns audio, or an
  error for a line it can't render well; that line is spoken by OpenAI and not cached. The page asks for one sentence
  at a time (the next one while one plays) and `POST /api/talk/warm` wakes `TALK_TTS_WARM_URL` when a talk page opens.
  Misses count as `say-miss` on `/ai`; three in a row post one alarm to the inbox a day.
- Acting: Labs may add an `act` card that answers one open decision. The page reads it back, and only his "yes"
  (said or tapped) calls `POST /api/talk/act`. Nothing sends, pays or submits.
- Cost: every heard and spoken second is counted in `talk_usage`, capped at `TALK_DAY_MINUTES` (30) a day, and
  shows on `/ai` as "Talk to Beacon (voice)".
- Siri (spike, 2026-11-29): `scripts/talk_shortcut.py` builds an iOS Shortcut that wakes the voice, dictates, then
  plays the brief through `/api/talk/brief` and `/api/talk/say` one sentence at a time (device `siri` in
  `talk_usage`). No token: the hub knows the owner's phone by its tailnet login. Send short lines only: one long
  text keeps the single-GPU voice busy past the hub's timeout, and the next lines miss too.
- Czech: `X-Talk-Lang: cs` on `POST /api/talk/hear` transcribes Czech (`auto` lets the service detect it); no
  header is the old English call. Every failed talk call answers JSON with `say`: one plain sentence in the same
  language a speaker box reads out (the speech service refused the login, is down, the day's minutes are used up).
- Desk intents (`hub/voicedesk.py`, task 2207): `POST /api/talk/intent` `{text, lang, expect: card|confirm|command,
  options, sessions: [{id, name}]}` turns a held-button turn into one intent with its read-back line, no model call:
  a card answer ("ano", "teď ne", "dvojka", own words), a confirm (only a clear yes), steering ("řekni <session>:
  <message>", matched to the names given), dictation ("nový úkol: …" / "poznámka: …"), the evening handoff and the
  playtest narrator. It sends nothing; each intent names the desk switch it needs and whether it is on (all off
  until the hub has the desk switches of task 2205: `Handler.desk.enabled(key)`, picked up by itself).

### The desk button (`hub/desk.py`, task 2205)

The button box on his desk (mic, speaker, one button, one LED) reads one queue of what waits on his hands, and each
of its 21 features is a switch on http://beacon/machines#/desk, grouped in three bundles: 🖐️ Hands on the desk (on
until he flips them), 🎙️ Talk to the team and 🎯 Focus cockpit (off). The feature logic lives in the box's own repo
and in each bundle's task; the hub only holds the switches, the queue and the answers.

- `GET /api/desk`: bundles, features (`key`, `bundle`, `on`, `default`), `version` (the last flip) and desk answers
  per day for the last week. The box polls it; a hub feature asks `Handler.desk.enabled('<key>')`.
- `POST /api/desk/features` `{"key", "on"}`: one flip (his login or the token).
- `GET /api/desk/queue`: oldest first, open decision cards he has not put off (session endings that need him, agents'
  asks, question dialogs) and live sessions in state `waiting` with no card of their own. Left out: boxes marked
  `manual`, sessions silent for a week, and sessions answered since their last word (the answer is on its way).
- `POST /api/desk/answer` `{"id": "q:<card>" | "s:<session>", "answer"}` (the token): answers the card (a bare
  yes / done / ano / hotovo takes the card's own pick, and is refused on a card with options and no pick) or files an
  answered card on the waiting session, so answer-dispatcher carries it in like a tap on the page. Stored with
  `answered_via` `desk`, which is never his approval at the gate: the box writes with the agents' token.

## Beacon map: http://beacon/beacon-map (a Labs experiment, task 2497)

Labs holds every experiment, not only the ask-in-words chat: a row of tiles on top of `/labs` opens each one.
The Beacon map is everything Beacon does, drawn live, so a feature built in one session is never forgotten: each star
is one outcome for the owner, grouped by area, coloured by its live state (its jobs run / one fails or work is stuck / a
job is gone / no live check yet, drawn hollow); the ones in trouble are also named above the sky. Tapping a star zooms into it: what it does, its flow (the task agent's is drawn: the
queue, the runs, open PRs and the tasks stuck in doing, with moving dots where work flows), its knobs as
they really run, what watches it, the files and jobs underneath and the pages it shows on.

- One source: `web/features.json` (layer 1, one entry per outcome) only points at the other layers: page parts in
  `web/ux-map.json` (and so his last use, hub/ux.py), files in this repo, and job names as the machines report them.
- `hub/featuremap.py` joins them live (`GET /api/map`, his login or the token; Labs source `beacon_map`). The task
  agent's knobs are read from `client/task-agent` and from its units in the owner's setup repo (next to the
  workflow registry), so a unit that lifts the code's daily cap shows as "No cap", not as the code's own.
- `tests/test_featuremap.py` fails when a part, file or flow node a feature names does not exist, when a file in
  `hub/`, `client/`, `collector/` or `jobsearch/` belongs to no feature, and when a new top-level code folder is in
  neither list: a new module lands on the map in the same commit.
- Everything that runs by itself is on the map with no entry here (owner's ask 2026-12-15): `registry_stars` reads the
  workflow registry live (hub/flows.py) and adds, in the "Runs by itself" area, one star per pipeline and one per
  registry area for every workflow no pipeline or feature already shows, each job with its live state. A job listed
  under a feature's `jobs` shows there instead.
- Data feeds (task 2543): every piece of data Beacon makes is a `feeds` entry in `web/features.json`: the feature
  that makes it, its tables (none = kept in memory) and the GET routes that serve it (`/api/live#now` when it rides
  as a field on another answer). Who reads it is never written down: `hub/featuremap.py` finds it in the code on
  every `/api/map` call, in each page's modules (imports followed, comments skipped), the agents in `client/` and
  the collectors, plus the Labs sources and readers outside this repo (`elsewhere`: the TV wall, the desk box) the
  feed names. Below the sky the map draws maker → data → pages; a feed nothing reads says "Plugged into nothing"
  (red), one only agents read says "no page shows it" (orange), and the hero counts both. The Labs source
  `beacon_map` lists them too. `tests/test_featuremap.py` fails when a hub table or a GET `/api/` route belongs to
  no feed and no `plumbing` line, so new data lands on the map in the same commit.
- Read-only: changing a knob spends his weekly limit, so it comes as a decision card.

## Beacon inside Claude and ChatGPT (MCP Apps)

`POST /mcp` serves Beacon as an MCP server (`hub/beacon_mcp.py`, stateless, one JSON answer per POST; his login or the
token). The assistant's own model does the talking: `beacon_numbers` hands it every Labs source's current numbers,
`beacon_show` takes the same card specs as Labs and returns them filled with live data, and the host draws them with
`ui://beacon/cards-v1`, one HTML page built from Labs' own card CSS and JS plus the MCP Apps handshake. Claude on his
Mac reaches it over the tailnet through `client/beacon-mcp` (a stdio bridge, no key: `tailscale serve` vouches for his
login). Phone Claude and ChatGPT connect from their own servers, so they need it on the internet: `POST /mcp/<key>`
is that door. The key is `BEACON_MCP_KEY` in the hub's environment (32+ characters; unset or shorter = the path
answers 404, like a wrong key), and it stands in for the login, so the link is a secret. Put a reverse proxy in front
that lets only the assistant's own address ranges through and strips any identity headers; the connector's URL in
the assistant's settings is `https://<public host>/mcp/<key>`. Both tools only read.

**Session text is his (task 1833).** `/api/session` (a session's prompts in full) and `/api/search` (matching
prompt snippets) answer only his tailnet login or `Authorization: Bearer $TASKS_TOKEN`, like Knowledge; any other
tailnet device, one of the tailnet's tagged servers included, gets a 401, so a script reading them sends the token.
`/api/day` and `/api/range` stay open for the numbers, but for such a caller every session's `first_prompt` is
`null` and a name written from it is left out (a linked task's title stays).

**Live sessions, cards and AI jobs without their words (task 2089).** For a caller who is not him and sends no
token, these reads answer as before, minus what a session said or was told. (Decision cards, on
`/api/questions` and in `asks` of `/api/team`, are still open as they were.)

| Read | Left out |
|---|---|
| `/api/live`, the `live` strip of `/api/meta` | `prompt`, `doing` (but `Using StructuredOutput`), `steps` (empty), `now`, and `title` unless it is a task's |
| `/api/tasks/<id>` | each linked session's `title`, `doing`, `steps` (its state and machine stay) |
| `/api/endings`, `/api/endings/missed` | each card's `title`, `line`, `next`, `actions`, `acted` |
| `/api/ai` | the name and key of a job known only by a prompt (`linked: false`): the name of its kind and a hash |
| `/api/outreach` | `doing` of the session working a lead |
| `/api/team` | `doing`, and a session's `title` unless it is a task's (`Untitled session`) |

So a server-side reader that shows or matches those words sends `Authorization: Bearer $TASKS_TOKEN`: the wall
(Lighthouse) and `client/endings-backstop` do. One that only counts sessions or checks the hub is alive (hub-watch,
the deck, the public site's counter of running agents) needs nothing.

## What gets read

| Agent | Where | Tokens | Cost |
|---|---|---|---|
| Claude Code | `~/.claude*/projects/**/*.jsonl` (subagents fold into their parent session) | yes | Anthropic list price, 5m/1h cache writes split; MiniMax-M3 at MiniMax's list price |
| Codex | `~/.codex/sessions/**/rollout-*.jsonl` and `~/.codex/archived_sessions/` (subagents, like the action-review "guardian", fold into their parent session) | yes | unpriced |
| Grok | `~/.grok/sessions/*/*/updates.jsonl` | yes | what Grok logs |
| OpenCode | `~/.local/share/opencode/opencode.db` | yes | what OpenCode logs; its $0 for subscription or free-tier calls counts as unpriced |
| Antigravity | `~/.gemini/antigravity*/brain/*/…/transcript*.jsonl` | not logged there | — |
| Muse | `~/.local/share/muse/sessions/**/session.jsonl` | yes | unpriced |
| oh-my-pi (omp), any model | `~/.omp/agent/sessions/<cwd>/*.jsonl` (subagents, `<session>/<Name>.jsonl`, fold into their parent session; a fork's copied history is counted once; its own side calls for titles, recaps and input predictions count as calls) | yes | what omp logs (for Claude models that is Anthropic's list price) |

A **prompt** is what a person typed to an agent. Not counted: Codex's own action
reviews, `!` shell commands, permission replies, injected reminders and Claude Code's
own notices like "Goal set" (dropped by the collector and again by the hub, which also
purges old rows on start). Local commands like `/model` or `/clear` count as activity,
not prompts, and a session with nothing but those isn't counted. A session started in
`~/Projects` belongs to the repo it moves into, once that repo has a quarter of its events.
A `/loop` or cron re-fire, or a script's headless `claude -p` run, is a turn but not a
prompt, and the wait before it isn't active time. A message typed while a Claude Code agent was still
working (it never gets a user record of its own, only a `queued_command` attachment) is a
prompt marked `[mid-run]`, shown as `↪`. API keys and tokens pasted into prompts are stored as `[redacted key]`.

## What it shows

- **Top of every view**: five numbers (tokens, API value, agent time, projects or active days,
  sessions), all but a single day's tokens against the usual; the detail (cache savings, $/hour,
  hands-off share, peak) sits in each tile's tooltip. The period's busiest projects without a fixed color borrow a free one, so the top is never gray.
- **Lower cards** (every view): *Projects* as a butterfly, agent time to the left and API value
  to the right (per-day sparkline under the name on 7/30/year); *Machines*, one bar each cut into
  the projects it worked on (agent chips when more than one ran); *Models*, a ring of calls with the
  top four and the rest. *Sessions* fold a batch (same prompt, same project) into one row with ×N.
- **Day**: every session on a timeline, by project (top 7 + the rest) or by machine. Stretches of
  30+ min with nothing running, and the rest of today, fold into thin hatched slivers so the
  working hours get the width. One row per lane: sessions side by side merge into one bar.
  Agents at once under it.
  Every session with its first prompt below. Each bar says how long it ran and ×N for agents at
  once; hovering draws each agent on the bar's time with what it was asked. Pick a window by
  dragging across the timeline (or Whole day / Last 6 h / 3 h / 1 h).
- **Any range**: drag across the columns of the 7 / 30 / year chart to open exactly those days
  (`#/10/2026-11-16` is any 2–731 day span). Over 90 days buckets by month.
- **Names**: the page shows a project's name (`Usage hub`, `Clean the Snow`), not its folder;
  `PROJECT_NAMES` in web/app.js, else dashes become spaces. Filters, URLs and CSV keep the folder.
- **7 / 30 days**: API value or active time per day, stacked by project or by agent; a weekday × hour
  heatmap; projects (with per-day sparklines on one shared scale) next to agents and models;
  every session, most expensive first. KPIs compare against the previous period of the same length.
- **Year**: the same chart and sparklines per month, plus a calendar of active time or API
  value, with streaks (by API value, a day that was active but unpriced is outlined, not blank).
- **Who drove the tokens** (the *Hands-off tokens* KPI, and *By who drove it* on the 7 / 30 /
  year chart): every call lands in one layer. *You driving*: the first 20 main-thread calls
  after each message you typed (a prompt, or one sent mid-run). *Agent alone*: its calls past
  that. *Subagents*: what your sessions spawned. *Unattended*: every call of a turn nobody typed
  (`/loop`, cron, headless `claude -p`, the task agent, a session with no prompt logged).
  Hands-off is everything but the first. The count runs from your last message, so a turn begun
  the day before carries over. Prompts split into asks, nudges (`continue`, `yes`, `go`… that
  only keep an agent going: the stops worth automating away) and mid-run messages; the KPI
  also shows tokens per message. Tokens include cache reads, so long runs weigh most.
  Mid-run messages exist only for Claude Code, from collectors since this was added (each
  collector re-reads its logs once to backfill them).
- **Tables** sort by any column header.
- **Running now**: one tile per machine; a filled bubble (project initials) is an agent working,
  a ring with an amber dot one waiting on you from the last hour; older ones fold into "+N older".
- **Number tiles** each carry a picture: $ today vs a usual day (a range: $ per day), a 24-hour
  clock of agent minutes, project bubbles sized by time, and a dot per session (filled = you asked).
- **Session names** (hub/titles.py): the title of the task the session worked, else a 2-5 word
  title Haiku wrote once from its first prompt (batched 30 per `claude -p` call on his
  subscription, max 80 calls a day, no session log of its own; an eval batch shares one).
  Stored in `session_titles`; the page falls back to the prompt's first sentence.
- **Sessions** are a feed (avatar, project, duration bar, cost), 8 shown, sorted Latest / Priciest /
  Longest, "Browse all". An open tab reloads itself when a new version is deployed.
- **Session drawer**: the command that resumes it (Claude Code, Codex, OpenCode, Grok),
  activity strip, the repos it worked in, models, and what each prompt cost (calls, tools,
  peak context), sortable by cost.
- **Search** (`/`) matches projects, agents, models and every prompt in the period,
  ignoring case and accents; a session shows the prompt that matched, highlighted.
- **CSV**: the Projects one gives active minutes and API value per project per day (split at
  midnight, filters applied), ready for a client timesheet; the Sessions one gives every
  session listed (filters and search applied) with its first prompt.
- A dollar figure with `≥` is a floor: 10% or more of those calls have no price.
- **Filters** by agent, machine or project (whole sessions), kept in the URL
  (`#/30/2026-09-24?project=budget`). Keys: `←` `→` `T` `1`–`4` `/` `Esc`.

Every view is built from per-day aggregates that the hub caches until an ingest touches
that day (and warms for the last 800 days on start), so a year view takes milliseconds.

Speed rules (2026-11-22): a read that takes more than ~0.1 s to build (`/api/ai`, `/api/day`, `/api/range`,
`/api/meta`, `/api/power`, `/api/machines`, `/api/automations`, `/api/rank`, `/api/week`, Backups, Storage) goes through
[hub/swr.py](../hub/swr.py) with `send_cached`: a page (it sends `X-Stale-Ok`) gets the last build at once, marked
`X-Stale` while a newer one is made; an agent or a script gets a live one. Every JSON read carries an ETag, so a poll
that finds nothing new costs a 304. Outreach's list (`?part=list`) goes without the leads' details (`?part=detail`,
loaded behind it). After a hub restart the usage history takes ~2 min to warm; pages show their last data meanwhile. The project
pages' own slow reads come right after the newest 30 days (`Store.warm(then=)`), not behind all 800.

### Loading

One pattern for every page, in [web/load.js](../web/load.js):

- A page's script stands in the head with `blocking="render"`, so the browser keeps the last page on the screen until
  the new one has drawn: what it showed last time (`snap` in `web/shared.js`, localStorage; when that is full, the page
  opened longest ago gives way), or on a first visit the grey shape in its HTML (`.sk`, `web/app.css`).
- The switch is one short cross-fade (`@view-transition` in `web/hub.css`; none with `prefers-reduced-motion`). What a
  page draws without a tap or a key, on load or with fresh data, stands still at once: `load.js` finishes its entry
  animations. After a tap they play.
- `keepFresh(load, ms)`, called before the first `load()`, asks again while the page is in front, when he comes back to
  it, and soon after an answer marked `X-Stale`. Only a page that calls it gets old answers first. A refresh that
  brought nothing new does not repaint (open folds stay).
- What only his login may read (`OWN` in `web/shared.js`) is drawn from the browser only when the hub marked the page's
  HTML (`<html data-own>`, checked on every page load). Without the mark, or on a refused read (401), it is deleted.
- A row or chip that depends on its own read (next moves, the rank chip) waits for the next visit when it has no
  snapshot, instead of pushing the page down.

`scripts/loading_check.mjs` (run by `scripts/layout_check.py`) loads every page for the first time and from another
page, on a phone and a desktop, and fails when one is shown empty, goes blank again, plays its own entry animation or slides into place,
moves (layout shift over 0.1), asks twice for the same data, or passes its code size or time limit. `LOADING_LOG=1`
prints every load.

Prices live in [hub/pricing.py](../hub/pricing.py) and apply at read time, so fixing a price
fixes all history (after `systemctl restart agent-usage`, which also empties the cache).
Models without a verified public price show as *unpriced*, never guessed.
API value per active hour divides by the time of sessions whose calls are mostly priced,
so hours on Codex or Antigravity don't water it down.

## Live: what every agent is doing right now

Each collector run (every 10 s; Windows's Task Scheduler fires once a minute, so there it runs
`collect.py --every 10 --for 55`) also sends a snapshot from [collector/live.py](../collector/live.py): every
open session on the machine, its state and what it is doing. `GET /api/live` returns the
latest snapshot per machine:

```json
{"now": 1791186600, "stale_after": 150, "machines": [
  {"machine": "laptop", "online": true, "seen_at": 1791186590, "sessions": [
    {"id": "Claude Code:418884e1-…", "agent": "Claude Code", "machine": "laptop",
     "state": "waiting", "title": "Is everything done", "project": "alarmkit-starter-kit",
     "branch": "dev", "model": "claude-opus-5-5", "doing": "Merged into dev.",
     "prompt": "is everything done?", "helpers": 0, "last": 1791180600, "idle_s": 6000}]}]}
```

- **state**: `working` (mid-turn), `waiting` (its turn is over, a human is the blocker),
  `done` (its turn is over and its reply's last line is `✅ All done.` or `✅ You can close
  this session`, or it was opened and never given a prompt: still open, nothing left to do) or `idle` (mid-turn but quiet for 10
  minutes: stalled). Read from turn markers where the agent writes them (Claude Code, Codex,
  Hermes, oh-my-pi), from recency otherwise (OpenCode, Grok, Antigravity, Muse). A reply ending in a
  `⏳ Needs you:` list stays `waiting`. The "Running now" strip leaves `done` sessions out.
- **Which sessions count**: for Claude Code, every session in its own registry
  (`~/.claude/sessions/<pid>.json`, one file per running session of any kind: terminal,
  desktop app, background job, remote control) whose process is still running; its `busy` /
  `idle` status is the state, and a name the user gave it is the title (Claude Code's
  `derived` folder+hex stand-in, "beacon-7c", is never used: such a session shows untitled until
  it is named from its first prompt). Besides those, a log
  whose last timestamped row is under 30 minutes old (closing or archiving a session
  appends untimed bookkeeping rows, which don't count). A finished background job (`~/.claude/jobs/*/state.json`)
  is never listed.
  Claude Code's own plumbing (`daemon`, `bg-spare`, `--chrome-native-host`, `remote-control`)
  is not a session.
- **doing**: the last tool call as a short line ("Editing store.py", "$ npm test") or the
  first line of its last reply. **prompt**: the last thing a human typed to it. Both redacted.
- **helpers**: subagents that wrote in the last 90 seconds.
- **After its turn**: a session whose turn ended still reads `working` while a helper agent or a background
  shell job it started runs (`doing` is `Background: $ <cmd>`), and `waiting` ("Waiting for your answer") when the
  only job is a `tasks wait`. A dev server, bundler or watcher it left running (`expo start`, `npm run dev`,
  `vite`, `--watch`, `tail -f`: `SERVER_JOB` in `collector/live.py`) is not work: it never ends by itself, so the
  session keeps the state its turn ended in.
- **id** is the same session id the events carry, so a live session joins its history.
- A machine with no snapshot for 150 s is `online: false` with no sessions (asleep or off).

## Build log: http://beacon/buildlog

How each game was built (2026-11-22: "sessions are disposable … the list of it so I can navigate"). Pick a
game (the projects in hub/projects.json whose `what` says game), see every day: its sessions with screenshots,
the ✅/⚠️ line Claude ended on, time, API value, and that day's commits; open one session for its full record
(each ask, that turn's screenshots, Claude's answer, cost). Under Team. hub/buildlog.py reads:

- sessions, time, cost, turns: this hub's store;
- Claude's replies: ai-corpus on the hub's server (`CORPUS_DB`, read-only SQLite);
- screenshots and commits: `buildlog-shots` on the home server (`BUILDLOG_URL`, settings `apps.buildlog`), fed every 30 min by game-buildlog `capture/shots.py` on the Windows PC (scheduled task
  "Game build log screenshots") and the Mac. The home server down = the timeline still shows, without pictures.

## Team: http://beacon/team

What each project's AI team is doing right now, in at most five plain words: the answer to a manager passing the
coffee machine ("Animating the paywall", "Building our project map"; the owner's spec). Under it the project's sessions
as dots (green working, amber waiting); a tap lists them, each title opening its task and its state the session
(`/usage#/session/<id>`). No task labels on the face of a card. Results lead the
page, Projects now follows (how many work, wait for him, rest), Your asks (5 rows, then "Show all") comes last. A card shows for each project with a
helper on it, an open Decisions card for him, or work in the last 7 days (his pick 2026-12-15, of ~30 projects);
the rest show nowhere on Team (no Resting line: "useless"). A card is working (a helper works now), his call (an open card: the
oldest question as a button straight to it on Decisions, "+N more"; no "Your call" chip, the button says it: "useless", 2026-12-15) or quiet ("Last worked 3 days ago"); an idle
session alone never reads as waiting on him. A card's face is the project's own app
icon or logo (`paths.project_icons`, default `~/.config/beacon/icons/<key>.png|svg|jpg|webp`, served by
`/api/team/icon?k=<key>`), else its emoji in the settings' `project_icons`, else its initial.

The five words are Haiku's rewrite of the working sessions' own job titles (all waiting: the waiting ones'), never
their goals or last words: fed those, it once wrote "Recording game dev YouTube videos" while nothing recorded. One
call per change of a project's jobs (at most every 5 min each), all changed projects at once; a line is kept only at
five words or fewer and sharing a word with those titles, else the last good line stands.

[hub/studio.py](../hub/studio.py) folds every live session into its project (its task's project, else its folder,
else Haiku picks one of the settings' `projects`, at most 240 calls a day), the team's own tools into "hq", every 30 s.
`GET /api/team` says `"warming": true` until its first sample after a start; the page then keeps its last picture
instead of an empty team (a restart used to show 0 helpers for a moment).
`/api/live` titles are the session's own name or task title (hub/titles.py), never a made-up "projects-e4".

### Two sessions on one task hear each other (task 2537)

Two live sessions once held one task blind to each other: he answered one's card, the other kept the old plan and
asked him again. Now `tasks doing` names any other live session linked to the task, and what others did on a
session's tasks since it last looked (their notes, his answers to their cards, the questions they have open with him)
reaches it as "task news" in `client/tasks`: on its next prompt (`tasks hook-prompt`), and before a dialog or a
`tasks ask`, which are held back once while that news is unread (run them again after reading). His answers to the
session's own cards are no news to it. Each look keeps within the hook's time (a slow hub: the rest waits, unmarked,
for the next look); what it has shown is remembered in `~/.cache/tasks-hook/<session>.seen.json`.

### Each running job's own plan and time left (task 1901)

Inside the opened dots, the newest working task shows its own `## Steps` as one thin bar (a segment per step), the
step it is on and "~1 h left · then Upload to TestFlight". Nothing is drafted: a task without `## Steps` shows no bar,
and `tasks doing` tells its agent to write them first. The agent marks the step it starts (`tasks step ID N`, the
task's `step` column); unmarked, the first step not ticked ✅ counts. A 👤 step reads "Waiting for you".

[hub/progress.py](../hub/progress.py) learns the time: every 10 min it measures recently closed tasks once (helper work
only: the event bursts of their linked sessions, never nights or waits), takes the median minutes per 🤖 step (the
project's own from 5 tasks on, else everyone's; "first guess" until then) and corrects it by the median real/guessed
ratio of the last 20 graded guesses. Each task's first guess is kept and graded on close (`task_effort`,
`task_guesses`); the line under the cards says how far off the guesses ran.

### Results on top of Team (task 1830)

What reached people, nothing about the work: Reach (his TikTok views, Clean the Snow visits, App Store listing
impressions), New users, Paying, Kč in (against the 45-60k monthly burn line), Shipped (App Store versions, Roblox
updates, sites deployed to production), Emails sent (iCloud), Calls (recorded). Today / this week / this month, all
seven with equal weight; a tap shows each part's source link and age. `/outcomes` redirects here.

Nothing is typed by hand: [hub/outcomes.py](../hub/outcomes.py) reads the AI Rank tables, which collector/rank.py on
the home server fills hourly (mail from ai-corpus, calls from transcribe's CALLS.md, bank inflows from budget's SQLite,
TikTok views and Roblox visits from rival-watch, Roblox buyers = payer rate x daily players from game-analytics).
A source that failed shows "not read", one that runs late (Apple, Roblox) says the last day it covers, never a 0.
The bank is the one hand-fed source (CSV drops at /budget/import), so it says how old it is. `GET /api/outcomes`.

### Your asks on top of Team (tasks 2480, 2486)

His asks of the last 3 days, one row each with one true state, read from the task list, GitHub and the live sessions,
never from what a session said (`hub/loose.py` `asks`, `web/loose.js`, `GET /api/loose`). It replaced four count tiles
(207 unmerged, 89 stalled …) that counted bots and the old pile and "made me feel lost" (his pick, 2026-12-14).

- His asks: tasks created in the last 3 days, minus the ones jobs and cards file (tags `auto`, `decision`, `parked`, `idea`).
- State, first that fits: **Needs you** (a decision open on it) > **Checks red** (its PR fails) > **Stuck** (doing,
  no session at work, no news for 6 h) > **Not merged** (its PR open) > **Working** (a linked session at work) >
  Between steps > Not started > **Done**. The row taps into the task; its chip into what he opens next: the decision,
  the PR or the session. Chips with counts filter the list; 10 rows, then "Show all".
- The counts of every open PR, red check and stalled task stay in the API (`counts`, `prs`, `stalled`) for Labs.
- Doing means someone is on it now (task 2436): after each good GitHub read, a doing task untouched for 3 days, with
  no open PR named in its body or notes, no merge hold and no linked session at work, goes back to todo with a
  `↩️` note (`release`). A job's own task (`auto`) and one due later stay. The `claude` tag comes off (the note says so),
  so the task agent starts nothing by itself; the log line lists every moved task with its
  old tags, the way back for a whole move. Hand to agent or a
  session's `tasks doing` takes it up again. A failed read releases nothing.
- One paged `gh api graphql` search, cached 10 minutes, refreshed in the background (the page never waits); a failed
  read keeps the last one, says "GitHub not read" and retries in a minute.
- Merge path: `gate` when the repo's default branch has `.github/workflows` and either `.agent/automerge.json` or a place
  in the settings' `agent.merge_default.own` and a job that runs its tests on the PR's head (the gate's built-in rule,
  `settings.runs_tests`), else `none`. That job is asked of GitHub once a head (again only while its run goes), at most 20
  heads a refresh; until then, or when GitHub did not say, the PR is `unread`, "not read yet" on the pages.
- A PR's task: `/#/task/N` or `Task #N` in its body, `task-N` in its branch, or a task note that links its URL.
- **Done means merged**: `Tasks.update` asks `Loose.held(task)`; a task whose PR is still open stays doing with tag
  `awaiting-merge` and a note. The next read closes it once GitHub shows the PR merged, or puts it back on his list
  (todo) when it was closed unmerged. GitHub never read: nothing is held.

## Project registry: where a request goes (`hub/registry.py`, orchestrator phase 0)

The front desk (the orchestrator, ai-brain spec `orchestrator-2026-12-14`) routes what he asks to a project and the
machine its work runs on. It reads one generated file, never a hand-written list: `python3 hub/registry.py` builds it
from the folders under each machine's projects folder (settings `registry.hosts`, over ssh; clones that share a git
remote fold into one project; a machine that does not answer is named under `sources`), the session corpus (which
machine each project's sessions ran on, the words of their first messages) and Beacon's tasks (projects, titles, open
counts), plus `project_names` and `projects` from the settings. Machine: a kind rule first (`registry.machine_rules`:
Unreal and Godot projects on the games PC, iOS on the laptop), else the default machine when the repo is cloned there,
else where most of its sessions ran. Words are the ones that set a project apart (tf-idf, Czech folded to plain
letters); `registry.extra` adds aliases or words, or pins a machine. `--until DAY` builds it from older data only (a
registry that has not seen a test set); `--prompt` prints the one line per active project a routing model reads. The
output holds project names, so it lives outside the repo (`registry.path`). Tests: `tests/test_registry.py`.

## Factory: http://beacon/factory

How work moves through Beacon: a loop of six stages, each opening its own left-to-right flow, with how every hand-off happens
written on its line. **Pages**, the second view, shows which page leads to which, and the taps that did nothing.

- **Words** (`web/factory.json`): stages, parts and lines. A part's `proof` names a file and words that must be in it, so a
  mechanic that changes fails `tests/test_factory.py` until its text is right again.
- **Lamps** (`hub/factory.py`, `GET /api/factory`): read when asked, from the readers the other pages use. Green needs a fresh
  sign, red says what is wrong, hollow means nothing says either way (also when a source is down); a step he does has none. A
  stage is red when any part is, else it follows the part it lives on (`HEART`). A new part needs its `p_<part>` method.
- **Who asked**: a worker signs its notes and questions as its chat (`Claude Code <id>`), so they are told apart by the run ids in
  the pickup notes. **Not known, and shown so**: whether an answer woke the chat or its copy.
- **Page links** are read from each page's own HTML and scripts; `every` lists all pages, `data` has links only its data knows. His dead
  taps (14 days, from the usage events) never stay in the browser's copy. Reads need his login or the agents' token.
- **Labs**: source `factory`, broken parts first.

## Journeys: http://beacon/journey

What the agents do now, what is stuck on the owner, and how any task went. Top to bottom: three tiles (agents at work, waits
for you, finished), **Now** (every running task and the tasks whose question waits for him), one task's journey as three
lanes (you, an AI, code) that play step by step with real times and whose minutes they were, the last finished ones, and the
limits, folded. It opens on the task an agent works on now, else the one that waits on him, else the last finished (`open` in
`GET /api/journey`), and stays on it for the visit. `/journey#<id>` opens any task; "Replay its journey" on the task leads there.

- **Steps** (`hub/journey.py`): read from the task's notes (pickup, hand-off, the gate's no, a stopped run, the
  closing note), its questions, the run's session (minutes, actions) and its pull request on GitHub (checks, size, merge;
  read behind the page, kept for good once merged). Nothing is stored and no model is called. A note worded in a new way by
  `client/task-agent` or `client/tasks` needs its line in `read_note` / `agent_step`, or it is left out.
- **Minutes**: from the last ask to the end; an ask that follows a wait of over 12 hours starts the clock anew. A gap of
  over 45 minutes is a step of its own: it waits for him, or nobody works on it.
- **Limits used**: a run shows its minutes and its cost at list prices, each against the limit in
  `client/task-agent` and `client/agentrun.py`. A limit that can't be read is left out.
- **Labs**: the finished ones are the source `agent_journeys`.
- **Limits** (`hub/guards.py`): read from `.agent/automerge.json`, `client/task-agent`, `client/agentrun.py` and the
  agent's units; the breaker's state is the one the merge gate's box reported.
- **Hide names**: the eye button covers the name, quotes, notes and change links of every task ("Task 123"), the open one
  too. The device remembers it (`journey.hideNames` in localStorage), and the page reads it before it draws anything. The API
  itself returns the names, like `/api/tasks`.

## Week: http://beacon/week

One page for the week on every machine and project: what got done, what is still open and what waits on the owner.
It is built from the sessions themselves, not only from tasks, because work an agent never filed a task for is still
work. [hub/week.py](../hub/week.py), `GET /api/week?back=0|1` (the last 7 days, or the 7 before; his login or the token
only, since it shows what agents wrote back). No model call. Under the numbers comes the one thing to do now, then only
what else waits; a machine gets a tile only when something is wrong with it, the fine ones share one line.

- **Sessions**: the ai-corpus SQLite on the hub's box, read-only (settings `week.corpus_db`, else `corpus.db` in
  `paths.corpus`; `CORPUS_DB` overrides). A session he drove has 2+ messages in the week and does not open with an
  automation marker (settings `week.automation_markers`); the rest count as agent runs. Its last reply's first line
  (✅ done / ⚠️ not yet / ❓ needs you, the Stop hook's outcome line) is its state and its sentence. No corpus: the page
  says so and still shows tasks and numbers.
- **Projects**: a session's task's project, else the store's project for that session (the collectors' folder
  mapping), else the collector's `project_of(cwd)`.
- **Tasks**: closed in the week, open, waiting on him (a blocking question), due within a week after it; joined to
  sessions through `task_sessions`. The footer shows what tasks miss: sessions per machine with no task, and tasks
  that still say doing after their session finished.
- **Numbers**: agent hours and work value per day (the usage store; work value is API list price, never "spent"),
  new users and money (AI Rank, about 2 days late, so each says the day it counts through), machines now.

## His own hours

The owner's own time per project per day (prompting, reading, thinking), never the agents' run time; the coming
Shipped page divides shipped items by it. [hub/hours.py](../hub/hours.py), `python3 hub/hours.py [days]` on the hub's
box prints the table. Same corpus, same "sessions he drove" and same project mapping as the Week page. Each message he
typed counts back to the reply just before it in that session; a gap over 15 minutes (he was away), or no reply
before it, counts only the 2 minutes before the message. Spans of all sessions are merged into wall-clock time and a
slice shared by several projects is split evenly, so a day's projects add up to the day. Settings `hours` may tune
`cap_min`, `first_min` and `not_his` (message openers that are scripts or resume notices). Not seen: time away from
the keyboard, and messages typed while the agent was still working (Claude Code's queued prompts are not in ai-corpus).

## Today: http://beacon/today (task 2758)

Did the day go to the few things he wants every day to serve? [hub/today.py](../hub/today.py) joins what already exists
and stores only his taps, hour tags and one line a day (`day_marks` in the usage database):

- **Pillars** (settings `today.pillars`): done by his tap, by an hour he tagged, or by the sales counter (`counter:
  "sales"`). One with `cap` is a ceiling: its share of the logged hours of the last 7 days, no tap.
- **Hours** come from "His own hours" above, cut per hour (`Hours.by_hour`). Settings `today.projects` says which
  project counts for which pillar, `today.default` the rest. A tag on an hour takes the whole hour, 60 minutes.
- **People reached** reads and writes the Lighthouse scoreboard through its API (`/lighthouse/api/scoreboard`, `?from=&to=`
  lists entries). A counter that does not answer shows as silent, never as zero.
- **One line about the day**, with the lines of the 6 days before: the diary.

`GET /api/today?date=`, `POST /api/today/{mark,hour,note,sales}`: reading needs his login or the token, writing his login.
Labs source `my_day`. Lighthouse's own phone page (`/lighthouse/today`) gave up the tab and is a ⌘K search away.

## Project: http://beacon/project?k=KEY (task 2567)

Tapping a project (a Team card, a Week card, the project chip of an open task, a game in the build log) opens its own
page; `/project` alone lists every project. [hub/project.py](../hub/project.py) stores nothing and joins, over the last 30 days:

- **Money and people**: the Results parts of the platform that names the project: the Roblox game (settings
  `rank.game_name`), or the App Store when its report holds that one app. Bank income and invoices have no project.
  "Money in" is what he can get (Team's rule); Robux under the cash-out line are shown apart.
- **Went live**: App Store versions, Roblox updates and site deploys whose name starts with the project's name.
- **AI use**: the usage store filtered to the folder, value at API list price. `hq` adds up its `folders`.
- **Your time**: "His own hours" above. **Diary** (14 days): the Week page's session endings, closed tasks, releases.

What no source covers is `null` and drawn as "—": no store, no transcripts on this box, a day after the collectors' last
report. `GET /api/project?k=` needs his login or the token. Labs source `my_time_projects`.

## Navigation: five main tabs, one group row

Team (Results, Today, Journeys, Week, Build log, Wall) · Tasks · Decisions · Business (Leads, Market, Demos, Research, Money, Meetings, Events, Clients) · System
(Usage, AI jobs, Machines, Power, Labs). Every page sits in exactly one group; a page shows the main tabs, its group's
row (`nav.sys`) and its own views, never more (2026-11-22: the earlier fold put Home under System and Outreach under
Home, four rows deep). `scripts/nav.py` holds the only copy and writes it into `web/*.html` and the budget and
Lighthouse `hub-header.tsx`; `--check` reports a page that drifted. Pages keep their URLs; `/system` redirects to `/usage`.

## Search: ⌘K, the second brain, from any page (task 2464)

⌘K / Ctrl+K anywhere, `/` on a page without its own search box, or "Search or ask" in the header opens the second
brain: a full-screen sky under the header (the 2026-12-21 redesign). Empty, it draws everything Beacon knows as one
constellation, read from `/api/brain` (`hub/find.py` `brain`): ai-brain notes, research reports, his recorded calls
("Your words"), leads, decisions, tasks (every open one and the newest 150 closed), workflows (`web/features.json`)
and machines, one light row each (`[kind, title, sub, href, project]`), each kind a coloured cluster of at most 90
stars round a glowing core (a bigger kind shares its stars), linked to its neighbours and across kinds by project.
Notes and calls come only to his own devices (the Knowledge rule); a source that is down or not on this box leaves
only its kind out (`missing`). The answer is cached 30 s fresh, 5 min stale (`hub/swr.py`). Under the box: the
kinds with their counts, then recent things (localStorage `hub.recent`), the pages that live only here (`hidden` in
`web/nav-pages.js`: Inbox, Knowledge, AI jobs, Power, Labs, AI Rank, Projects, Lighthouse, Usage map) with Feedback on this page, and three
questions for Labs (his own most-asked saved views first, else `ASK_STARTERS` in `web/shared.js`, which Labs offers too).
These chips are the empty box's list: ↓ highlights the first (the last thing he opened), so ⌘K ↓ ↵ reopens it.

Typing lights the matching stars (they grow, glow and lean to the core; beams and a ripple run out to them; the best
six get name tags) and lists the matches in a panel on the left: pages and actions first (prefix, word start, then
letters in order: "bdl" finds Build log; each page also answers to `ALIASES` in `web/cmdk.js`), then each kind by its
best match (every word must be in the title, its line or its project; title hits rank first), with `/api/find?q=`
adding tasks, decisions and notes that match deeper in their text (a bare number opens that task). The highlighted
row is ringed in the sky and previewed bottom right. A question (ending in `?`) is offered to Labs first, then the pages
and actions it names. The last
rows always offer the deeper searches (Tasks, Knowledge, ask Labs), so a miss is never a dead end. ↑↓ move, ↵ opens,
⌘/Ctrl+↵ opens a new tab, Tab steps through the kinds (on an empty box it lists a kind's newest; past the last
kind, or Shift+Tab from all, focus leaves the box), Esc clears and then
closes and gives focus back; a tap on a star opens its thing. The sky draws only while open and stands still for
reduced motion; on the phone it is a full sheet with the matches over a dimmed sky. `web/hub.js` adds the button and
keys on every page and loads `web/cmdk.js` when the page is idle. Budget and Lighthouse don't load `hub.js`, so they
have no ⌘K yet.

## Czech: removed for now

The CZ / EN switch and its word list (i18n.js and i18n-cs.js in web/, now only in git history) were removed on 2026-12-13: every new label
needed a Czech line and a check, and that slowed every change. Pages are English only. To bring it back, revert the
commit that removed it ("Remove the Czech switch") and add the lines new labels got since. Czech speech in the voice
desk (`X-Talk-Lang: cs`) and Czech due-date words are separate features and stay.

## AI Rank: http://beacon/rank

The parked league-rank repo revived (task 1826): a League-style rank of build, ship, users and profit, with a badge
tile on Home (`/power`). Anchored on what he said a tier is worth (2026-11-22): money counts only once it is his (his
half of the Robux, split with Steps, and only after 30,000 Robux can be cashed out through DevEx; App Store proceeds;
invoiced Kč from Lighthouse) and after ad spend (`ads_kc`, entered by hand: Ads Manager is not readable). Silver
something live, Gold 100 users a month (LP = how close to break-even), Platinum in the black, Emerald 2,000 Kč profit a
month, Diamond 10,000 Kč, Master / Grandmaster / Challenger ~$100 / $300 / $20,000 a month passive profit. Every gate
counts the last 30 days. Ladder, gates and LP: [hub/rank.py](../hub/rank.py).

[collector/rank.py](../collector/rank.py) runs on the home server (timer `ai-rank`, hourly, where the
numbers already are (game-analytics' Roblox readings, app-store-metrics' SQLite, the `vercel` and `gh` logins), and
POSTs per-day numbers to `/api/rank/ingest` (the collector's token). A source that fails keeps its last good days and
shows as not read. `GET /api/rank`: the rank now, 31 days of history, the signals with 30-day sparklines, what went out.

## Tasks: http://beacon

The hub also holds the task list, so a task and the agent sessions that worked on it live in
one database (replacing an outside tracker).
`http://beacon` is the hub's one tailnet name (renamed from `http://inside` on 2026-11-22); asked by
that name, it serves [web/tasks.html](../web/tasks.html) at `/`. The tailnet name is set up in
.

- **Your move** (the board's left column): what waits on him, in the order of `web/first.js`: urgent first, with a day
  or without, then today's, late ones, high priority, the rest; one put off waits for its day, and what is late by more
  than two weeks comes last under "Waiting for weeks". Until 2027-01-01 it was the oldest day first, so a task 35 days
  late led every visit and an urgent one with no day sat last.
- **Today** (the home screen, capped so it never becomes a wall): **Do now**, one big card (the
  first of Your move) with Done / Tomorrow; **Your call**, one
  open question answerable in a tap (the rest on `/decisions`) and up to 2 tasks an agent asked
  something on (latest note starts with `⏳`); **Today** (overdue, due, started; 6); **Up next** (5);
  **With the agent** (3); then one line each to Backlog, Late, Clean up and idle agent sessions.
- **Backlog**: every open task, a chip per project (old `#/projects`, `#/project/<name>` land here).
- **Clean up**: one card at a time with keys. *Untouched* (parked or 14+ days: keep, in a week,
  drop), *Late* (its day passed: today, in a week, no date, drop), *Marked high* (not urgent / yes).
  Under the *Untouched* card the same pile by project, each with **Drop all**: one tap, and one Undo
  (20 s) puts every task back with its old date (`touch: false`), so they stay in this pile, and reopens the
  decision cards the drop withdrew.
- **Hand to agent** (on a task's page, in its `⋯` menu, in Clean up) tags it `claude`,
  his go-ahead, and sets it to `todo`; Take back removes the tag. The task page then shows the
  agent live (refreshed every 15 s): its state and what it is doing, the PR it opened, its notes.
  A queued task says "picks it up within a minute" only while that is true: once one has waited over
  15 minutes and the agent started nothing in that time (its last pickup note: `agent_pickup` on `GET /api/tasks`), its line
  and pill say it is not being picked up and when the agent last started a task (paused, busy or at its limit).
- **Capture**: one line, `Call the plumber #house-cleanup !1 zítra 14:00`. `#project`, `!1`–`!4`,
  a day (`today/dnes`, `tomorrow/zítra`, a weekday EN/CS, `24.12.`, `2026-12-24`, `next week`) and
  a time come out of the title and show as chips while typing. Enter adds.
- A task page (markdown body, notes, linked sessions with their live state) and search (`/`).
- The question card is shared with `/decisions` ([web/qcards.js](../web/qcards.js)).
- **One look, Night**: neon accents on a plain violet black, and nothing glows (his call 2026-12-23;
  `tests/test_design.py` fails on a glow). Its tokens are the only set in
  [web/tokens.css](../web/tokens.css); there is no theme switch.

API (JSON): `GET /api/tasks?status=open|all|todo,doing&project=&q=&due=today&stale=1`,
`GET /api/tasks/<id>`, `GET /api/tasks/projects`,
`GET /api/tasks/flow?days=14` (tasks filed and done per day, the page's "Done vs new" and "Your week"), `POST /api/tasks` (create),
`POST /api/tasks/<id>` (update fields; `"touch": false` leaves `updated_at` alone, for an undo; `if_status` writes only
while the task has that status, and `claim`, the taking session's id, makes the same claim safe to send again),
`POST /api/tasks/<id>/comments`,
`POST /api/tasks/<id>/sessions` (link a session id). Reads are open on the tailnet like the rest
of the hub; writes need `Authorization: Bearer $TASKS_TOKEN`, or a request from his own device: the hub asks
tailscaled's LocalAPI (`whois`) who holds the address `tailscale serve` forwarded in `X-Forwarded-For`, and that
login must equal `TASKS_OWNER` ([hub/whois.py](../hub/whois.py)). A `Tailscale-User-Login` header is never read: anything
that reaches the port could write one. The gate hook's `POST /api/gate/log` also takes one of his tagged servers.

**Agents** use [client/tasks](../client/tasks), installed as `tasks` on every machine
(`tasks add "Title" -b "runbook"`, `tasks ls --claude`, `tasks done 12 -m "what happened"`,
`tasks --help`). Run inside a Claude Code session, `tasks add` links the task to that session
(`CLAUDE_CODE_SESSION_ID`), and the project defaults to the repo it runs in. A task for the
session's own work is filed with `--doing`, in the same request, so nobody reads it as waiting. A hub restart or a tailnet blip is waited out (three retries over about 12 s; a write is
sent again only when the hub never got it), and a hub that stays down is a one-line exit. When every task a
waiting session filed (linked within 30 minutes of its last reply) is closed, `/api/live` reports
that session `done`: he did what it asked, wherever he did it. `GET /api/tasks/auth` answers 200
for a good token (the vault's probe for `TASKS_TOKEN`).

**How he uses it: Decisions and phone pushes, not this page** (from 2026-10-07 to 2026-12-13 through Telegram and
its Hermes bot, now retired). Most tasks are filed by Claude
sessions. **Only a task with the `claude` tag reaches the agent** (his call 2026-12-13; a model used to sort every new
task): Hand to agent, `tasks handoff` or his answer on a card puts it on. A task without it stays on his list, costs no
model call and gets no note. Every run it starts names its model (`client/agentrun.py` `MODEL`, Opus, at
medium effort): never the CLI's default, and never Fable, even when a repo conf asks for it (2026-11-29: the
default became Fable overnight and 72 unattended runs used it). Everything the agent says reaches him
as one short line in his Beacon inbox (the `notify` command; a phone push), starting with the task and saying what an
answer does (the agent's words are capped at 200 characters; the rest stays on the task). He answers its card on
Decisions; answer-dispatcher runs `task-agent reply <id> "<his words>"`: `merge` merges the agent's PR (squash, branch deleted) and
closes the task (it stays open while another PR its note names is), `drop` drops it and closes the PR,
`mine` keeps it his (the tag comes off), anything else is noted as his answer or change request and hands the task back to the agent (which continues on its
open PR's branch). Merging or closing the PR on GitHub instead works too (see the PR check
below). At most 30 agent runs in 24 hours (a log in `~/.local/state/task-agent`).

**The task agent** ([client/task-agent](../client/task-agent)) works what is handed over. A systemd timer on the home
server, kept with the Claude login, starts `task-agent launch` every minute (live since 2026-10-07, one launcher since
2027-01). The launcher does the chores, then starts **each ready task in a run of its own**, a transient systemd unit
`task-agent-run-<task>`, for as long as the box has memory for one more: there is no fixed number of workers (his "i dont
want any cap like this", 2026-12-13).
- **How many at once**: free memory (the kernel's `MemAvailable` plus the ZFS cache above its floor), less what the live
  runs may still grow into, less `TASK_AGENT_RESERVE_MB` (1536) for the box. A run sets aside what runs on its product
  really took: the 90th percentile of their last 30 peaks (`peaks.jsonl` in the state folder) and a quarter more, or
  `TASK_AGENT_RUN_MB` (2048) until five are known. Nothing starts while anything waited for memory in over 10 % of the last
  10 seconds, or while memory or systemd can't be read. The first task that does not fit holds the ones behind it, so a big
  one is never starved.
- **One at a time**: a task (`places/<task>.lock`) and a `TASK_AGENT_SERIAL` product (one Studio PC, one shared folder;
  `places/project-<name>.lock`) have one run. The lock goes with the process, so a killed run never reads as a live one.
- **What holds it**: the pause, the kill switch, the breaker, the plan's limit and the day's caps hold the launcher, and each
  run asks again right before it starts.
- **Only open PRs** (`TASK_AGENT_FINISH_ONLY=1` in the unit, until the pile is finished, task 2828): only a task whose own PR
  is open starts, by the hub (`own_pr` in `/api/loose`: the PR names the task, or a `👉 PR` or `tasks ready` note names the
  PR), and a move he tapped. The rest keep their tag and wait; Factory, Journeys and the job's own panel count them as held, not stuck. GitHub
  unread: nothing starts, and those pages say not read. The switch shows on the Jobs tab.
- **The day's money**: a run's cost is known only when it ends, so each sets its whole ceiling (`TASK_AGENT_RUN_USD`, 40)
  aside when it claims its task (`reserved.json`), and another starts only while spent, set aside and its own ceiling stay
  within `TASK_AGENT_DAILY_USD`: with 100 a day and 40 a run, two at once, and none once more than 60 is gone. A launched
  run that has not claimed yet counts too, in the money and in the day's runs. A checker or the fixer's retry asks again
  before it starts. A killed run's cost is unknown, so its whole share counts for the rest of that day. Started by hand
  (`--id`) a run always may. The tapped-moves instance goes one at a time and only looks at what is spent.
- **A failed run** is tried again by itself after 5 minutes, then after 20; the third in a row goes back to him, with one
  message. His word on the task, or handing it over again, starts the count anew. A run that crashes before it claims its
  task leaves nothing on it, so the launcher remembers its starts (`starts-<task>`) and treats them the same. A repo with
  its own checker counts its attempts itself, and a move he tapped comes back at the first failure.
- `task-agent launch --dry-run` says what it would start now and what holds the rest, and changes nothing. A lock in the
  state folder keeps a run by hand (`--id`) and the tapped-moves instance from doubling each other; neither stalls the
  launcher, which has its own. A run that could not start, or crashed, alarms as any failed unit does.
- A unit that still has `TASK_AGENT_SHARD=i/n` (the twelve fixed workers, 2026-11-28 to 2027-01) does nothing, except i = 0,
  which works one task at a time: the code may land before the units do.

Claude Code's auto mode refuses to install an unattended agent, so changes to that timer are made from a session in Ask
mode. The launcher takes the most urgent open `todo` tasks tagged `claude` first (not `parked`, nor one whose body says `Not before YYYY-MM-DD` or `Not before YYYY-MM-DDTHH:MM`, local time, until then). A run marks it `doing`, links the
session id it is about to run under and notes the pickup, then runs headless Claude Code
(`claude -p --permission-mode auto`, 80 minutes at most) with the senior-engineer steps in its brief in a fresh git
worktree of the task's repo under `~/agent-work` (cloned into `~/projects` first if
GitHub has it; never a checkout, which on the home server can be a live app). Unattended rules: code stops
at an open PR noted on the task (`👉 PR <url>`, left `doing`), work with no code is done and
closed, and a question for him is a `⏳ Needs you:` note. Afterwards it sends one line to his inbox
(`notify`): the run's structured `phone` answer (`--json-schema`), never the last line
of its reply, which his setup fills with a `⏳ Needs you:` block. A task with a `⏳` question, or whose run ended with no outcome on it (no PR, no
question, not closed), goes back to `todo`: a question without the tag, for his answer; a failed run or one that broke off
(the hub gone mid-run, a bug) with the tag, for its next try, and without it after the third ("A failed run" above).

Loose ends, every run, quietly (a task note, no push):
- **Dead runs**: a `doing` task whose last note is this box's pickup, while no run holds its
  lock, was left by a run that died (a reboot, a kill). The first time within a day it goes back
  in the queue; otherwise back to him without the tag. While another task-agent instance of the box
  (task-agent-moves) holds its run lock, nothing is swept: the pickups look the same, and before
  2026-11-28 it reset the main agent's live task a minute after pickup.
- **Merges only he can do** are one card on the task (the change in words, why it is his, the link): asked once while the
  card waits whatever is pushed, never over a session's own card for the same PR, again on top after 2 working days, and
  gone by itself once the PR is merged or closed.
- **Stalled runs**: a run whose session transcript (or a subagent's) hasn't changed for 15 minutes of
  working time (`TASK_AGENT_STALL`, seconds; the usage brake's holds don't count) is killed and noted as
  stalled, instead of waiting out the 80-minute limit. No transcript yet never counts as stalled.
- **Never two on one task**: a run reads the task once more right before it claims it, and the claim itself is one write
  on the hub (two tasks were built twice at once on 2026-12-15).
- **The plan's usage limit** is not a failed run: the task keeps its place in the queue, and nothing starts before the
  reset the limit's message names, in the zone it names (`limit-until` in the state folder). A task that meets it three times since his last word is his.
- **Trying again**: a failed run as in "A failed run" above. A run killed mid-way (a reboot) goes back in the queue once, and
  one that could not start (its machine busy) at most 4 times a day.
- **PR check** (every 10 minutes, `gh`): a `doing` task whose newest note names a PR, with none of
  its PRs still open, moves when GitHub says so: merged → `done`, closed unmerged → `todo` without
  the tag, with the words said on it. A PR closed as "combined into #N" keeps its task waiting for #N instead. A task
  with a later note (a review ask, a question) has moved past its PR and is left alone. Before this, a PR merged on GitHub left its task `doing` for good (34 of them on 2026-11-01).
- Each housekeeping step (page answers, PR check, sweep) fails on its own: a hub blip in one
  never stops the others or the queue. `task-agent --dry-run` shows the queue and the prompt.
- **Goes on where it stopped**: each run writes its chat, folder and branch to `places/<task>.json` in the state
  folder. The next run on that task (after a time limit, a stall, a reboot, or his answer) resumes the
  same chat in the same worktree, unsaved work included. Past 600k tokens, or when the chat can't be resumed, a new chat
  starts in that worktree and is told so. A repo with its own run setup still starts each attempt clean.
  A chat he has open is left alone: the run is a new one, told which
  folders hold unsaved work. A merged branch: the same chat goes on from the default branch.
- **Too early**: a run that must wait calls `tasks handoff ID "<next step>" --at <time>` on its own task (or leaves a
  `Not before` in the body). The task keeps its `claude` tag, a `⏰ Set for later` note says when, and the queue starts it
  then. The 6th time in a row without a word from him it is given back.
- **What the gate leaves to the owner** follows claude.dev "Rethinking Claude Code best practices" (2026-12-16): the files
  that decide what passes, sign-in and secrets, the database shape. A rule goes only when a replay of merged PRs shows it
  held safe ones (2026-12-22: token counts and lists of field names read as keys).
- **Without `~/.claude`** the repo's own `.claude/settings.json` still refuses merges and what can't be undone; in a
  cloud session `.claude/hooks/on-stop.sh` also runs the fast check at a turn's end, at most three times per change.
- **Pause**: `task-agent pause` stops everything it does on its own (no
  runs) until `task-agent resume`; the PR check, the dead-run sweep, his replies and
  `task-agent --id N` keep working. A file (`~/.local/state/task-agent/paused`), so it survives
  reboots and deploys. Not paused today (it was 2026-11-01 to early December, his call).
- **Scoped mode** (`TASK_AGENT_ONLY=project:tag`, set in the since 2026-11-21, task
  1744): only `claude` tasks of that project with that tag are worked (today `clean-the-snow:discord`,
  the bugs the Discord watcher files); no page answers, no PR check, and the pause above
  doesn't apply. Stop it with the timer.
- **A repo's own run**: `.claude/agent/task-agent.json` in the repo (clean-the-snow has one) gives a
  `preflight` command run before the claim (fails = the task stays queued, retried after
  `preflight_backoff_min`), a `brief` used instead of the default one (his global core rules are appended), `mcp_config` + `settings` (only those MCP
  servers, its guard hooks, no Chrome), `env`, `proof_env` (a folder whose images go with the report,
  `--photo`) and `from` (the message's header).
- **Its independent checker** (`checker` in that file, task 1744, 2026-11-21): when the run's last note
  claims a fix (`⏳ … Otestuj`) and it changed the game, a fresh jailed run that never saw the fixer's
  session (own worktree and Claude config dir, no hub, no Bash) gets only the bug report, the fixer's
  shots and the real diff from the Studio gate's log, plays it in its own Play through the gate's check
  mode (no edits) and answers pass / reject / cant_verify. A reject goes back to the fixer once, then a
  fresh checker; a pass without its own `before-*` AND `after-*` shot counts as unverified (the open
  question is withdrawn during the check and asked again after it). One inbox message at
  the end says what the checker saw (`🔎 Nezávislá kontrola: ✅ ověřeno` / `⚠️ neověřeno`). Why:
  clean-the-snow `docs/research/independent-checker-2026-11-21.md`.
- **When the checker decides** (autonomy line he approved 2026-11-28, ai-brain `agent-playbook/autonomy-line.md`): for
  tasks matching the repo's `checker_decides` (tag → a line the body must hold; Clean the Snow: `stats` with a
  `stats-key: ScriptError:` line, and `discord`), a checker pass stands in for his Play: task-agent notes
  `✅ Ověřeno kontrolou` (its own word) and queues the fixer's OK run, which strips the dev-only switch. A `stats` fix then
  ends with a `📦` note and waits, tagged `publish-wait`, until game-stats-signals (the game box's stats job) sees a publish
  and a full day after it: the script's errors at most max(2, 5 %) of the day before → done with both numbers, else
  `📈 Po vydání chyba pořád padá` and back to the agent. That pass and that hand-back each start a new attempt count.
- **Its guardrails** (task 1744, 2026-11-21): at most 2 fix attempts per bug (counted from the task's notes;
  his reply allows more), then ⛔ to his phone with what was tried; `--max-budget-usd` per run, a ledger and a cap
  of 30 runs in 24 h and $100 a day at API prices for all runs together (a run's whole
  ceiling is set aside while it goes; a tapped-moves instance counts its own, with $25), his plan's week and paid extra usage (claude-usage poller) as hard stops; 3 failed runs in
  a row stop it (circuit breaker); `stop` / `start` replies or `task-agent stop|start` (kill switch: the agent
  runs going end within 15 seconds, a regression suite that is playing plays out and nothing starts after it; `TASK_AGENT_STOP_DIR` lets another instance, task-agent-moves, obey the same stop). The repo's `criteria_dir` holds each bug's frozen "Done when" (written at filing; none = a question for
  him, no fix); its `suite` runs right before the fixer and after its claimed fix (worse = rejected); its `lock`
  re-checks Studio's Team Create before the checker. `task-agent scorecard` (per bug: runs, minutes, cost, verdict,
  his answer; Mondays a Czech summary); a report he leaves unanswered is recalled after 2 days, closed after 7.
- **Merges below the autonomy line** (`sync-prs`, every 10 minutes and at once on a hand-off: `tasks ready` makes one
  best-effort connection to the settings' `agent.gate_wake` ("host:port"), a tailnet-only socket on the gate's box
  (linux-setup `task-pr-wake.socket`) whose only act is `systemctl start --no-block task-pr-sync.service`, so a wake
  during a pass joins it and never runs a second one beside it (a pass that already read the PRs leaves that hand-off
  to the next tick); a miss waits for the next tick, his call
  2026-12-13: events over minute timers; he chose the gate 2026-11-28 after the research in
  ai-brain `agent-playbook/automerge-*.md`): a repo's `.agent/automerge.json` (or `.claude/agent/automerge.json`) lets
  the PRs its unattended task-agent runs opened into its production `base` by themselves. The rules are read only from
  the repo's default branch on GitHub, and only when its `base` branch holds the same copy. Which repos have one is
  read from GitHub too (one GraphQL query over the owner's unarchived repos, plus the checkouts under the projects
  folder), so a repo needs no checkout on the gate's box, and a worktree or another session's branch with looser
  rules changes nothing. **A repo of his own needs no file** (one rule for all his projects, his yes 2026-12-27, task
  2828): with none on GitHub, `docs/automerge.starter.json` is its rule as it stands, into its default branch
  (`default_repos` in `client/task-agent`). That covers only a repo GitHub lists as his (no fork, not archived) whose name
  is in the settings' `agent.merge_default.own`. A name in `agent.merge_default.clients` (client sites: his click), in both
  lists or in neither is not covered, and with the lists missing or unreadable, or GitHub not answering, no repo is. It
  asks for one thing more than a rules file: on the PR's head a GitHub Actions job named for tests (`tests`, `unit`,
  `e2e` …, or the standard's one `check`) passed, and that head has test files; a name that also says deploy, lint or scan
  does not count, and linters, scans and preview deploys alone
  leave the PR to him. A repo's own file always wins, also a broken one (then nothing merges there). To give a repo its
  own rules, copy the starter to `.agent/automerge.json`: with no `repo` it is the rules of the repo it sits in, with
  no `authors` only the owner's own PRs count; a product with outside users sets `base` to `dev`. A PR qualifies only with the `agent-run`
  label, which the task agent sets after a run on the PRs that run's own session named in its notes (its task's repo,
  opened after the claim or labelled by an earlier run, still open) and records the head it left (`agent-labelled.json`
  in the shared control folder): the agents push as his login, so a PR a session left open for his look has none,
  and a later push by anyone but GitHub's own update-branch merge holds it. A session hands its own finished PR over
  with `tasks ready <task> <pr>` (his call 2026-12-12: sessions never merge their own PRs, the gate does): it sets the
  label and notes the exact head it checked on the task; the newest such note from a session counts as the head, a
  later push needs `tasks ready` again. `tasks ready` refuses unless the task is doing, belongs to the PR's repo and
  already names the PR, and the head is the one the session checked (its checkout's HEAD, or `--head`); jailed runs
  can't write a hand-off (TaskProxy refuses it), and the gate reads one only from a session on a task of the PR's own
  repo. Leave the task doing: the merge closes it. Fail-first runs in CI, never on a home box (agent-written tests are
  not run outside a sandbox): `scripts/fail_first.py`, part of `scripts/check`, makes a change to code and tests red
  unless at least one changed `tests/test_*.py` fails on where the branch left `origin/main` (only the change's
  `tests/` files laid over it) and passes on the change: a test that can't fail proves nothing. Pure renames don't
  count as changed tests; a follow-up push is judged as the whole change. A change that may not bring one (a pure
  refactor) says `Fail-first-exception: <why>` in a commit, and the gate then leaves it to a person.
  Every other rule a PR must meet: it comes from the repo's `authors`, never a fork; the title's kind is listed
  (`"types": ["*"]`: any plain-words title) with no breaking `!` and no `BREAKING CHANGE` in the title, body or a
  commit; no commit carries `Quality-exception:`; no file
  (old or new name, any case) matches `deny_paths` or comes without a readable diff (binary, too big); no new module is
  named like a standard library one (it would replace it for the scripts next to it); no added line outside tests
  matches `deny_patch` (schema, data deletes, keys) and no removed one `deny_removed` (a key check taken out); no test is weakened (fewer lines, deleted, renamed
  away, a skip or `.only` added); it is small, up to date with the base, has at least `min_checks` checks all green and
  a fresh review passes it (once per head) against its doing task's goal and the merge policy (auth, keys, checks,
  the merge machinery, the database shape and deletes are not passed; nor a behaviour change with no test that fails
  without it, tests that assert nothing real, or far more tests than the change needs); the reviewer also follows the repo's `REVIEW.md` as it stands on the PR's base
  branch, never the PR's own copy (`review_rules` in `client/agentrun.py`; Anthropic's Code Review reads it the same way);
  no doing task names it = held. Merged with
  `--match-head-commit` (his `merge` reply and a tapped move's own PR too: only the commit that was reviewed), the repo's
  `rollback` comment first. A diff over 60,000 characters is held: the reviewer can't read it whole. A merge call that
  failed or hung is looked up on GitHub, so one that landed still counts for the cap and the breaker.
  In `hours` only, every day (his call 2026-12-13: he works weekends), at most `per_day`; a later `Revert "<title>` or
  `revert(area): <title>` on the base stops that repo for good and alarms once (`_stopped`/`_titles` per repo in the
  state's `automerged.json`); the kill switch stops it. The rules file sits under a denied path, so changing it always needs
  a session's or his merge. `task-agent sync-prs --dry-run [rules.json]` lists every open PR and why it is held,
  without reviewing, updating or merging (the file stands in for its repo's GitHub copy, and must name its `repo`).
  Handed-over PRs it may never merge (a denied path, a denied line, a loosened check) get one `⏳ Needs you: merge …?`
  note per task naming them all, again only when those PRs or heads change (`_told` in `automerged.json`), so they
  reach him instead of waiting unseen; it runs with the gate's passes (merge hours, below the day's cap).
  Beacon's own `.agent/automerge.json` (2026-12-01, tasks 2213, 2221): its autonomy line says it lands alone, but the
  unattended runs stop at a PR, so 27 finished PRs sat open. It denies the approval gate and merge machinery
  (all of `client/` but `cards-check` and `endings-backstop`; `hub/questions.py`, whose tables decide what
  counts as his yes), money, every file `scripts/check` counts as check
  configuration (a test parses that list), sign-in and proxy code, and the schema capture; a column added inside a
  `CREATE TABLE` fails `tests/test_sqlite_ddl.py` unless the denied capture changes too. Widened 2026-12-31 (his words: he
  merges by hand only what is really dangerous): up to 3000 lines (the `PR size` check warns over 400), the nav, the look, the
  example settings and `hub/server.py` land alone. Who gets into the hub is held by `tests/test_access.py` instead: it asks the
  running server every route without a login and with an agent's token and compares with `tests/access.json`; both are denied,
  so opening a route to the network, or an owner-only action to agents, waits for him. The fresh reviewer reads a diff over
  60,000 characters whole, in up to 8 parts side by side (`parts_of` in `client/agentrun.py`); every part must pass.
- **Memory per product** (playbook move 6, 2026-11-28): `TASK_AGENT_MEMORY` (default `<work>/memory/<project>/`)
  holds `progress.md`, one line per run (date, task, how it ended, its phone line), and `lessons.md`, the runs' own
  optional `lesson` answers (one sentence; repeats dropped, newest 40 kept). Every run's prompt starts with the
  lessons and the last 10 runs (whole lines, at most 2 + 1 KB) between markers, as agents' notes, not instructions. task-agent writes
  both after the run, never the agent: a jailed run writes only its worktree, and a repo file would need a PR.
- **Unscoped again** (2026-11-28): with no `TASK_AGENT_ONLY` every `claude` task is worked. A product
  whose preflight just failed (its machine off) steps aside for `TASK_AGENT_PREFLIGHT_WAIT` (15 min) so the queue goes
  on; answer-dispatcher treats every task the agent picked up as its own (`task-agent reply`); the default prompt says
  his commit-to-main and self-merge rules don't apply to an unattended run.
- **Nothing sent in his name** (2026-11-28): every run `agentrun.flags` starts gets `--disallowedTools` with
  `agentrun.NO_SENDING` (Gmail send/reply/forward, Calendar invites, mail CLIs, `gh issue comment/create`); drafts stay.
- **Settings a run gets**: the launcher passes its own `TASK_AGENT_*` on, with `TASK_AGENT_SLOT=1` and its unit's name,
  and no token (a unit's settings are readable on the box). `TASK_AGENT_CONTROL` points another instance at this one's
  folder for `pause`, `stop` and the breaker's streak; each pickup names its unit, so a sweep knows whose it is.
- **Tags:** an agent never starts an `auto` task (an agent proposed it) until he adds `claude`; `needs-spec` waits like
  `parked`.

The list API carries each task's
`sessions` (ids) and `last_note`, which is what Now reads.

**Context.** The task is the agent's prompt, so the session that files it writes what only it
knows into the body: the why, what was decided, the files, a `## Done-test` (the `tasks` skill
says so). On top, the agent's prompt quotes what he typed in every session linked to the task
(the one that filed it, usually on the Mac), taken from the hub, which has every machine's
prompts within seconds (`GET /api/session?session=<id>` with the token; `machine` is optional), at most 15
prompts and 8,000 characters. Replies aren't in the hub; for those the agent reads the whole
conversation from gbrain (`get_page`, slug = the session id, `fuzzy: true`; search can't find a
session by id), where a session lands about 5 minutes after it last spoke (checked 2026-10-07).
Neither needs the Mac on: the hub and gbrain run on the hub's server, so a task filed on the Mac keeps its
context once the Mac sleeps, provided it was awake for those few minutes after filing. Work
that exists only on the Mac (uncommitted, unpushed) is out of the agent's reach.
A task with no Done-test gets one written into its body first, or a `⏳` question.
The brief (and a repo's own brief, ahead of its steps) first tells the agent to open every skill its rules or skill list name for that kind of work: with only the numbered steps it opened the right skill in 9 of 22 test requests, with that line in 22.
Before any PR: the repo's check green, a docs pass, and an independent review of the diff by a fresh subagent that never saw its reasoning (or the code-review skill at `medium`), every finding fixed or answered in the PR body.

An older tracker's open tasks were imported once (`source = <tracker>:<id>` keeps them traceable).

## Decisions: http://beacon/decisions

Agents stop waiting on him: every question goes to one page, and every answer is kept as a
decision, so a later review can turn answers he keeps giving into standing rules and stop the
asking ([hub/questions.py](../hub/questions.py), [web/questions.html](../web/questions.html)).
Any name serves the decisions page at `/decisions`; the old path `/questions` redirects there (the API keeps `/api/questions`).
`tasks decide` is `tasks ask` under the page's new name.

- **What comes first** (`web/first.js`, task 2861): the deck opens on *Top*: the card of an urgent task, then the ones an
  agent paused its work for, by their task's priority (`task_priority` in the list), the newest first; a card up for
  more than two weeks lets newer ones go first. *Newest* and *Oldest* are one tap away.
- **A question is a state of its task** (task 1776, 2026-11-22, after ?139 fell between two pickers): every
  question belongs to a task, the asking session's own, else a small `decision` task the hub files (dropped
  again when the question is withdrawn); a task with a blocking question open shows `waiting_on_him`.
- **Taking an answer never makes a task done** (2026-12-14: a paywall redo showed Done while its session still
  worked on it; 80 of the 100 hub-filed tasks of the 45 days before had closed on his answer alone). A filed
  `decision` task ends one of two ways: **done** only by whoever did the work, with its result (a fresh run's
  `tasks done -m`, or a resumed session whose reply opens with ✅), else **dropped with a ↩️ note** that his
  answer went back to the session that asked and the work goes on there (its chat took it, it was typed into
  its terminal, it had already gone on with his pick, or its resumed reply was not ✅). A closed task shows no "Working on it now", even when its session works on other things.
- **Every answer** (page, his note on the task, `tasks answer`) waits to be taken by an atomic claim
  (`/api/questions/ID/claim`), so it is carried out once. The asker never waits live (task 1884: a background
  `tasks wait` re-woke it at every shell timeout and burned the usage limit); **answer-dispatcher**
  ([client/answer-dispatcher](../client/answer-dispatcher), the home server, every minute) takes it after 60 s:
  - the asking session mid-turn: left alone until the turn ends (never two agents in one folder);
  - its chat open and idle: 4 minutes for his next prompt there, which hands the answer in (`tasks hook-prompt`);
    after that a fork carries it on, and the chat's next prompt is told it was done elsewhere;
  - same work: that session is resumed with his answer (`claude -p --resume`, `--fork-session` while open,
    80 turns at most);
  - other work (a card whose project differs from its task's), a session on another machine or past 600k tokens: one
    fresh run, told why it replaces the asker. Size alone sent 10 of 21 answers to a new chat until 2026-12-26 (the
    line was 200k, 100k when idle);
  - answered while the asker's turn still runs: its Stop hook (`tasks hook-stop`) takes the answer when the turn ends and
    the same chat goes on with it, on every machine (an idle chat on another machine can't be woken: a fresh run);
  - the scoped task agent's task: `task-agent reply`; a merge there runs in a unit of its own (`answer-run-*`, 20 min),
    since its review takes longer than a tick may; the default a non-blocking asker already went on with:
    only marked taken.
  Runs go in units of their own (`answer-run-*`, 5 at a time, 30 an hour, held only by the paid usage brake); a result
  becomes a task note, only a failure reaches his phone. An answer queued 2 hours behind the cap (not the brake)
  sends one alarm, and so does one whose chat has been in the same turn for over 2 hours.
  Once taken, his answer is also a note on the task (`decisions`). An answer untaken for 15 minutes sends
  one alarm to his inbox (the watchdog).
- **Asking** (`tasks ask "Q?" -o "my pick" -o "other" -k merge`): the agent's pick is the default
  (the first option, or one labelled `(Recommended)`), it goes on working with it and ends its turn; when he answers, answer-dispatcher resumes that
  same session with his answer (`claude -p --resume`, a fork while it is open). No background
  `tasks wait` (task 1884): it re-woke the session at every shell timeout and burned the usage limit;
  `tasks wait` now stops after 10 minutes and is only for a chat he is in live. `--blocking`, or no default at all, means the agent holds the work that depends on it. An asker that decides to hold the work after asking runs `tasks block ID`: the same card turns blocking (never withdrawn and asked twice).
  `-k` is a short kind (merge, scope, design, naming, copy…) that groups like questions.
- **A draft he edits** (`tasks ask "Send this mail to Anna?" -o Send -o Skip --draft FILE`, tasks 1904, 2467): a text that
  goes out in his name (a mail, a message) shows on the card in a box he edits; his answer brings it back word for word.
  `draft` is the text as asked; `draft_final` on an answered card is the text he left, set only when his answer came
  from the card with the box. An answer without it (Labs talk, the desk button, `tasks answer`, a note on the task, an emptied box)
  approves no text and the agent is told to send nothing. Undo keeps his words in the box; answered some other way after
  that, they become the draft for the next try. Every agent hears the same lines, whatever way the answer
  reaches it (`draft_said` in `client/tasks`: a live chat, a resumed session, a fresh run). A draft card always blocks,
  no standing rule answers it, and it needs no `--see` or `--step` for the sending: the agent sends after his tap.
- **Every other question lands here too.** A task agent `⏳` note on a task becomes a
  question (kind `task`), in place of the open card it asks again: the same words, whoever asked; the same author's
  earlier note card; or a card that author filed with `tasks ask` in the 2 minutes before, which the note only rewords
  (`reworded`: no other word on both sides, number or "not"); every other open card stays. His
  note on that task, wherever he wrote it (the task page, the tasks CLI), answers it when it is the only open
  question there (a session's reply card is not one); with several, none is answered and a ↔️ note
  under his names the open ones. Closing the
  task (`done` or `dropped`, any way) withdraws its open questions with the note `task closed`
  (answered ones stay; reopening the task doesn't bring them back), and the hub withdraws any
  left on closed tasks each time it starts (a line in its journal says how many). An
  AskUserQuestion he answered in a chat is logged by a PostToolUse hook (`tasks hook-ask`).
  When he types a message instead of tapping (task 2076), the dialog returns a placeholder, never stored: the
  hook reads the message he typed from the transcript, or, when it is not written there yet (the usual case: it
  lands a few seconds after the dialog's result), keeps the dialog in `~/.cache/tasks-hook/<session>.<call>.typed`
  and the Stop or next prompt hook stores it; a dialog of a session that ended first is settled by any hook on the
  box once its transcript has been quiet 15 minutes. Only a message he typed counts; with none (or none found
  in an hour) its card is withdrawn, never logged as his answer, and an answer he gave on the page meanwhile stands. The hub refuses the
  placeholder as an answer and lets a chat answer stored as it be corrected once
  (`scripts/backfill_typed_answers.py`).
  While its dialog shows, the same buttons are a card (PreToolUse). An answer he gives on that card instead
  (task 1990) can't reach the chat: a dialog holds its turn until he taps it there. answer-dispatcher reads the
  chat's transcript, sees the dialog still has no result and forks the chat with his answer at once (one fork for
  all questions of the dialog, once none is open), instead of waiting for a turn that can't end; a Claude Code in a
  herdr-core terminal is forked the same way while the dialog holds its terminal. Chats on another machine are not
  covered (their transcript is not on the dispatcher's box). A later tap on the
  old dialog is told by the PostToolUse hook that the web answer won and a copy carries it on; a tap before any fork
  started takes the answer for the chat itself, so no fork starts.
  The same hook files a question shown in the desktop app's next-step box (`mcp__ccd_turn__wrap_up`: buttons =
  options, the first = default, tied to the session's task); his next prompt answers it when it equals a button, else the
  session is told it is still open (`tasks hook-prompt`).
  Land the plane (`tasks hook-stop`, 2026-11-22): a reply starting ⚠️ goes back once unless a task command ran that
  turn, and one starting ❓ unless the question went to http://beacon/decisions (`tasks ask` or the next-step box).
  A ⚠️ reply that waits on him (his OK, look, answer or hands, in the reply or in the note it wrote: `WAITS_ON_HIM`),
  or whose task stands on a 👤 step, needs a card too: a note is not enough, and only `tasks ask`, the next-step box
  or a card already open on its task lets it end (2026-12-15: an OK left in a note never reached Decisions). Waiting
  only on his Merge click is the exception: `tasks ask` refuses that as a card, so a task note is enough.
  A command the hub or the CLI refused does not count as run.
  A plan the owner carries out himself (3+ list items that start with an order, `hands_plan`) goes back once when no
  task holds it: the session files the task with 🤖/👤 steps and asks his next 1-3 steps as a `--step` card; each
  "Done" resumes it for the next ones (task 1891: ideas used to die as a ✅ how-to in a chat).
  `tasks handoff ID "…"` leaves the rest to the task agent: noted, todo, `claude` added (never on an `auto` task).
  It starts within about a minute; `--at YYYY-MM-DDTHH:MM` writes `**Not before …**` into the body so the agent waits
  till then (a check after tonight's run), and the command prints which of the two will happen.
  A reply that promises this session acts later by itself ("Tomorrow morning I'll check the run log", "zítra ráno to
  zkontroluju": a first-person future and a time in one sentence, `later_promise`) goes back once, before the ⚠️/❓
  checks, unless a linked task waits on a timed hand-off; "once it finishes" passes when the Stop input's
  `background_tasks` or `session_crons` will wake the session, and a step he starts ("write it here and I'll…") passes.
  The session makes it true (`handoff --at`) or says who does it, then corrects the line (task 2455: about 9 such
  promises in 3 weeks, none backed by anything).
  A `tasks ask` question he answers in the asking session's own chat is logged with `tasks answer ID "…" --chat`:
  it lands in the log as taken, so answer-dispatcher never runs it a second time (never withdraw it).
  `tasks answer`, `withdraw`, `wait`, `see`, `block` and `steps` refuse a card the calling session didn't ask, unless
  `--about` repeats its whole question; `--chat` never works on one. A guessed number once put his answer about his
  iPhone on another session's disk question (2026-12-27). Such an answer waits to be taken like a tap on the page, so the
  asker hears it, and the command tells the recorder not to do the work. A session that carries another's answer out
  itself adds `--here`: taken by it in the same write, and the asker is told so on its next prompt.
- **The page** (plain words, no slugs or machine names, so it never reads like a dev tool): questions
  the agent stopped on first, then the ones it is going on with; each card has the project name, the
  question, big answer buttons with the agent's pick marked *Suggested*, his own words with a send
  arrow, *Remember for next time* (a standing rule) and *Not needed* (withdraw). A card on a task has `⋯` by its
  title: *Not needed*, or *Drop the whole task* (the task and every open card on it; Undo brings all back). Long context folds
  under *More details*. Undo works until the agent took the answer; it also brings back the older cards that answer
  took off the deck and the task filed only for the question. A card he put off or opened again has a new week before it
  expires. Dismissing or putting off a card already settled on another device is refused, and the page says so.
  On a computer the card's own-answer box has the cursor, and in it (while empty) 1-9 picks that answer
  and ← → move between cards; the phone keeps taps and swipes.
- **History** (the log): newest first. `tasks questions --answered --since 30 --json` and
  `tasks questions --kinds` (per kind, how often he took the agent's pick; a rule's answers and page feedback are not his) are the data for a review run.
- **Bad questions** (one log): every new card is checked by plain rules (no context, nothing to tap, the
  same words as another open card) and the reasons kept on it (`lint`); `tasks ask` is refused on them, so the
  asking agent fixes the card before he sees it. His 👎 on a card (`…/flag`, his login only; the typed text is
  his why) lands in the same log, notes the asking task, and is shown to every agent right after its next
  `tasks ask`. Read it at `GET /api/questions/bad` or Labs (`bad_questions`); Labs `card_lint_rate` gives the
  failing share per way a card is made (chat buttons, session endings, task notes, `tasks ask`) per week.
  Chat-button cards carry the session's name and the words that lead straight into the buttons (task 2379).
- **Fresh cards** (task 1942, after three 👎 for asking what he had answered): `tasks ask` on a task where he
  answered in his own words (not the agent's pick, last 7 days) is refused once per session with those words, and
  again after each new answer of his; a look or approval card for finished work first gets a fresh reviewer
  against each point (a sketch or draft he asked for skips it: the agent lists its faults itself). His
  answer takes the same session's older open cards on that task (asked 10+ minutes earlier, not to-dos) off the
  deck. A session in a folder outside git (an Unreal game) files under that folder's name, like the usage
  collector names it.
- **Relevance check** (`client/cards-check`, task 1989): twice a day Sonnet (at most 4 calls a run) reads every
  open card older than an hour (10 to 20 cards a call; past 20 a call the rest wait for the next run: never-read cards
  go first, then those read longest ago, `~/.local/state/cards-check/checked.json`) next to
  its task's latest notes, newer cards on that task (answered or withdrawn too) and the machines' live state,
  and withdraws the moot ones (what it asked already happened, can no longer matter, or the machine is fine
  again) with the reason on the card and its task; age alone never counts. Age is only the fallback: a card nobody
  answered in 7 days leaves the deck. With `--tasks` (both timer runs; that pass keeps one of the 4 calls) it
  also reads to-do tasks untouched for a week and files one "Park N old tasks?" card; nothing is parked before
  his yes, and a task proposed once waits a month (a refused card proposes nothing and fails the run).
- **Card rules** (`hub/cardrules.py`): the owner's rules about cards (a file outside the repo, settings
  `paths.card_rules`, `- ` lines under `## Rules`) plus one rule per 👎: Haiku reads the flagged card once (with
  his words, or after a few minutes without them) and either names the rule it already broke (a repeat) or
  writes a new one; taking the 👎 back drops it (30 lessons a day at most, on /ai under the hub's service).
  `tasks ask` prints the rules under every card and every refusal; the reword of a session's ending card writes
  under them, and runs before the card is filed (no plain card that changes seconds later). A session reply with
  no question in it makes no card. What was held back (refused asks, dropped
  endings, rewords, lessons) is logged in `card_checks`: `GET /api/questions/rules`, Labs `bad_questions`.
- **Look**: every hub page wears the owner's website style: paper, cream cards, ink outlines, orange accent,
  Bricolage Grotesque + Inter (see *Design system*).

API: `GET /api/questions?status=open|answered|withdrawn|all&project=&kind=&q=&since=&task=1&pending=1`,
`GET /api/questions/<id>`, `GET /api/questions/kinds`, `GET /api/questions/bad`, `POST /api/questions` (ask; `strict`
refuses a card the lint catches),
`POST /api/questions/<id>/answer` (`answer`, `note`, `standing`), `…/reopen`, `…/withdraw`,
`…/applied`, `…/flag` (`note`; his login only). Same writers as tasks: his tailnet login or `TASKS_TOKEN`.

## Outreach and the job search: http://beacon/outreach

Beacon is a one-person hub (this repo); Outreach is its page for every lead list and research report. The job search
is built in: a nightly scout, a morning ad check and one card per company. **`jobsearch/README.md` tells the whole
story** (the pieces, the data folder, the scout's night, how to run it on the example).

![The job search, drawn from the example](shots/2026-12-14-job-search-example.jpg)

**Other lead lists: write one reader.** Besides the job search, the page holds no one's leads. It loads a Python file
from a notes folder (`OUTREACH_BRAIN`, default settings `paths.brain`) at `knowledge/reference/outreach/sources.py`,
reloaded whenever it changes. The smallest one:

```python
LIST = 'knowledge/reference/lists/gyms.tsv'
LABELS = {'gyms': 'Gyms'}               # group id -> the name on the page
WATCHED = [LIST]                        # files whose change rebuilds the page

def readers(o):                         # o: the page's helpers (o.p path, o.read, o.tsv, o.csv, o.clip, o.lead)
    def gyms():
        return [o.lead(name=r['name'], project='gyms', town=r['town']) for r in o.tsv(o.p(LIST))]
    return [gyms]
```

It may also define `FEEDS` (group id -> `[{job, what}]`: the background jobs that keep the list fresh, shown on top
with their last and next run from `/machines`) and `watched(o)` (files in other checkouts). A reader that raises hides
only its own list, never the page. Hand-kept leads can also go in `knowledge/reference/outreach/leads.json`
(`{"leads": [<the same fields as o.lead>]}`); they win over a list holding the same firm (same name, same town; a
district counts as its town). A lead's id, in links and moves, is its group, name and town.

**A card's fields** (`o.lead(...)`, defaults in `hub/outreach.py` `_lead`):

| Field | What |
|---|---|
| `name`, `town`, `web` | the firm; its logo is fetched from `web` once and cached (`OUTREACH_LOGOS`) |
| `project` | the group it belongs to (a key of `LABELS`) |
| `segment`, `know` | the role it is about; one line on what the firm does |
| `status` | `not contacted`, `drafted`, `sent`, `replied`, `meeting`, `client`, `rejected`, `dropped` (or the list's own word) |
| `next`, `touched` | the next step in words; the day it last moved |
| `chance`, `chance_why`, `person` | `high` / `mid` / `low` (any case; `medium` is `mid`) and why; who to write to |
| `facets` | `{"Where": [...], "Field": [...], "Open role": [...], "AI": [...]}`: the filter dropdowns, with counts; a card may hold several values. The page adds State, Reach (e-mail, phone, web form, website only), Chance, Type and Posted filters from the fields here |
| `ai`, `ai_why`, `posted`, `ad` | the most AI any role asks for (`native` / `daily` / `mentioned` / `none`) and the ad's own words; the newest open ad's date; `closed` when every ad closed |
| `phone_from` | where its phone number was found: `website` (their own), `directory`, `maps`, `osm`; left out = nobody wrote it down. Decides what the card says about calling, below |
| `moves` | the buttons, below |
| `detail` | the sections a tap opens: `[{title, rows, mail?}]` |

A `detail` row is `{label?, text, url?, path?}` (`path` opens a file in the page's viewer). Rows of a section titled
"Open roles" also carry `fit` (`high`/`mid`/`low`), `field`, `ai`, `ai_quote`, `posted`, `live` (`open`/`closed`),
`closed_since` and `checked` (the day an ad check last opened it). A section with `mail` (`{to, subject, attach,
body}`, plus `firm` and `where`, the firm and the form or site to send it through) draws as the mail itself, with a
send link and a Copy text button.

A row labelled Phone gets its `tel:` link from the number in its text, so every number can be tapped.

**May he call them** (`hub/callrules.py`): every lead with a number, outside the job search, says OK to call, Only with their
yes, Check first or Don't call, with the reason, as a word on its row, a box on its card and the Calls filter. The rules are
Czech law (an offer by phone needs the firm's yes; the module's docstring has the source). `POST /api/outreach/call`
`{"lead", "say": "no" | "yes" | "", "note"}` (his login only) keeps what the firm told him in `call_answers`, one row per answer,
a lead's newest counting. A yes needs a note and is for that lead only. A no also holds for every lead with the same number,
until the lead that said it takes it back, and takes the number's link off the page. Market shows the same state from the same
table (`Outreach.may_call`). Up next offers a call only where the state is OK.

**Finished, not sent** is the first tile: every lead with status `drafted` whose ad is still open, the longest since it last
moved (`touched`) first, with its next step. A next step saying "do not send" or "on hold" is only counted as held. The job
search's applications are one line, so they never bury the client pitches. Rules in `web/unsent.js`, tests in `tests/test_unsent.py`.

Sort: next move first, newest ad, recently active, best chance, most AI. The filters and sort live in the URL hash,
so a filtered view is a link.

**Moves: a button hands the next step to an agent.** `moves` is `[{id, label, icon, primary?, task, brief}]`
("Write the draft", "Rewrite the draft", "Drop it", "Draft a follow-up"). A tap (`POST /api/outreach/move`) files
the move's brief, written by the reader and never by the page, as a task in Beacon's task list; the task agent
(`client/task-agent`, an unattended coding agent that works through that list) picks it up, and the card shows it
working until the task closes. One open agent task per lead. The agent only drafts; sending stays a person's step.

**Pay: what the work pays** (`/outreach#pay`, the job search's second tab; `web/outreach-pay.js`, `web/pay-math.js`). One job in
one region: where an asked pay sits among the people who do it, every region on one scale, the middle pay per year, the ads
open now and the ads filed each month, and the scout's picks that state a monthly pay. `GET /api/outreach?part=pay` answers
`{summary, home, ask, finds}`; `ask` is empty for anyone but the owner. `jobsearch/pay.py` computes `summary` from the raw
archive (`JOB_MARKET_DATA`, never in git) into `market/summary.json` in the data folder, at the end of `jobsearch/market.py`'s night:

| Part | Kind of pay | Source and limits |
|---|---|---|
| `survey.rows[role][region][year]` = `[people, d1, q1, half, q3, d9]` | surveyed: gross a month with bonuses, private sector | ISPV / RSCP yearly tables, 2017 on (the older `.xls` are not read). The newest regional file's pay wins; while the pay is unchanged the table's exact headcount stays. `people` is how many employees the figure stands for, not a sample size; under 500 the page marks it. The survey leaves small groups out: such a region shows the whole country and says so |
| `ads.rows[role]` = `[[region, people wanted, pay from, open to non-EU workers]]` | advertised: the lowest pay the ad offers, `0` = none for a full-time month | the labour office's full file of one day. Most IT ads there are filed for work permits, so the pay is a floor. An ad that names only a town gets the region the other ads give it |
| `filed` | none | vacancies per month from the daily change files, from March 2026 (before it they hold about 70 records a day); `kept` of `days` files were published |

Surveyed and advertised pay never share a chart or an average, with one marked exception: each of the scout's picks is drawn
against the surveyed middle pay of its job, as a line in the survey's colour. Only when its title names one job (`role_named`),
in the region its place names (`region_named`), else (or under 500 people) in the whole country; no match, no line. Under 10 ads the page shows a count, no middle pay and no trend.
Labs source `job_market`. Roles, home region and ask: `[market]` in `profile.toml`. Tests: `tests/test_jobpay.py`.
The night fails (and alarms) when its full file is not on disk after 04:00, when a file the source lists could not be kept, or
when no change file came for over 2 days; a shorter gap is the source's own (`gap` in `last-run.json`), no alarm.

`tests/test_jobsearch.py` builds the example's cards through the same code the page uses, so a change that breaks
the example fails the tests.

## Market: http://beacon/market

Who in a city could want a new website, who already has an AI-built one, which niches can pay, and whom to approach first
(`hub/marketmap.py`; page `web/market*.js`). The hub only reads: an engine outside this repo writes the files into the
brain checkout (`OUTREACH_BRAIN`, else `paths.brain`), under `knowledge/reference/outreach/market/`:

| File | What |
|---|---|
| `<city>.json` | the market: funnel, niches, firms, AI-built counts, sources, limits. Every city with a file is a button on the page; the one with the most firms comes first |
| `<city>.base.json` | the map under the pins: GeoJSON of kinds `city`, `district`, `river`, `road`, `label`, with `credit` and `credit_url` |
| `_problems.json` | what troubles the owners of each niche, the same for every city: `{niche: [{problem, cost, fix, measure, ask, proof, sources}]}`. Shown on the niche and the firm, and the letter starts from it. May be a link to the research file |
| `_places.json` | where to sell next: `{made, countries, cities, next, head_to_head, warn}`, each fact with its own source and year. The whole format is in the docstring of `hub/places.py`; only the names are needed |
| `_tools.json` | what more than a website each trade could buy (a calculator, a configurator, live 3D …): kinds with price and proof, trades best first, what else people customise, what to leave. The whole format is in the docstring of `hub/sitetools.py` |
| `<city>.tools.json` | which of those tools was seen on the saved pages of each site: `{host: {pages, has, asks, does}}` |
| `shots/` | pictures of some firms' sites, named by a firm's `shot`; `<shot>.desk.jpg` and `<shot>.phone.jpg` are its two screens alone; `stale-<host>.jpg` shows its outdated notice; `tool-<niche>.jpg` is a working tool of that trade |

- `GET /api/market` (every firm as a short row under `cols`, and `refused`: the firms that said no to calls), `/api/market/firm?id=`,
  `/api/market/base`, `/api/market/places` (the same for every city), `/api/market/shot?id=` (`&view=desk`, `phone`, `stale`, or `tool` with a niche as the id): his login or the token. Each takes `&city=<file name>`; an unknown city is a 404. A missing or broken file is an empty page and a line in the log.
- `POST /api/market/letter {"id", "note", "city"}`: only he. Files the approach letter as a `claude` task through Outreach's own
  next-move door (`Outreach.hand`), refused while one is open on the firm. The agent writes a draft and sends nothing.
- May he call them: a firm has `call` (the state, why, what was said) and `phones` (`[{text, url}]`) instead of its raw number,
  from Outreach's own rules and answers (`hub/callrules.py`). `url` is empty, so there is nothing to dial, once the number said
  no on any lead, and for a number that can't be looked up; without the store of answers no number is a link. A firm that is
  also a lead takes over what the lead knows (a client, where the number came from). Optional per firm: `phone_from` (where the number was
  found); without it the firm says Check first. The answer itself is written down on the firm's lead card.
- Places (`hub/places.py`, `web/market-places.js`): countries and cities, best first. Each says in words whether to go, why and
  what is against it; a tap opens whether a firm that never asked may be written to or called, do they answer, do they
  speak English, prices, firms, rivals, paying on time, each against the other places and with its source and year. An
  uncertain answer says so (a fact's `note`), one not found is never filled in; only the three doubts in `warn` stand under them all. The file's `score` only sorts and never reaches the page.
- Tools (`hub/sitetools.py`, `web/market-tools.js`): a firm gets a tool to offer when its trade wants one, its own pages say it does that job (`needs` in the trade), it can pay, its site
  works and was read, and it neither shows a tool of the kind (or second kind) the trade wants nor links to one. A good website is no obstacle, so the "Sell them a tool" filter looks through
  every kind of firm. "N of M sites have one" counts only that kind, on the firm's own domain. "None seen" is never said as "has none",
  and the letter's task is told to look again and never to promise more enquiries.
- "Set up for ads" (an ad tag on the site; it does not prove a running campaign) is a firm's `ads` field when the engine gives one, else a "can pay" reason that names ads.
- Optional per firm: `sells` (does the site sell: a score and what is missing), `wants` ("no" goes grey to the end of the
  list and gets no letter), `stale` (hours or a notice from another time: the "Outdated hours" filter). Without them the
  page is the same.
- Optional per niche: `rank` (1 = the best to sell to, the maker's judgment; the first nine get a card, in a city where one of their sites has a picture), `with_ads` (per cent of its
  read sites with an ad tag, only from ten sites up), `why_now` and `why_now_url` (a dated reason to buy now).
- `state` `lost` with `lost.kind` (`betting`, `parked`, `other`): the firm's old address belongs to somebody else now. `hacked`:
  somebody broke into the site, `hacked.says` in one sentence what was seen. The page says so and never links to either, and a letter's task is told not to open it.
- Optional `demand` (`busy`, `share` of places taken, `says`, `seen`, `from`, `dead_link`): how full the firm is, counted in its
  public booking calendar. `room` (per cent free) is set only from a count at 60 % taken or less, never from the firm's own
  words; it and a dead booking link are the "Room for clients" filter. "Hacked site" is a filter too; both look through every kind of firm.
- Also optional, each empty when it was not measured, never guessed: `looks` (0-100, an AI's eye on two screenshots, scored
  twice blind; no score when the two disagree), `speed` (seconds until something shows on a slow phone connection, middle of
  three), `builder` (WordPress, Wix, Lovable …), and `age`: years since the footer's year, shown from two years up, because
  a fresh year proves nothing (most footers renew themselves).
- The page: the firms on the left all the time with their filters (first those to write to; "All" is a tap), and on the
  right one tab at a time: the open firm, full size (the first of the list by itself; on a phone a sheet over the page), the
  niches, the tools to sell them, the map, the places to sell in next, and the data behind it (funnel, what the sites are built with, sources). Nothing drops open, and a score
  is said in words, never as a bare number. The arrow keys go through the list.
- The page asks no firm's server for anything: no logo is fetched, a card without a picture shows its niche's icon.
- Labs source `market`. Try it on made-up data: `python3 -m tests.market_fixture <brain folder> [base.json]`.

## Feedback from any page (task 1913)

Every page's header has a pen (`web/feedback.js`, loaded by `hub.js`). A tap takes a screenshot of what is on screen
(vendored `modern-screenshot`), he draws on it, says what to change (the keyboard's dictation works) and sends.
`POST /api/feedback` (`hub/feedback.py`) saves the marked-up picture and files a task tagged `feedback` in the page's
project (`/budget` and `/lighthouse` go to their own repos) with the page, screen, theme, the elements under his marks,
his last taps and the page's recent errors. It also files a `feedback` card born answered with his words, so the
answer dispatcher starts a run on it like any answer: no phone ping, never an approval, never a card rule. No
screenshot (a browser that can't draw the page): he attaches one with the clip.
The picture is a redrawn copy of the page, moved up by the scroll, so the pen puts sticky and fixed parts back where
the window shows them.

## Usage map: how he uses Beacon itself (http://beacon/usage-map, task 2496)

Design: [docs/design/2026-12-usage-sensing.md](design/2026-12-usage-sensing.md). Three layers; the first two are built.

- **Map.** `web/ux-map.json` names every meaningful part of every page once (`id` `<page>.<part>`, a plain label, a
  kind and a CSS selector; `when` for a part that only shows in some state). `tests/test_ux_map.py` checks the entries
  and that every class and id in a selector is one the page's own code still gives out (the parts with a `when` too);
  `scripts/layout_check.mjs` fails when a selector no longer finds its part on the drawn page.
- **Sense.** `web/ux.js` (loaded by `web/hub.js` after first paint, never changes the page) records page views and the
  time each was in front of him, scroll depth, how long each part was at least half on screen and how much of the
  screen it took, taps (the innermost named part, else the element in words), desktop pointer rests over 600 ms,
  angry taps (3 within a second), taps on something tappable that changed nothing within a second, and ⌘K searches
  that opened nothing (`web/cmdk.js`). Batches go to `POST /api/ux` (`hub/ux.py`) every 15 s and when the page hides;
  offline they wait in `localStorage`. The hub keeps a batch only from his own tailnet login, never from the agents'
  token, a tagged server or another site's page (204 either way), and a browser driven by a program sends nothing,
  so screenshots and checks never fill his numbers. On a
  computer, time counts only while the window has focus and he moved, typed or scrolled in the last minute (a tab
  left on a second screen once counted 27 minutes). Raw events stay in `ux_events` forever; `GET /api/ux?days=&device=`
  counts them on read. Not covered yet: Money and Lighthouse (no `hub.js` there).
- **Adapt** (not built): suggestions as decision cards, never applied by themselves, each change undone in one tap.

The page shows whether collecting works (events in the last 24 h, from which devices), pages by visits and time, and
every mapped part by how often it was on screen and tapped, phone and desktop apart. Labs source `beacon_use`.

## Next moves on every page (task 1960)

Tasks, Decisions, Machines, AI jobs, Knowledge and Labs each show one slim "Next" row under the header with at most
two moves the page's own data implies (`hub/moves.py`, drawn by `web/moves.js`); no move, no row. Outreach has its
own per-lead moves (`POST /api/outreach/move`).

| Page | When | Move |
|---|---|---|
| Tasks | high-priority to-dos without the `claude` tag | Hand them to the agent (it tags what it can do, asks on the rest) |
| Decisions | cards open 3+ days | Re-check them (facts only, never answers or withdraws a card) |
| Machines | a problem past its grace (`Machines.problems`) | Fix it (top two, longest broken first) |
| AI jobs | jobs that ran but cost $0; one job ≥ 25 % of the week's spend | Price them; cut its cost |
| Knowledge | a source quiet for longer than its own `knowledge.quiet_days` (retired ones never) | Find why it stopped |
| Labs | a saved answer asked 3+ times | Make it a lasting data source |

A tap asks once for an optional note, then `POST /api/moves` (`page`, `move`, `note`; his login only) files a task
tagged `claude` from the brief the hub builds now, never from the page; a move with an open task is refused. The task
ends with `Beacon move: <page>/<id>`, which ties it back: the row shows the agent instead of the button (queued,
working with its session, done) and, when it sticks, "Needs you" with its `⏳` note, which is also a card on
Decisions. `GET /api/moves?page=` (his login or `TASKS_TOKEN`) is what the row draws.

## Approval gate (task 1764)

An agent never sends, pays, publishes, deletes, goes live or reaches other people on its own
default. One deterministic check (the "approval gate" section of [client/tasks](../client/tasks);
the hub loads the same file through [hub/gate.py](../hub/gate.py)) judges both:

- **Questions (Layer 1, the hub).** Every question waits for him unless its kind is `naming`,
  `wording`, `docs`, `tech-choice` or `internal-design` *and* its text names no risk word
  (money, sending, publishing, deleting, live/production, other people, accounts; Czech and
  English, accents ignored). The agent's `--blocking` can raise that, never lower it. Each
  question stores `gate_blocking` and `blocking_reason`.
- **Actions (Layer 2, `tasks hook-gate`).** A global PreToolUse hook (shared Claude settings,
  matcher `Bash|mcp__.*`; add `Write|Edit` for the gate's own files, below) looks only at what a
  command runs: not text for `echo`, `tasks`, `grep`, commit messages or file heredocs, but text
  that is run after all (piped into a shell, inside backticks or `"$(…)"`), `ssh`/`bash -c`
  payloads, inline code and what it hands to a shell (`os.system`, `execSync`), and a script file
  the command runs, with or without an extension. Command words are read as the shell reads them
  (`'npm' publish`, `\rm`), paths as it resolves them (`/tmp/../root`, `.`, `..`).
  A risky call passes only with his yes: a question about it he answered on the page or a task in
  the last day (`GET /api/gate/approval`), or his own words in that chat. It never prints `allow`.
- **His yes in the chat** is his latest turn only (typed or dictated, never a brief another agent
  wrote), not older than a day and not overtaken by a prompt somebody else wrote after it. It
  orders the action ("pošli to", "deploy it": the verb opens the sentence, or closes a short Czech
  one), or is a bare "ok" and little else to the agent's last question when that question named it.
  A no, a wait, a condition ("after the tests", "if", "later", "but") or "show me first" wins; a
  sentence that asks ("did you send it?") or reports ("the deploy failed", "pošlu to sám") approves
  nothing; "can you deploy it?" is an order. A delete needs more than the verb ("remove the typo"
  is an edit): the agent asked about it, or his words name what goes right next to the verb. The
  gate's own switch needs a switch verb and the gate named. Strict on purpose: a yes it does not
  recognise costs one question, a yes it invents costs the thing.
- **Mode**: `~/.claude/gate-mode` (`shadow`, the default, or `enforce`; on the hub's server it also
  decides Layer 1). Shadow only logs: `~/.claude/state/gate.jsonl` and `GET /api/gate/log`.
  Enforce denies with a Czech message saying how to ask. Hub down: irreversible waits, a
  production deploy goes on (logged). `GATE_MODE=enforce` raises it for one run, never lowers it.
  Words after `enforce` narrow where Layer 2 denies, the rest is still logged: categories
  (`enforce delete send`) and `alone`, only runs he typed nothing in (task agents, answer runs,
  timers: `enforce alone`, or both, `enforce alone delete`). A narrowed enforce leaves Layer 1 as in
  shadow; a word the gate does not know leaves enforce whole, so a typo never opens it.
- **What passes as own work**: scratch and build output by name (`/tmp`, `node_modules`, `dist` …), a relative
  path inside a scratch folder, and a force push or delete of a branch that is not shared. A path is judged by
  where it lands. `$TMPDIR` is scratch; `$workdir`, `$out_dir` and the like only when the same command fills them
  from `mktemp` or with a scratch path. A `cd` into a folder that is not there, joined by `;` or a new line, leaves the
  rest judged in the old folder too. Each command on a line is judged by itself, so one that is housekeeping never covers
  for one that is not. Everything else waits, also an agent's own worktree, its own clone and a local test database:
  letting those through (branch `task-2080-gate-bypasses` has the rules) loosens the gate, so it is the owner's call.
- **Read as the shell runs it**: quotes, backslashes, `$(echo …)` and `${IFS}` around a command's
  words, `$'-rf'`, text piped or fed into a shell (also through `tee` or a `{ group; }`, `sh < x`, `cat x | sh`), a
  script the same command writes (`>`, `tee`) and then runs, a script file without an extension, inline code that
  shells out or removes a tree (also with the command held in a variable), `find … -delete`/`-exec rm`, `trash`, `/bin/rm`.
- **The gate guards itself**: writing `gate-mode` (a redirect, `tee`, `sed -i`,
  `rm`, `cp`, inline code, the Write and Edit tools once the hook's matcher names them; by any
  spelling: `gate-*`, `gate-"mode"`, `gat[e]-mode`, a Windows path) is a gated action of its own in every enforce,
  scoped or not, and waits even when the hub is down. If the hook cannot load its settings (a lone
  copy of the file, a config that does not parse) it judges on without them, stricter: nobody's repo
  is his own and no tool is internal. If it dies while loading for any other reason and the mode is
  enforce, a call that reads as risky is denied instead of let through; so is one on which the rules themselves fall over.
- **Not covered**: Claude in Chrome clicks (no meaning in the input), Codex/OpenCode/cloud
  sessions, the task-agent jail (`--setting-sources project`; the jail has no keys and its own
  guard), an agent forging its own transcript, a script fetched and run in one go
  (`curl … | bash`), encoded text (`base64 -d | sh`), an agent editing the hook's settings or the
  `tasks` file itself, a hook command that swallows the hook's failure (`|| true`, a missing
  `tasks` on the PATH, the hook's timeout), the Write and Edit tools while the matcher is
  `Bash|mcp__.*` only (PowerShell too), an answered question that OKs its whole category for a day.
- **Replay eval**: the gate is tuned on labelled real calls with replay scripts kept outside this repo
  (the calls are private).

**Rules learned from his answers** ([hub/rules.py](../hub/rules.py)): no checkbox. When he
answers the same kind of question (same project and kind, similar words or both "took the
suggestion") the same way twice, the hub asks him whether it should become a rule, with the
evidence. Only his yes turns it on; dismissing the card is a no, a card that expired unanswered may be asked again. An active rule answers a matching question itself
(Sonnet 5.5, medium, says which rule and why; unsure = he is asked), logged on the Rules view
of http://beacon/decisions with one-click off, edit and "take back". A question with a risk word is
never answered by a learned rule, and a rule's answer never approves a gated action.
`tasks answer --always` saves a rule he said in his own words. API: `GET /api/rules`,
`POST /api/rules/<id>` (`status` on/off, `summary`, `answer`), `POST /api/rules/uses/<id>/undo`
(his login only).

## Knowledge: http://beacon/knowledge

Everything the agents know, for him to read (task 1825, 2026-11-22). Under Business. Code: `hub/knowledge.py`
(its docstring has the sources and env), `web/knowledge.*`.

- **Home** (the landing view): the ask box, his last 8 questions on this device (tap to ask again; Clear), the notes changed
  last, a tile per source (count, the last 14 days, how fresh; one gone quiet turns amber), and "How search works", folded:
  collect, index, meaning, MCP, answer, each with its live state from the jobs Machines shows; a failed one says so on the
  fold. The questions live in localStorage (`hub.snap.kn.asked`), never on the hub. Settings `knowledge`:
  `quiet_days` per source, `retired` sources (never an alarm),
  `steps` (step -> job names). A step no machine reports says so, never "fine".
- **Graph** (task 1844): ai-brain as Obsidian draws it. Nodes = notes (index.md left out: it drew one star), edges = `[[wikilinks]]`
  and relative .md links, resolved by `resolve_note` exactly like the page's `noteHref` (change both together, a test pins it);
  a link to no note = faint "not written yet" dot; calls link to speakers via `speaker_name` (hard links only, nothing guessed
  from text); Claude chats (6+ messages, newest 1,800, 250 per project) cluster round their project and link to every note
  they name by path. Drawn by force-graph 1.52.0 + d3-force 3 (MIT, `web/vendor/`) with Quartz's Obsidian-clone recipe:
  dot 2+sqrt(links), repel -50, link 30, collide, names fade in past zoom 1.
- **Search** takes a question in plain words. The page asks three lanes apart and draws each as it answers; one that is
  missing or slow says so in plain words with a "Try again". No model calls, so it is free.
  - Notes: `hub/notesearch.py` over the ai-brain checkout (BM25 by passage). Question words are dropped, no word is
    required, a rare word and one in the title count more, English and Czech endings and accents come off, a Czech word also
    looks for its English one, and a written note ranks above raw material (`standing`).
  - Mail, messages, chats, calls, Hermes: ai-corpus's own `lib/corpus.py`, each source on its own so chats don't push the
    rest off: all the words, else their stems, else some of them. `OR`, `"quotes"` and `*` go through as typed.
  - Whole pages: the gbrain CLI by words only (its search by meaning is a paid call, so only agents use it, over MCP); notes
    are left out of this lane, they have their own.
  - Score it with `scripts/brain_eval.py` (hit@1 and hit@5 over a fixed set of questions kept outside the repo, default
    `~/.config/beacon/brain-questions.tsv`; `--gbrain CMD` scores gbrain on the same ones).
- **Notes**: the ai-brain notes as cards, newest commit first (git dates, not file mtimes); `knowledge/archive` is left out.
- **Calls**: every call in the corpus's `transcripts` source (fed from the transcribe repo), digest and turns by speaker.
- `/api/knowledge/{overview,search,graph,thread,calls,call,notes,note,gbrain}` answer **only his tailnet login
  or the tasks token**, unlike every other hub read: they carry his mail and messages. A widget or another box
  that needs them sends the token; never drop the gate.

### Share view: http://beacon/notes-only

The brain for when someone else can see the screen: search and browsing over notes he picked, nothing else (`hub/shownotes.py`,
`web/notes-only.*`, `/api/shown/{overview,search,note}`, same login as Knowledge). An allowlist, outside the repo (settings
`knowledge.show_list`, default `~/.config/beacon/show-notes.txt`; format in the module's docstring): the notes by path, the
sections and words to leave out, and the commit they were read at, so a later edit never shows unread. Only
`knowledge/reference/` can be listed. The module is never given the corpus or the full search; a list line it can't read or a
heading that was renamed shows less, never more. The page has no menu, no ⌘K, no `/config.js`, saves nothing and never shows
the questions asked on Knowledge. To add
a note: read it whole at the commit, add its path, open the page and read it there.

### Meetings: http://beacon/meetings (task 2475)

Knowledge's second tab: every recorded meeting and dictated note (Wispr Flow first, older Voice Memo calls folded),
who it was with, a one-line topic, and whether it was dealt with (the bar on top and each card say so in words): 💬 talked through with
Claude (a session he drove names it in ai-corpus), 🗂️ tasks made (a task body names its transcript), or his own
✅ Done / Skip. Each card lists the digest's suggested tasks; **+ Make task** files one, linked back by the transcript
path. One search finds a name or a topic in every recording, whatever the filter. Reads the transcribe repo's `output-scribe/` (settings `paths.calls_repo`, else the corpus mirror, or
`MEETINGS_DIR`); kept fresh by the Wispr sync job. Code and API: `hub/meetings.py` (its docstring), `web/meetings.*`;
his marks live in `meeting_marks` (Postgres mirror too). Reads need his login or the token; marks and tasks only his
login.

### Events: http://beacon/events

Where to go in the next weeks: the best three, a six-week calendar, the list with city, Going and Hidden filters, and
folded at the foot "How this list was made" (one weekly run). The scout is a job outside this repo: two model runs look for in-person
events apart from each other, a third merges and scores them, plain code checks links, remembers and picks. When it is
done it posts the run to `POST /api/eventscout` (the tasks token only); a failed run is posted too, with its reason.
Each model try comes with it: how long, its cost at list price, how it ended.
Since 2026-12-23 plain code reads the known event sites first, the scouts look beyond them, and every collected event is
either on the list or left out with a reason; the page names each site, what it gave and the ones that would not open.
The folded part shows the replay (each mark is one action from the scouts' own transcripts), how many events each step
kept, which scout found what, and past runs. An event that may not admit him keeps its place with a warning, never a
block. What is over is left out.

What the page is for, top down: **Your plan** (what he marked Going, soonest first, with the one step left: Sign up,
then "I signed up"), **Worth going** (the best three he has not decided on), six weeks at a glance, and the whole
list as one-line rows that unfold. Clients / Job / Both orders the whole page by that score; it, the order and the town filter
are kept on the device. `trip` is the hours one way (settings `events.trips`): shown on each event, breaks ties, and
feeds the Near filter (1.5 h or less). After work (16:00 or later, or a weekend) and Free narrow any other choice and stay
on the device too. An event in a far town names what else is on there the same day. `new` is a club no list at least three days older had. A form that takes
no one any more counts as a closed door; lifting Going also lifts Signed up. `signup` (needed, form
link, last day, limited places) is the scout's `registration`; a run from before it was sent says "not known".

**Trips** (`hub/trips.py`, `web/events-map.js`): a map of the towns with events and, for one trip, the ride there and
back and a bed. Good events (5 or more) two days in a row in a town over 1.5 h away make one trip with a night there;
the days he goes to come first. `GET /api/eventscout/way?town=&in=&out=` asks RegioJet and FlixBus (the open services
their own sites use) for that day and picks three rides each way: the best (price plus `hour_worth` per hour away, and
400 on top for coming home between two and six), the cheapest and the fastest. A ride arrives 40 minutes before the
start and leaves 40 minutes after the end (two hours after the start, which the page says; an unknown hour counts as
nine to five); one that has left is no offer. All events he goes to on one day are one trip. When the last ride home
is past midnight or missing, the morning's ride after a night there is offered; between two days it says what going
home would cost instead. Carriers without open prices (České dráhy, Leo Express) are links to the timetable. It asks
only while the page is open (for the trip shown), keeps an answer an hour, says when the prices were read, and stops
at 300 questions a day. Beds: a friend's name he saved for the town (`POST /api/eventscout/friend`, his login only,
kept in `eventscout/friends.json`, never in the repo), the places in settings with the price they had on `stays_seen`,
and Booking and Airbnb searches with his dates. Nothing is booked here. Towns, places and the map's outline are
settings (`events` in `config.example.json`).

His marks: `POST /api/eventscout/mark` (his login only, not the token) saves Going (one date), Signed up (only on a date
he goes to) or Not for me (the event and every date of its club) to `eventscout/marks.json`, keyed by url|start with the event as it was. A later list is
matched by that key, else by the same page and title, or the same day, city and title, so a hidden event stays hidden
when its link, hour or dates change. Hiding keeps every date of the club, and a new date under its own link is known by
the same site, city and title. A date he goes to that the newest list lost still shows, with a warning. A broken
marks file is set aside (`marks.json.broken-<time>`), and the page says so. Calendar is a file
(`GET /api/eventscout/event.ics?url=&start=`) his own calendar app opens, with alerts a day before and when it is time to
leave; the page signs him up nowhere. Once an event he went to is over, **How was it?** asks for 14 days: Good room, Not
worth it or Didn't go (marks `good`, `poor`, `missed`); the club's next dates carry the answer, and one not worth it leaves
the best three. The scout itself files the decision card for a strong event that needs a
registration, so the page does not repeat it.

What the scout does when something fails (its own code, outside this repo): a scout that hangs is stopped after 35
minutes and gets one more try, and the other scout's list goes out either way. A broken list gets one more try, then
nothing is sent. A dead link is never sent; a busy site is asked once more, a refusal is respected. Events both scouts
miss stay from the last run until their day is over. Each model run has a time and a cost limit: two tries at most, three
full runs a day. A failed phone message leaves its events new for the next run. When Beacon is down the run is posted
three times with longer waits, then again next week. A missed Monday runs when the machine is back, else a daily check
turns red.

Runs are JSON files in `eventscout/` next to the hub's database, no table; the
same `at` again replaces its run. `GET /api/eventscout[?run=<id>]` needs his login or the token: it says where he plans
to be. A newest run older than 8 days shows as a missed week. Labs reads the same list (`networking_events`).
Code: `hub/eventscout.py`, `hub/trips.py`, `web/events.*`, `web/events-map.js`, `web/events-one.js`, `web/events-how.js`.

## Clients: http://beacon/clients (task 2713)

Every app a client pays for, under Business: is it up, a live diagram of how the data flows with each part's own state,
the past runs (tap one and the diagram replays it), upkeep (certificate, backup, disk) and outages. Code and JSON shapes:
`hub/clients.py` (its docstring), `web/clients.*`; one block per app in settings `clients`. Beacon measures nothing and
never opens a client's database; it joins three things owned elsewhere:

- **the diagram**: the `[[pipeline]]` of that name in the workflow registry, so the same one also shows on Workflows and
  the machines page. A step's `part` names the check of the app's watch it stands for.
- **the watch**: a job beside the app (on the Machines page like any other) that checks each part, keeps the outages and
  sends the phone alarm itself; `status` prints what it last saw. Silent for 20 minutes = "not checked", never green.
- **the runs**: the app's own read-only command (`runs`) that prints its run log.

Reads need the owner's login or the tasks token, since file names say what a client works on. The Labs source
`client_apps` carries counts only. A new client app = a watch that prints that JSON, a pipeline, a settings block.

## Demos: http://beacon/demos

Every website demo in one place, to pull up on a phone when the owner walks into a firm: a phone screenshot (tap = the
site), the firm or trade, whether the firm's owner has seen it, and the offer page. `hub/demos.py`, `web/demos.*`.

**Each demo's repo is the one source.** The site stays there, and a `demos.json` at its root, on the default branch, says
what the repo holds (the fields are in `hub/demos.py`'s docstring). The hub asks GitHub for that file in every unarchived
repo of `owner.github` in one query, so there is no list to keep here and no checkout to sync.

Add a demo: put it in its repo's `demos.json` with a 390 x 700 screenshot next to it, merge. It shows within a few minutes.
After a visit, write the day into its `shown`. Without one, the firm's status on Outreach decides (replied,
meeting, client or rejected = seen; a message only sent is not); a firm listed there under another name needs `lead`.

A demo without a `url` says it has no public link, and one whose link stopped answering says so too. A `demos.json` that
can't be read is named on the page. When GitHub does not answer, the last list stays with its age. Reads need the owner's login or the tasks
token. Labs source `website_demos` carries counts only.

## Repo workflow standard: `scripts/repo-standard` (task 2618)

The engineering-standards skill's "Repo workflow standard" as one command, so a new repo never needs the discussion again.
- `scripts/repo-standard apply OWNER/REPO --type web|ios|tool|roblox [--check-cmd CMD] [--deny REGEX] [--require CHECK]
  [--dry-run]`: reads and plans first (no check, a leftover `repo-standard` branch or no code check to require refuses
  before anything changes), then squash only (PR title and body), branch deleted after merge; on a public repo also secret push protection, approval for every outside contributor's
  workflow run, CodeQL default setup and the ruleset `main: standard` on the default branch (no bypass, PR, required checks
  up to date with main, no deletion or force push). Then one PR adding what main lacks, from `templates/repo-standard/`:
  `check.yml` (the repo's one check on PRs, pushes to main and nightly; a Swift app runs on macOS, and only on `release`-labelled PRs while the repo is private: macOS minutes count 10x there; an Expo app runs on Linux), `pr-rules.yml` (PR title, a `feat` PR links what already exists and says why it is not used, PR size 400 without
  lockfiles), `gitleaks.yml`, a Dependabot config (weekly, patch and minor groups, 7-day cooldown), `.agent/automerge.json`
  (the default deny list plus `--deny` extras, `kind`, Dependabot patches on) and a README "How we ship" with the rollback.
  The ruleset requires only checks GitHub Actions reported on each of the last 3 PRs (a required check that never reports
  holds every PR forever; read from GitHub, not the workflow files): run `apply` again once a PR after the standard's has run
  them. An existing ruleset keeps its name, other rules, other apps' checks and CodeQL rule; the CodeQL rule is added only
  once default setup reads configured.
- `scripts/repo-standard check OWNER/REPO | --all [--json]`: one line per difference, exit 1 when any. A private repo is
  "unprotected" (rulesets need GitHub Pro). `--all` = the owner's own repos pushed in the last 14 days, minus
  `repo_standard.exempt` in the settings (`repo_standard.owner`, `repo_standard.agent_login` default to the gh login).
- `scripts/repo-standard lock OWNER/REPO`: **main takes only what the merge gate opened** (2027-01-02, after cloud
  sessions merged three PRs around the gate with `gh api`). The gate and every agent act on GitHub as the same account,
  so an account rule can't tell them apart. The gate therefore has a GitHub App of its own (`agent.gate_app`:
  its number and key file, `client/gatekey.py`) that may only write checks, and the ruleset requires its check, "merge
  gate", from that app alone. Without the key nothing can report it: a PR shows it as expected and GitHub refuses the merge
  by button, `gh` or API. The gate opens one commit after its checks and review, merges it, and shuts it again when the
  merge did not land; a push makes a new commit, which is locked. Setting it up: on the gate's machine `client/gatekey_setup.py` serves a page where
  the owner makes and installs the app in two taps, and the key lands on that machine only (never the shared vault), then `client/gatekey.py test OWNER/REPO`, then `lock`, which refuses before that test.
  What it does not stop: a login with admin rights on the repo can take the rule off, and root on the gate's machine can read
  the key. Both are deliberate acts, not a slip; the gate alarms when a lock it saw is gone. **If the gate breaks**, the owner opens
  the repo's Settings > Rules in the browser, sets the ruleset to Disabled, merges, and sets it back to Active. PRs the gate
  leaves to the owner are merged by answering "merge" on their card, since GitHub's button is locked for everyone.
  Private repos need GitHub Pro for any ruleset.
- Nightly on atlas (`repo-standard-drift` timer, linux-setup): `check --all --report TASK` notes on that Beacon task one
  line per repo with new or fixed differences since the last run (state `~/.local/state/repo-standard/drift.json`).

## Run

```sh
# hub (on a server: a systemd unit)
USAGE_TOKEN=... python3 hub/server.py

# collector (any machine; config in ~/.config/agent-usage/config.json)
python3 collector/collect.py --hub http://cloud:4829 --token ... --machine laptop
python3 collector/collect.py --dry-run     # show what would be sent

python3 -m unittest discover -s tests
```

Standard library only (Python 3.9+), no build step. Machine setup (units, LaunchAgent,
scheduled task) lives with each deployment. On the server, `agent-usage-backup.timer`
snapshots the database daily into `~/backups/agent-usage/` (30 days kept): agent logs
can be cleaned up on the machines, so the hub may hold the only copy of old history.

## When the jobs may act: http://beacon/machines#/jobs (2026-12-13)

His rule: "nothing should be hidden in background … this applies to anything, any script job like this". A job that
acts only in some hours or stops after a daily cap says so on the Jobs tab, in the card at its end ("When the jobs may
act"), with its state right now ("Not merging now · again at 9:00"), so a quiet night or a held merge reads as the rule
working. `hub/limits.py` reads every number live from the file the job itself reads, never a copy: the merge gate's
hours and `per_day` from the repo's `.agent/automerge.json` (and the gate's own fallbacks in `client/task-agent` when
the file leaves one out), the built-in rule of his projects with no file from `docs/automerge.starter.json` and the
settings' `agent.merge_default` (its own line), the task agent's quiet hours and run caps from its constants, the phone digests' hours and
cap from `hub/notify.py`, the daily caps of Labs and the hub's model helpers (narration, team view, session names,
decision rewording, 👎 lessons) from their modules and the hub's env. The nightly brain index's token cap comes from its
installed script (settings `paths.brain_embed`), the hours and caps of the Mac job that tests his plugged-in iPhone from
its script in the setup repo (the one with the workflow registry, or settings `paths.iphone_watch`). `/api/machines`
carries them as `limits`. The task agent's caps are the ones its units set (`apps/task-agent/*.service` in the setup repo,
`TASK_AGENT_MAX_RUNS`, `TASK_AGENT_DAILY_USD`, `TASK_AGENT_WEEK_PCT`), else the code's, beside how many runs fit in memory at once; a cap lifted there reads "No daily
limit on runs or work", and with no units to read the card says the machine's own caps are not known. The tapped-moves instance has its
own line (its unit's runs, and 25 USD of work a day in code). `tests/test_limits.py` scans the hub and the task agent for
an hour comparison, a weekday check, a `QUIET`/`WAKE` hours constant, a `*_A_DAY`/`DAY_CAP` constant or a rules file's
`per_day`; one whose function or constant is not in `limits.COVERS` fails it. It can't see a new window inside a
function already listed, nor jobs outside this repo (linux-setup timers): those are for the review. The gate's
switches live in its state on its own box (`TASK_AGENT_STATE`/`CONTROL`: `automerged.json`, `stopped`): that box's
collector reads them (same user and defaults as the gate; a test fails if the defaults drift) and sends them as
`gate` with every push. With a report under 15 minutes old the card says "Merging · 2 of 5 in 24 h", "Switched off",
"Stopped for good: one of its merges was reverted" or "Done for now"; without one it says only "inside merge hours"
and that the switches are not reported. It shows this checkout's rules file only (main, as
deployed); a repo of another checkout with its own `automerge.json` is not drawn yet.

## Workflows: http://beacon/map

The one clear place for everything that runs by itself: one star per workflow of the owner's registry, one
constellation per registry area, a line per real hand-off. `GET /api/automations` (hub/featuremap.py `automations`,
words by hub/plainwords.py) joins the registry with what the machines report; Beacon map and AI jobs link here.

- **Pointing**: zoomed out, a star or a label lights and names its whole constellation and a click opens it; one star at
  a time only once zoomed in. A star keeps its constellation's colour, a failing one adds a red mark.
- **One workflow** (`#area/name`): its line start → steps → result. Every step opens: what it does (`says`), whether AI or
  plain code does it (`by`), what comes in and goes out, its last result and where its code is. `web/job-steps.js` holds
  the rules, `tests/test_job_steps.py` fails when a step has nothing to say.
- **A failure** marks one step only when the error names its tool or only one step works; else the job is marked and the
  page says the error does not tell where. It reads as a sentence, the raw error stays folded.
- **Last runs** come from `/api/job-runs` and `/api/job-runs/log`, the repair agent's state from `/api/repairs`
  (`web/map-job.js`). A hub without them, or a reader without the login, sees the page with those parts left out.
- **Safety**, under the last runs: up to five rows, Queue (what waits now), No doubles, Retries, Hard limits, Logged.
  `hub/safety.py` RULES says which of them a job has; each entry reads the job's own file when the page asks and first
  finds the line that does it. A line or number that is gone shows "Not read", a rule the job lacks "Not there yet", one it
  does not need is left out. Jobs not in RULES show only Logged (the run history). A box's own values in its unit
  (the owner's setup repo) win over the code's defaults. `tests/test_safety.py` fails when a job here loses a rule.

## AI jobs: http://beacon/ai

Every job that runs a model by itself (timers, daemons, launchd agents, cron, transient `answer-run-*` units,
loops, agents started by agents), on which model and effort, and what it cost in the last 7 days at API
list prices. Under System. Built so he can see which jobs run on Opus vs Sonnet and whether that fits the job.

- **Which jobs call a model** (collector/llm.py `sniff`, run with each 2-minute job scan in host.py): the job's
  command and the scripts it names (one level down, comments and backticked prose ignored) are read for
  `claude -p`, `opencode run`, `codex exec`, `omp -p`, Hermes, or a provider's API host (OpenRouter, DeepSeek, Anthropic
  Messages, MiniMax, OpenAI, Gemini, Ollama...). Each job row gets `ai: {tools, providers, models, efforts, prompts}`
  (`prompts`: the first three words of each prompt a script sends). Never a hand-kept list.
- **Which job a run belongs to** (`llm.runs`, every collector run): each running claude/opencode/codex/omp process
  is put on its systemd unit (`/proc/<pid>/cgroup`) or launchd label (`XPC_SERVICE_NAME`), with its session id
  from `~/.claude/sessions/<pid>.json`. Sent as `host.llm_runs`; the hub keeps them in `job_runs`. Remote
  Control units are his own sessions, never a job. Windows: not linked (a scheduled task leaves no mark).
- **Model, effort, cost** come from the run's logged calls (events; `effort` is logged per call since collector
  version 5, which re-read the last 8 days once). A run with no log (`--no-session-persistence`) counts as a run
  with no cost. Direct API callers show provider and model and "not measured", never a guess.
- **Runs from before a link existed**, in order: same prompt start as a linked run of that job; the prompt's
  first three words match one job's script `prompts`; a timer's last start within 3 minutes before the session,
  on the model family the job asks for. Unattended sessions that match no job group by machine and prompt
  start ("no job linked yet"); prompts agents send each other get a plain name (hub/aijobs.py `KNOWN_PROMPTS`).
- `GET /api/ai`: totals (job spend, its share of all spend), and per job: name, machine, kind, schedule, runs,
  calls, cost, $ per run, models with cost share, efforts, 7 daily costs. Cached a minute.
- A job of the workflow registry shows the registry's name and words and links to it on Workflows; runs no job stands
  behind (a prompt tried once) sit folded under "One-time runs".
- The page flags "Opus on a frequent job" (Opus over 60% of its cost and 10+ runs a week).

## Workflows: every outcome end to end (`/api/machines` `flows`, task 2445)

A job row says one unit is fine; the owner judges outcomes (a meeting recorded → saved → digested → tasks →
searchable), which run over several jobs and machines plus pieces nothing reports (his own step, an outside
service). The owner's workflow registry describes each outcome once, as a TOML `[[pipeline]]` with
`[[pipeline.step]]` entries (`id`, `label`, `kind`, `machine`, `workflow` or `unit`, `next`, `breaks`); the
agents' own tool prints the same file, so the hub and the agents never describe a workflow twice.

`hub/flows.py` reads it (settings `"workflows": {"registry": "<path to the TOML>", "machines": {"<registry
name>": "<machine here>"}}`; no setting = an empty list) and joins each step with the job its machine reports:
`ok`, `running`, `bad` (failed, overdue, gone, or its always-on box went silent), `moved`, `asleep`, `missing`
(no such job or workflow: the registry is wrong) and `unwatched` (nothing reports it). Only `bad` and `missing`
colour a whole pipeline. A registry that does not parse keeps the last good copy and says why in `flows.error`.

## Setup: what each machine can have (http://beacon/machines#/setup, `/api/machines` `setup`, task 2851)

The owner's setup as parts, machine by machine: what is active, what can be added now with one command to copy, and what
can't be added alone yet. The parts are the `[[part]]` tables of the workflow registry (the same file and settings as
Workflows; the setup's own installer reads them too): `id`, `title`, `group`, `icon` (a name from `PICTURE` in
`web/setup-view.js`), `gives`, `workflows` (whose jobs prove it is on), `machines` (where it exists when no job can prove
it), `add` (machine: command), `after` (the owner's one step once it ran) and `undo`. `[prepare]` holds, per machine, what a
fresh one needs first; the page copies both as one command. Beacon only shows the command, it never runs it.

`hub/parts.py` reads each part's state from the jobs its machine reports: `on`, `failing`, `off` (the machine reports, the
job is not there) or `unknown` (no reports, or no job to look at). A silent machine's last job list is not used, since it may
have been reset: the page says nothing is known.

A part with no job on a machine with no collector can say so itself: `POST /api/setup/used` `{"machine": "<registry name>",
"part": "<id>"}` with the agents' token. The hub keeps machine, part and its own clock's time in `setup-used.json` beside its
database (no table) and refuses a part the registry does not have there. Used in the last 30 days counts as on ("Used 2 h
ago"); older shows "Last used <day>".

## Job runs: what each job did lately, and why it broke (`/api/job-runs`)

[collector/runs.py](../collector/runs.py) reads each job's last runs from what its machine already keeps and sends
them once with the normal push (`host.job_runs`); the hub ([hub/jobruns.py](../hub/jobruns.py)) keeps the newest 20
per job as files in its data folder (`job-runs/`), each with the last 12 KB of its log. No database, no model.

- **Linux**: systemd's journal, one run per invocation: start, length, result, output. A few jobs per scan, failed first.
- **macOS**: launchd keeps a counter and the last exit code only, so a run is written down when the counter moves, with
  what the job's log file gained; there is no length and nothing from before Beacon began to watch.
- **Windows**: the start and result of each run; what a task printed is not kept anywhere.
- `GET /api/job-runs?job=<registry name>`: `{"job", "runs": [{"id", "at", "seconds", "ok", "why", "machine", "unit",
  "log"}], "failing_since", "plain", "note"}`, newest first; `ok` is null while a run is still going, `plain` one
  sentence on what broke (null when the job is fine), `note` what this machine can't tell.
  `GET /api/job-runs/log?job=…&id=…`: `{"lines", "cut", "at", "ok", "read"}` (`read`: when the
  lines came; an always-on service sends its log only when its state changes). Both: his login or the token only.
- Keys, tokens, passwords and mail addresses are hidden on the machine before anything is sent (`hide`), and again on
  the hub, also for the failure line on the open `/api/machines` and `/api/automations`.
  A log is still private text: never show one on an open route.
- `plain` comes from the table `CAUSES`; an unknown cause is quoted as the job said it. A new kind of failure that
  reads badly: add a line there and to `tests/test_jobruns.py`.
- In `/api/machines` a broken job is in `jobs` only; `problems` is what is wrong with the machine itself, `failing` the
  number of his broken jobs. The alarms and the Week page read `Machines.view()`, where `problems` has both.
- A machine silent for long (an always-on one: at once) has jobs `unknown`, never `ok`. A compose app whose container
  keeps restarting is `failed` though its unit is active. A timer systemd skipped by its own condition is `never`.

## Tailnet names (/machines → Names)

Every Tailscale Service name, what serves it, whether it opens, when it was last used. Collectors add a
`serve` block (`collector/host.py` serve(): `tailscale serve` config, backend probe every 2 min, visits
seen through tailscaled's sockets). `scripts/tailnet_check.py` runs on the home server (timer `tailnet-check`), merges the Tailscale API and live policy, POSTs the list to `/api/names` and files grouped
cleanup questions on /decisions (deduped by `source`). It never removes anything; each question carries the steps.


## Backups: is everything backed up (http://beacon/machines#/backups, `/api/backups`; Labs `backups`)

One row per kind of data (Mac folders, code, machine setup, keys, photos, Mac work not on GitHub, and each big thing
on the Mac no backup covers), each with where its copies live, size, the age of its last good copy and a green / amber
/ red state, under a one-line verdict (`backups_verdict`). `hub/backups.py` pipes a small reader over settings
`backups.remote` (an ssh hop to the box holding the jobs' stamps) and reads, in one round trip, the files and command
outputs settings `backups.files` / `commands` name: the jobs' own epoch stamps, the Mac copy's coverage report, `zfs list`
sizes, the photo library's count and newest item, the key check's journal. Nothing is copied into the hub (cached 5 min).
Green = a job proved a fresh copy within 36 h; amber = older, partial or unproven (a report not written yet, a key check
with missing keys, a photo copy behind iCloud); red = a job reported a failure, or something has no copy at all.
When `zfs list` answers without a dataset named in `backups.datasets`, its disk is not connected: the box stops counting as a place for that row, however fresh the stamps.

## Storage: where the data lives, disk by disk (http://beacon/machines#/storage, `/api/storage`; Labs `storage`)

A hand-measured map, not a live read: every disk as a bar filled by kind (photos, RAW, backups, games, free), the plan
for each kind with how many copies it gets, how much of a photo pile is already in the photo library, old backups, RAW
per year, every memory card and what fills the Mac, plus the next steps (a step tied to a decision card shows that
card's state live). `hub/storage.py` reads one JSON file, settings `storage.file` (relative to `paths.brain` unless
absolute), again only when it changes; the file is the one copy of the numbers, its shape is in the module's docstring.
A disk that names `live: {machine, mount}` gets its free space read now from that machine's collector (USB disks on
exFAT/NTFS are reported too, marked `external`, and never raise a full alarm) and a red line when the map is more than
20 GB off, so a map left behind by a big copy says so (2026-12-15). `web/storage-view.js` draws it. No setting or no
file = the tab says so. What is backed up right now is the Backups tab.

## Steam hits: new Steam games with no Roblox copy yet (Labs `steam_hits`, task 2071)

The studio's Roblox research found that the copies that won were simple Steam hits copied within 0-3 days, so
`scripts/steam_hits.py` runs on the home server (timer `steam-hits`, every 6 hours) and looks for them:
- Candidates: Steam's top 100 by players plus the store's popular new releases (players asked per app), out at
  most 60 days with 2,000+ playing. Store details and tags cached a week.
- Not new: an early-access game reaching 1.0 (its store page says "Early Access Release"). Not allowed:
  gambling, drug and sexual tags or sexual content descriptors (Roblox Rules of Conduct). Neither is ever open,
  and neither costs a Haiku call.
- Roblox: the title and four phrases a renamed copy would use (Haiku, once per game, at most 10 a run), each
  searched; a copy by name shares half the title's distinctive words (both of a two-word title), a similar game
  two words of a phrase. Any failed search leaves the game unknown: never open, never pinged.
  Visits count as well as players now, so a copy that faded still served the wave.
- Open: indie, new, allowed, searched, and nothing found with 1,000+ playing or 1M+ visits. It POSTs the list to
  `/api/steamhits` (`hub/steamhits.py`, TASKS_TOKEN) and pings once per newly open game (`notify`, at
  most 3 a run). Ask Labs "new Steam hits for Roblox?".
- `--backtest` scores the Roblox step on Steam hits with known Roblox copies (`scripts/steam_hits_cases.json`):
  2 of 12 served before the phrases and visits (2026-11-28), 10 of 12 after; the two left open (Probably Stolen,
  Megabonk) have only small copies. `--dry` prints without posting or pinging.

## X feed on the TV wall (`/api/xfeed`, Labs `x_feed`, task 2193)

The wall rotates on-niche X posts from the accounts the owner picked (settings `xfeed.handles`).
`scripts/x_feed.py` runs on the home server (timer `x-feed`, every 3 hours):
- Fetch: the accounts packed into three X searches (`(from:a OR from:b …) -filter:replies`, spread evenly: each
  search returns and costs at least 20 posts) through the Apify actor kaitoeasyapi tweet scraper, logged out, from
  Apify's servers. $0.14 per 1,000 posts on the free plan, no start fee: about 480 posts a day, ~$2 a month.
  Every run passes `maxTotalChargeUsd`; the month's spend is kept in the state and `xfeed.monthly_usd_cap` stops
  fetching for the rest of the month. Apify refusing for money (the free plan's $5 a month, shared with other
  Apify jobs) is a status ("waiting for Apify credit"), not a failure, so the unit's alarm stays for real faults.
  A failed scraper run keeps the wall's posts, puts what the run said into `status` and fails the unit.
- Judge: posts not seen before go to Haiku in one call (`claude -p`). Kept: AI and model releases (big labs and
  niche: voice, TTS, small local models), cool things built with LLMs, building in public, SaaS and app business,
  sales, client outreach. Dropped: sports, politics, news, memes, even from those accounts. A failed call keeps
  the posts for the next run.
- Keep the newest 40 kept posts of the last 48 hours and POST them to `/api/xfeed` (`hub/xfeed.py`, TASKS_TOKEN).
  GET `/api/xfeed`: `{at, status, posts: [{id, url, text, name, handle, avatar, photo, video, verified, at, replies, reposts, likes, views, topic}], error,
  spent_usd, cap_usd}`. `--dry` prints instead of posting.

## Outdated copies: every machine's checkouts, files and tools (task 1886)

A bug that traces back to one box running an old copy (a clone, a copied script, the agents' CLI, a tool) shows up
on `/machines` as a problem and one inbox line, instead of being found by luck. `hub/freshness.py`:

- The settings' `freshness` section lists the copies: `checkouts` (path, GitHub repo, branch, machines, `grace_h`,
  `strict` machines where it must stay on its branch) and `files` (path, the file it copies in the hub's checkout or
  in `repo`, machines, `grace_h`). `version_lag` caps how far a tool (claude, codex) may trail the newest machine.
- The collector reports local facts only (HEAD, commit time, branch, dirtiness; file sha256), every 10 minutes, from
  the list at `GET /api/freshness?machine=<name>`. It makes no network call for the facts themselves, so a box whose
  login broke still reports.
- The hub compares on its own GitHub login. A copy lacking a change older than its grace is a problem (a file of the
  hub's own checkout is dated from the first change it lacks, so a source that keeps changing can't hide it); a clean
  checkout is pulled by its collector first (`pull` in that answer), so an alarm means the self-fix failed.
- A copy that matches no version main ever had is said to be that (edited there, or installed from a branch), not "old".
- No list needed: a machine whose session cards all came from the nightly backstop (dead hooks; sessions a background
  job ran don't count, those run without hooks), a collector that
  stopped updating, and a source the hub itself can't read are problems too.
- The hub itself: it hashes the Python it loaded when it starts (`Running`). When the checkout holds newer code of
  those files for more than 10 minutes, the hub's machine says so and one inbox line goes out; a restart ends it.
  Changes in `web/`, or in code the hub does not load, need no restart and say nothing. `GET /api/meta` has it as
  `code`: `commit` it started from, `started_at`, `changed` files, `changed_since`.
- The agents' CLI and its settings are served at `/cli/tasks`, `/cli/settings.py`, `/cli/config.example.json` and
  `/cli/config.json` for boxes without a checkout.

## Inbox and phone pings: http://beacon/inbox (task 1967)

One way anything reaches the owner's phone. Senders post a notice; the hub decides what buzzes (`hub/notify.py`) and how
it reads (`hub/inbox.py`). The rules follow Google's SRE book ("every page should be actionable"; a page that needs only
a robotic response should not be a page), PagerDuty on alert fatigue (bundle related alerts, silence non-critical ones
off-hours) and Linear's and GitHub's inboxes (what needs you apart from the rest, Done, old items leave by themselves).

What may ping, and when:

- **urgent** (his hands needed now: a box offline, a login dead, keys to enter): pushed at once with sound, 8:00 to 22:00,
  with no daily limit (a limit of 4 held back an offline box and an awaited result, 2026-12-11): 15 min apart (a burst
  goes as one), and 20 a day is only a brake for a looping sender.
- **At night (22:00 to 8:00) Beacon rings for one thing only: an urgent notice whose key starts with `wake:`**, for a
  loss that cannot wait until morning. No sender uses it today. Every other urgent notice goes out at 8:00, unless its 🟢
  came first. (16 of 58 pushes in one week rang between 23:00 and 7:00, none his to act on in bed.) Outside Beacon's
  rules: while the hub itself is down, a box's `notify` command pushes urgent ones straight to the phone at any hour.
- A failure an agent fixes itself is never urgent, whatever its sender asked: keys `drift:` (an outdated copy, a
  stale collector), `job:` and `failed-` (a job that keeps failing), `disk-` (a disk filling up), `workflow-drift-`, red CI
  and a collection run with errors go as normal. A keyed 🔴 failure also waits 1 h before a digest may carry it, so its 🟢
  can withdraw it; numbered copies of agent work (`task-agent-5`, `task-agent-9`) count as one trouble;
  `drift:<hub>:sources` (the hub's GitHub login) stays urgent.
- **normal**: held, then one quiet digest at most every 3 h after a 10 min batch window, titled by what is inside ("1 needs you, 4 news").
- **inbox**: kept only. A 🟢 "fixed" notice is always this, and withdraws every held alarm of its trouble.
- At most 8 quiet pushes a day (urgent ones never count against it). **The same trouble pings once a day**. One that ended and is
  back rings at most every 4 h (`REPING`), if it is still there when that time is up; sooner only when it turns urgent. By day a `wake:` alarm does
  not wait: back after its 🟢, or naming at least twice the money, it rings at once (15 min apart). Whoever reports
  it: the box's `failed-<unit>`, the hub's `job:<box>:…:<unit>` and the job's own key are one trouble (`inbox.trouble`,
  `inbox.same_job`). The same key within its `every`, or the same first five words within 6 h, counts as a repeat.

What the page shows: one entry per trouble or piece of news from the last 14 days, in four tabs. Nothing is deleted or
rewritten for it: the entries are worked out from the stored notices at every read.

- **Needs you**: only his hands or his word end it. It stays until it ends or he taps Done (a new notice about it brings it
  back). All waiting merges are one entry, all open questions another. It counts as unread.
- **Broken**: agents' and machines' work, by machine, never counted as unread.
- **News**: counts as unread for 24 h; leaves for Earlier after 3 days, or after 1 when its sender has newer news.
- **Earlier**: fixed, done, closed, gone quiet, old news.

How an entry ends. The hub's live alarm list wins: what it still names stays open, whatever else was said. Else a 🟢 makes
it "Fixed", and so does what the hub reads itself (`cause_gone`): the box is signed in to Claude again (the login's end
date ends only the hub's own notice; a box that says its login is refused waits for a sign-in), no answer of his waits for
a run. "N green pull requests" shows how many still wait today and is "Closed" once all are merged or closed. A closed
task, an answered card, or a pull request gone from a GitHub read newer than the ask
makes it "Closed"; an alarm the list no longer names, or one nobody repeated for 3 days (a one-off ask: 7), reads "Not
reported again". A job self-repair gave up on (`repair:`) waits for its 🟢 or his Done, with no time limit. An open trouble
keeps its highest level and his step, however mildly it is repeated, and what breaks again after its 🟢 is a new alarm. "Copy the command" is offered only for a sign-in on one of his own machines, never from self-repair's words.

| API | |
|---|---|
| `POST /api/notify` | `{text}` or `{title, body}`, `level` (urgent/normal/inbox), `link`, `source`, `key`, `every`; task token |
| `GET /api/notify` | the inbox: `threads` (the page's entries), `unread` (what needs him and today's news), the newest raw notices, pushes, 7-day log, the rules, the channel |
| `POST /api/notify/read` | `{ids}` or `{all: true}`; `{ids, back: true}` takes a Done back |
| `GET /api/notify/vapid`, `POST /api/notify/subscribe`, `POST /api/notify/test` | Web Push: the key, a phone subscribing (owner only), a test push |

Senders: the `notify` command on every box posts here (`telegram-alarm`, its old name, stays as a link while boxes
move over), the hub's machine and talk alarms post in process, and a tapped Outreach move's task closing posts one normal notice that opens the
lead card. The channel is Web Push to the home-screen app (`hub/webpush.py`, `web/sw.js`; needs `cryptography` and
`VAPID_PRIVATE_KEY`; the page must be opened on the `hub.https` name), and nothing else: Telegram was retired on 2026-12-13. A push that
fails (no key, no phone subscribed, the push service down) leaves its notices held in the inbox, and the minute loop
sends them again on its next pass.

## Live agents: answers land in the chat that asked (task 1996)

Until now his answer on Decisions ran in a hidden copy of the asking chat (`claude -p --resume`, a fork while it was
open), so the chat he looked at never showed it. Beacon's hand-off agents on the home server are now **live chats
Beacon starts itself** ([client/beacon-agent](../client/beacon-agent)): one interactive Claude Code session per agent,
in a herdr-core terminal (`hc`, task 2034: his Herdr app shows it under the space "Beacon agents", Mac and phone)
watched by a systemd unit of its own (`beacon-agent-<task>-<id>`, listed on /machines, never held by the
usage brake), with Remote Control on (it is also a chat in his Claude app, named after the task) and a **Beacon
channel** ([Claude Code Channels](https://code.claude.com/docs/en/channels)): an MCP server that pushes his answers
into the running session. Typing in the app reaches the same session. One agent, two windows, no copies.

- `beacon-agent start --task ID --brief "…"` starts one; the brief goes in through the channel once it is up.
  answer-dispatcher's fresh runs (an answer for other work, a handed-off or too-big session, feedback) start one too,
  with the run's prompt as its brief; at the cap, or with `BEACON_LIVE_AGENTS=0`, the hidden `claude -p` run instead.
  The dispatcher waits until the brief is in the chat; a start that fails, or a brief that never lands, ends the agent,
  removes the brief, and the hidden run takes the answer, with a note on the task saying so. A dispatcher run killed
  while it waits leaves the agent's id in its `taken` mark: the next tick ends that agent, then gives the answer
  back (unless the brief is already in its chat, which then carries it out).
  Answers to chats he opened himself in the desktop app still take the old way (a follow-up).
- Only his own login (answered on the page or a task note) reads as his words in the chat; an answer an agent
  recorded says so. The prompt hooks step aside in a live agent, so nothing is handed in twice.
- The channel polls the hub for answers to its own session's cards (and taps on its reply cards), pushes each, waits
  for the session's transcript to record it (`<channel source="beacon" card="ID">`), and only then claims it. One that
  never lands marks the agent broken, alarms, and answer-dispatcher's old path carries it out: never lost.
  An agent mid-turn takes the answer into its queue and reads it at its next step (or when the turn ends): the
  channel waits for that as long as the turn runs, and the watchdog leaves it meanwhile.
- answer-dispatcher leaves a live agent's answers to its channel (the 15-minute watchdog still watches them); an
  agent that ended (idle past 2 h, a reboot) is reopened live by his answer (`claude --resume`, same conversation).
  Five live at most (~460 MB each).
- Question dialogs: a dialog would lock the agent until clicked in the chat, where no Beacon answer reaches it. In
  a live agent a PreToolUse hook turns `AskUserQuestion` into a Beacon card and tells the agent to write the question
  as plain text and end its turn (his pick, 2026-11-24).
- A self-made channel loads only with `--dangerously-load-development-channels`, which asks one confirm at every
  start (Anthropic's lock; personal plans have no allowlist). `beacon-agent run` answers it and alarms on any screen
  it does not know (it never trusts a folder outside the projects folder).
- Not covered yet: chats he opens himself in the desktop app run as `claude --print --sdk-url`, where channels are
  ignored; their answers still go the old way.

## Any agent, any harness: answers typed into its herdr-core terminal (task 2034)

Beacon is not tied to the Claude app. Agents running in a [herdr-core](https://herdr.dev/core/) terminal (`hc`, a
systemd unit on the home server; the Herdr desktop and phone apps attach to it over SSH) get his answers typed
into that same terminal, whatever the harness: Claude Code on his subscription, oh-my-pi, Codex, any model.

- `tasks` outside Claude Code files cards under its terminal: `session_id` `hc:<machine>/<terminal>` (from
  `$HC_TERMINAL_ID`). A Claude Code running in hc keeps its `Claude Code:<sid>` id; the dispatcher finds its
  terminal through `~/.claude/sessions/<pid>.json`.
- answer-dispatcher checks this machine's live hc terminals first: an idle or done agent gets
  `[Beacon ?ID] <his answer>` via `hc send`; mid-turn or in a dialog it waits for the next tick (the watchdog
  alarms if it never goes). The mark is read off the terminal before every send, so nothing is typed twice.
- Agents on machines the home server's core added (`hc machine add <box>`) are reached as `<machine>/<t>` too.
- A terminal that is gone falls back to the existing routes (live Beacon agent, resume,
  fresh run). A plain shell is never typed into.
- oh-my-pi sessions count like any other agent's: the collector reads their logs (see "What gets read") into
  /usage and the live view, with turn markers, so the nightly endings backstop writes their ending cards too
  (omp has no Stop hook). A job that runs `omp -p` shows on /ai like one that runs `claude -p`.

## Endings: every session ending is a card (task 1857)

The owner runs dozens of sessions an hour and never opens them to learn what they did. Every Claude Code reply is posted
by the Stop hook (`tasks hook-stop`, before anything else it checks) to `POST /api/endings`: its first line
(✅ done / ⚠️ stuck / ❓ needs you), the suggested next step (the reply's last line) and up to 2 button labels (the
next-step box's, else "Go ahead"). One card per session ([hub/endings.py](../hub/endings.py)): a later reply replaces it.

- One pile: a ❓ or ⚠️ reply becomes an open decision of kind `ending` in the deck (source `ending-card:`), with the
  reply's buttons (else "Go ahead" / "Try again"). A decision the session files itself replaces it; its next reply
  withdraws it; a re-stop of the same reply never deals it again. Stuck reaches him only this way, once the agent's own
  fix failed. Answering it resumes the session like a tap.
- ✅ replies are a log behind one line under the deck ("N finished lately", `#/finished`): "Got it" clears one (undo in
  the toast), "Clear all" the lot. They leave after 3 days untouched.
- A button tap (`POST /api/endings/<id>/act`) files an answered decision of kind `ending` on that session.
  answer-dispatcher carries it on at once (no live-chat grace, no "took the default" skip): `claude -p --resume` of
  that very session when its log is on the home server (`--fork-session` while it is still open; a fresh run past 600k tokens),
  else a fresh run with the card's reply as context (Mac and the Windows PC sessions, for now).
- `claude -p` automations post no card, except answer-dispatcher's runs (`BEACON_ENDINGS=1`); `TASKS_HOOKS=0` never.
  How a session was started is read from `ps`; on Windows, which has none, from the session's own log (`entrypoint`).
- A reply that is JSON is told in words ("12 claims, 1 not ok: …"), on the way in and for rows stored before.
- Getting through: the hook first writes the reply to `~/.cache/tasks-hook/<session>.ending`, then gives the post 4 s
  of its own time. A miss (the hub restarting, a slow token lookup) is tried again by a detached helper
  (`tasks hook-stop --post <session>`, for about 4 minutes); every try posts the newest queued reply, so a late one
  never puts an old reply over a new card. Only what is still unsent after that waits for the backstop.
- A fork answer-dispatcher starts (the asking chat was still open) posts its ending under its own session id, on
  purpose: a tap on that card then resumes the fork, which holds the turns the original chat never saw.
- Backstop: every live snapshot records each session whose turn ended (`ending_seen`); `GET /api/endings/missed`
  lists those with no card. `client/endings-backstop` (the home server, nightly timer) posts marked lines as they are and sends
  the rest to one Haiku call (40 a call, 3 calls max); nothing missed, no call.

## Friends on the TV wall: `client/beacon-friend` (task 2192)

A friend's agents show on the wall TV next to the owner's, counts only. The friend's machine runs this repo's own
collector (`collector/collect.py`, `live.py`: every agent it reads) in a numbers-only mode every minute and posts
today's totals to the public pulse service: tokens per agent, list-price spend (`hub/pricing.py`; no public price,
no $), open and working sessions, and Claude / Codex plan limits. Claude's come from Claude Code's status line
(`rate_limits`; it wraps the existing status line and prints it unchanged, never reads a login), Codex's from its
session logs. No prompts, paths, project names or session ids leave the machine.

- The owner mints a friend: `agent-pulse.py friend add NAME` on the pulse host prints a token and the one prompt the
  friend pastes into their own Claude (clone, read, `show`, `install`). `friend list`, `friend remove NAME`.
- `beacon-friend install --url … --token …` schedules it (launchd, systemd user timer or cron, Task Scheduler) and
  sends once; `show` prints exactly what would be sent; `uninstall` undoes everything.
- The receiver and the TV's feed (`/wall`, token only) live in the pulse service (linux-setup `agent-pulse.py`);
  the TV is the beacon-tv repo.

## Design system

One layer, in this order on every page: `web/tokens.css` (every colour, spacing step, radius, type size and
timing, for both themes) → `web/app.css` (shared components: buttons, chips, cards, tables, overlays, motion)
→ the page's own sheet → `web/hub.css` (the header and phone tab bar, last so nothing overrides it).
`tests/test_design.py` fails on a raw colour outside `tokens.css`, on `:not(#x)` specificity hacks and on a page
that loads its sheets in another order. Pages ask for a width with `--page-w` on their `body` class (dashboards
1200 px, reading pages `--page-narrow`). The hub serves each page with `?v=` versions on its CSS and JS, so
those are cached for good and only the page itself is revalidated. The page also carries an import map and a preload
for every module its script imports ([hub/assets.py](../hub/assets.py)), so imports cost no round trips either.

