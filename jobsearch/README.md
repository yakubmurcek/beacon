# Job search

Let agents run your job hunt. You only read, decide and hit send.

- 🌙 **Every night** a scout reads the job boards (StartupJobs, jobs.cz, LinkedIn, Webtrh and company career pages)
  and has Claude rate every new opening 1 to 5 against your profile. Anything rated 4 or 5 goes to your phone.
- ☀️ **Every morning** a checker opens every ad you track and marks the ones that closed.
- 🗂️ **One card per company** in Beacon: the role, how well it fits, how much AI the ad wants, whether the ad is still
  up, the drafted mail and the next step as a button.
- 📬 **Your real mail on the card.** Who wrote last sets the status: their reply turns a card into *They replied*,
  your mail into *Wait for their answer*, with the newest mails listed on top. It reads a read-only SQLite of your
  mail (`JOB_SEARCH_MAIL_DB`, default the hub's corpus; the shape is in `jobsearch/mailbox.py`), matched by the firm's
  addresses and, once you are in touch, by its web domain in threads you wrote in. Nothing is typed by hand.
- 🧵 **The thread as a short story.** A cheap model (Haiku through `claude -p`, `jobsearch/story.py`) turns the mails
  into a few steps ("They asked you to update your CV", "You sent the updated CV", ...) and, when they asked you
  something, the next step says what to answer. Kept per thread, asked again only on a new mail, capped per day
  (`MAIL_STORY_DAILY_CALLS`); until it answers, the card lists the subject lines.
- ✋ **Agents never send anything.** The card shows the drafted mail with a send link and a Copy text button. You send it.

<p align="center">
  <img src="../docs/shots/2026-12-14-job-search-example.jpg" width="820" alt="The job search in Beacon: one card per company, filters on top">
</p>

## Try it in one minute

```sh
git clone https://github.com/yakubmurcek/beacon && cd beacon
JOB_SEARCH_DATA=examples/job-search TASKS_TOKEN=demo USAGE_TOKEN=demo python3 hub/server.py
```

Open http://127.0.0.1:4829/outreach. The companies and people there are made up.

## Run your own search

You need Python 3.11+ and [Claude Code](https://claude.com/claude-code), signed in. You also run Beacon itself, because
that's where the cards live. The scout and the checker run without it.

- 💳 **Cost:** ratings run through Claude Code (`claude -p`, Sonnet) on your own plan, no API key. At most 3 runs of 30
  openings a night.
- 🌍 **Where:** the built-in boards are Czech (StartupJobs, jobs.cz, Webtrh), plus LinkedIn and any company that hires
  through Ashby, Greenhouse, Lever or BambooHR. You set the search words, the places and the boards in your profile.
- 🔗 **LinkedIn:** the scout reads LinkedIn's public job pages, one request every few minutes. Read their terms first,
  and turn it off with `JOB_SCOUT_LINKEDIN=0` if you'd rather not.

1. **Copy the example somewhere private.** Your CV and applications go in there, never in this repo. A private git
   repo works best: the jobs commit their own files, so every machine sees the same state.
   ```sh
   cp -r examples/job-search ~/job-search
   ```
2. **Write your profile.** Open `~/job-search/profile.toml` and replace Sam with you: who you are, what you want, the
   search words, the boards and how to rate. The comments in the file say what each part does.
3. **Test the scout without sending anything.** `--seed` marks today's openings as seen. `--dry` rates the new ones
   and prints the message.
   ```sh
   export JOB_SEARCH_DATA=~/job-search SCOUT_DIR=~/.job-scout
   python3 jobsearch/scout.py --seed
   JOB_SCOUT_LINKEDIN=0 python3 jobsearch/scout.py --dry
   ```
4. **Set up phone messages.** The scout sends picks with a `notify` command. Put any script by that name on your
   PATH, for example one that posts to [ntfy.sh](https://ntfy.sh):
   ```sh
   #!/bin/sh
   # ~/bin/notify  --from "<who>" "<message>"
   shift 2; curl -s -d "$*" ntfy.sh/<your-secret-topic>
   ```
5. **Run it every day.** For example with cron (`crontab -e`). LinkedIn is asked slowly, so the night run takes hours:
   ```
   0 1 * * * cd ~/beacon && JOB_SEARCH_DATA=~/job-search SCOUT_DIR=~/.job-scout python3 jobsearch/scout.py
   0 7 * * * cd ~/beacon && JOB_SEARCH_DATA=~/job-search python3 jobsearch/adcheck.py
   ```
6. **Open your cards.** Start Beacon with `JOB_SEARCH_DATA=~/job-search` (as in "Try it") and go to `/outreach`.
   To draft a mail, open Claude Code in `~/job-search` and ask, for example "draft the mail for Northwind Labs". Its
   `CLAUDE.md` makes every agent draft into `drafts/`, log it in `applications.md` and never send.

## How it works

<details>
<summary>The files, the data folder and the scout's night, for tinkerers</summary>

### The pieces

| What | When | File |
|---|---|---|
| **Scout**: fetch new openings, have Claude rate them 1-5, send the 4s and 5s to the phone, append them to `scout/found.md` | nightly timer (it asks LinkedIn slowly, so a run takes hours) | `scout.py`, `langfuse_log.py` |
| **Ad check**: open every tracked ad, record open / closed / can't tell and the day it went up, in `ads-live.json` | morning timer | `adcheck.py` |
| **Cards**: join every file into one card per company, with filters and the next-step buttons | on every page load, rebuilt when a file changes | `cards.py`, drawn by `hub/outreach.py` + `web/outreach.js` |
| **Buttons**: a tap files the card's brief as a task; the task agent writes the draft into `drafts/` | on tap | `cards.py` `Brief`, `client/task-agent` |
| **Where the data lives** | | `data.py` |

### Code here, the person in a data folder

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
| `market/summary.json` | what the work pays, computed from the market archive | `pay.py` |
| `companies.json` | `{sites: {name: url}}`: firms' websites, for logos | agents |

### The scout's night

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

### The market archive

`jobsearch/market.py` keeps the Czech state's open data every night, raw: every open vacancy in the country with its
pay (one full file a day), what changed that day (files back to 2024-10-31) and the yearly pay survey by occupation
and region. It catches up on change files it missed; a full file is gone once the next replaces it, so it retries, and the run
fails when the night's full file is not there after 04:00 or no change file came for over 2 days (the source itself skips
single days: noted, not failed). With `JOB_MARKET_DATA` set, the scout and the ad check also keep each
board answer they read in `raw/boards/`, one file a run, since an ad's text and pay are gone once it closes. The folder
must be outside this repo: the state's files name employers' contact people.

```
JOB_MARKET_DATA=~/job-market-data python3 jobsearch/market.py --dry
```

### What the work pays

The **Pay** tab beside the firms: pick a job and a region, drag the pay you want to ask, and see how many of 100 people in
that job earn less. `jobsearch/pay.py` computes it into `market/summary.json` in the data folder; `market.py` runs it at the
end of its night. The summary holds counts and pay only, no employer and no ad text.

- **Surveyed pay** is what people really earn (the state's pay survey, private sector, with bonuses). **Advertised pay** is
  the lowest pay an ad at the labour office offers. They are never averaged or drawn in one chart;
  only the scout's picks carry a line for the surveyed middle of their job, when the title names one.
- `[market]` in `profile.toml`: `region` (the one it opens on), `ask` (per job code), `roles` (other CZ-ISCO codes).

```
JOB_SEARCH_DATA=~/job-search JOB_MARKET_DATA=~/job-market-data python3 jobsearch/pay.py
```

### The page

`JOB_SEARCH_DATA=examples/job-search OUTREACH_BRAIN=/nonexistent TASKS_TOKEN=demo USAGE_TOKEN=demo python3 hub/server.py`, then open
`http://127.0.0.1:4829/outreach#leads?p=job-search`. Every card field is listed in the reference,
[docs/reference.md "Outreach and the job search"](../docs/reference.md#outreach-and-the-job-search-httpbeaconoutreach). The tests are in `tests/test_jobsearch.py`, on the example.

`OUTREACH_BRAIN=/nonexistent` keeps Beacon's other lead lists off the page, so you see only the job search.

</details>
