<p align="center">
  <img src="web/icon-192.png" width="96" alt="Beacon logo">
</p>

<h1 align="center">Beacon</h1>

<p align="center">
  <b>Mission control for a one-person studio run by AI agents.</b><br>
  Your agents do the work. You get the results, the decisions and nothing else, on your phone.
</p>

<p align="center">
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-blue.svg"></a>
  <img alt="Python 3.11+, no dependencies" src="https://img.shields.io/badge/python-3.11%2B%20%C2%B7%20zero%20deps-3776AB?logo=python&logoColor=white">
  <img alt="Works with Claude Code, Codex, OpenCode" src="https://img.shields.io/badge/agents-Claude%20Code%20%C2%B7%20Codex%20%C2%B7%20OpenCode-D97757">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#job-search">Job search</a> ·
  <a href="docs/reference.md">Full reference</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/readme/hero-dark.jpg">
    <img alt="Beacon's home page: this week's results (reach, new users, paying, money in) and every project's team at work" src="docs/readme/hero-light.jpg">
  </picture>
  <br><sub>Demo data. Light and night themes.</sub>
</p>

## Why

I run about a dozen coding agents across my machines. They ship a lot, and I was drowning: terminals everywhere, no idea
what was done, what was stuck and what was waiting on me. Beacon is the one page I open instead. It's built for a phone,
because that's where I check it, dozens of times a day.

## What you get

<table>
  <tr>
    <td width="33%" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/readme/decisions-dark.jpg">
        <img alt="Decisions: one question at a time, the options as buttons" src="docs/readme/decisions-light.jpg">
      </picture>
      <b>🧭 Decisions.</b> When an agent needs you, you get one question with buttons. Tap, and the agent carries on.
    </td>
    <td width="33%" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/readme/tasks-dark.jpg">
        <img alt="Tasks: today's goal and this week's numbers" src="docs/readme/tasks-light.jpg">
      </picture>
      <b>✅ Tasks.</b> One list that you and the agents share. Agents pick up work, file what they find and close it with the result.
    </td>
    <td width="33%" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/readme/jobsearch-dark.jpg">
        <img alt="Job search: one card per company, with the drafted mail and the next step as a button" src="docs/readme/jobsearch-light.jpg">
      </picture>
      <b>💼 Job search.</b> Agents scan the job boards every night and draft your mails. You only hit send.
    </td>
  </tr>
</table>

- 📊 **Results first.** Reach, new users, paying users and money in sit at the top, not commits.
- 👀 **Live view.** See what every agent on every machine is doing right now, and what it costs.
- 🛑 **Approval gate.** Risky actions (sending mail, deploying, deleting) wait for your yes.
- 🖥️ **Machines and jobs.** Every background job, its last run and when it may run next. Broken ones ping your phone.
- 🔔 **Quiet pings.** Only urgent things buzz right away. The rest comes as one quiet digest, never at night.
- 🧠 **Knowledge.** Search your notes and every past agent session in one place.

## Quick start

You need Python 3.11 or newer. There's nothing to install.

```sh
git clone https://github.com/yakubmurcek/beacon && cd beacon
TASKS_TOKEN=demo USAGE_TOKEN=demo python3 hub/server.py   # leave this running
TASKS_TOKEN=demo python3 scripts/demo.py                   # in a second terminal: made-up tasks and decisions
```

Open http://127.0.0.1:4829 and click around. Everything you see is made up.

To make it yours, copy `config.example.json` to `~/.config/beacon/config.json` and fill in your names. Then run
`collector/collect.py` on each machine where your agents work. The [reference](docs/reference.md) covers all of it.

## Job search

Beacon can run a whole job hunt for you. Every night a scout reads the job boards and has Claude rate each new
opening against your profile. The best openings go to your phone. Every company becomes a card with the role, the
fit and a drafted mail. **Agents never send anything. You do.**

Try it on the made-up example:

```sh
JOB_SEARCH_DATA=examples/job-search TASKS_TOKEN=demo USAGE_TOKEN=demo python3 hub/server.py
```

Then open http://127.0.0.1:4829/outreach. To run your own search, follow [jobsearch/README.md](jobsearch/README.md).

## How it works

```
 your machines                        Beacon (one Python process)            you
 ─────────────                        ───────────────────────────            ───
 Claude Code, Codex,  ── collector ──▶  SQLite + JSON API + web pages  ◀──── phone / laptop
 OpenCode sessions      (every 10 s)          ▲
                                              │ tasks, questions, results
 agents  ─────────── tasks CLI ───────────────┘
```

- **No dependencies.** It's the Python standard library and SQLite, with plain JS pages and no build step.
- **Agents are users.** They file tasks and ask questions through the same API you use (`client/tasks`).
- **Your data stays home.** The collector reads your agents' local session logs and sends usage (project, model,
  tokens, time), session names and machine health only to your own Beacon, with a token. Keep Beacon on your own network, for example Tailscale.
- **Nothing personal in the code.** Names, machines and paths come from your config.

## Status

Beacon is my daily driver, so it changes most days. It's built for one person running their own agents, not for a
team. Issues and ideas are welcome.

## License

[MIT](LICENSE)

## How we ship

Every change is a short branch and one pull request into `main` (squash merge, branch deleted). The ruleset on `main` requires the checks to pass on an up-to-date branch: the one `check`, `PR title` (`type(scope): summary`), `PR size` (a warning over 400 changed lines, red over 3000, lockfiles and generated files left out; the `big-ok` label for an exception) and `gitleaks`. Merging to `main` is the release; the machines that run it pull `main`.

Roll back: a PR reverting the squash commit, then pull on the machines that run it.
