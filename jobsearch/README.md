# Job search

A job hunt run by agents, end to end, inside Beacon. Every night a scout reads the job boards and has Claude rate each
new opening against one person's profile. The best openings go to their phone. Every morning a checker opens every
tracked ad and marks the closed ones. Beacon's Outreach page shows the whole search as one card per company: open
roles, fit, how much AI each ad asks for, whether the ad is still open, the drafted mail and the next step as a
button. One tap on a button hands that step to an agent, which drafts the mail. Sending always stays a person's step.

![The job search on Beacon's Outreach page, drawn from the example](../docs/shots/2026-12-14-job-search-example.jpg)

## The pieces

| What | When | File |
|---|---|---|
| **Scout**: fetch new openings, have Claude rate them 1-5, send the 4s and 5s to the phone, append them to `scout/found.md` | nightly timer (it asks LinkedIn slowly, so a run takes hours) | `scout.py`, `langfuse_log.py` |
| **Ad check**: open every tracked ad, record open / closed / can't tell and the day it went up, in `ads-live.json` | morning timer | `adcheck.py` |
| **Cards**: join every file into one card per company, with filters and the next-step buttons | on every page load, rebuilt when a file changes | `cards.py`, drawn by `hub/outreach.py` + `web/outreach.js` |
| **Buttons**: a tap files the card's brief as a task; the task agent writes the draft into `drafts/` | on tap | `cards.py` `Brief`, `client/task-agent` |
| **Where the data lives** | | `data.py` |

## Code here, the person in a data folder

The code is generic. Everything about the person lives in one data folder outside this repo: a private git repo
in practice, so every machine sees the same files. Point at it with `JOB_SEARCH_DATA` or settings
`job_search.data`; with neither set, the page shows no job search. `examples/job-search` is a worked example to copy
(the employer, the firms and the contacts are made up, and there are no pay asks). The jobs write only into the
data folder and never into this repo (`data.inside_repo`, tested). When the folder is a git checkout, they commit and
push their own output files.

| File in the data folder | What | Written by |
|---|---|---|
| `profile.toml` | who they are and what they want (fed to the rating prompt), the rating rules, the search words and boards, the title and place filters, the page's Where filter, how drafts are written | the person |
| `CLAUDE.md` | rules every agent working the folder follows: never send, log every application | the person |
| `applications.md` | `\| date \| company \| role \| CV \| note \|`: every application; the status is read from the note's words (draft in drafts/x.md, not sent / sent / replied / interview / rejected / offer) | agents, the person |
| `drafts/*.md` | the mails: `Where:` / `Attach:` / `To:` / `Subject:` lines, `---`, the mail, `---`, notes | the button agents |
| `firms.json` (any name, listed in `profile.toml` `[[cards.firm_lists]]`) | researched firms, each with status, chance and why, contact, openings | a research agent |
| `roles-*.md` | a ranked scan of open roles (`### N. Company, Title` with `- **Apply:**` and `- **Fit (n/5):**` lines; a `## Near misses` table) | a research agent |
| `scout/found.md` | the scout's picks, under `## date` | scout |
| `ads-live.json` | `{ads: {url: {state, why, posted, checked, closed_since}}}` | ad check |
| `ai-levels.json` | `{levels: {url: {level, quote}}}`: how much AI the ad asks for, in its own words | an agent, as it reads a new ad |
| `companies.json` | `{sites: {name: url}}`: firms' websites, for logos | agents |

## The scout's night

1. Fetch: StartupJobs (the main source, so the run stops without it), Ashby, Greenhouse, Lever and BambooHR boards of
   named companies, jobs.cz, Webtrh and LinkedIn's public guest pages (`[search]` in `profile.toml`). LinkedIn
   blocks quick callers, so every LinkedIn call waits `LINKEDIN_GAP` (5.5 min). A block stops LinkedIn for the night.
2. Keep the new ones: not seen in 60 days, not the same role from another board, not older than 21 days, not a firm
   already in `applications.md`.
3. Read the full ad of every card-only opening (jobs.cz, Webtrh, LinkedIn) so the rating sees the stack, place and pay.
4. Rate: `claude -p --model sonnet` with read-only tools, 30 openings a run, at most 3 runs a night. The prompt is
   the profile's `about` and `rating_rules`. The answer is checked in plain code: only ids it was given, scores 1-5.
   Every rating, the low ones too, is kept raw on the box (`$SCOUT_DIR/ratings.jsonl`) and sent to Langfuse when
   keys are set.
5. Picks (4 and 5, ad still answering) go to `scout/found.md`, then one phone message through `notify`. Nothing new
   means no message. A source that fails three nights in a row sends one message.

```
JOB_SEARCH_DATA=examples/job-search JOB_SCOUT_LINKEDIN=0 SCOUT_DIR=/tmp/scout python3 jobsearch/scout.py --seed
JOB_SEARCH_DATA=examples/job-search JOB_SCOUT_LINKEDIN=0 SCOUT_DIR=/tmp/scout python3 jobsearch/scout.py --dry
JOB_SEARCH_DATA=examples/job-search python3 jobsearch/adcheck.py --dry
```

`--seed` marks today's openings seen, so the first real run rates only new ones. `--dry` rates (it calls Claude) and
prints the message, but sends and writes nothing. `JOB_SCOUT_LINKEDIN=0` keeps a daytime test from using up the
night's LinkedIn allowance. Beacon's Jobs tab shows the scout's nightly caps, read live from `scout.py`
(`hub/limits.py`).

## The page

`JOB_SEARCH_DATA=examples/job-search OUTREACH_BRAIN=/nonexistent TASKS_TOKEN=demo USAGE_TOKEN=demo python3 hub/server.py`, then open
`http://127.0.0.1:4829/outreach#leads?p=job-search`. Every card field is listed in the main README,
"Outreach and the job search". The tests are in `tests/test_jobsearch.py`, on the example.
