# pyright: strict
"""What keeps a background job safe, for its panel on Workflows (http://beacon/map): what waits, why a repeat does no
harm, what is tried again and the hard limits. How its runs are kept comes from the run history (hub/jobruns.py).

RULES says which kinds of rule a job has. Each entry is a function that reads the job's own file every time the page
asks and first finds the line of code that does it, so a rule or a number the code no longer has shows as "Not read",
never as an old one. A job's kind left out of RULES is not needed there; None is a rule the job lacks.
A box's own values (Environment= in its unit, the owner's setup repo) beat the code's defaults.

Each job of GET /api/automations carries them as `safety`: [{"kind": "queue"|"once"|"again"|"limit", "text",
"state": "ok"|"none"|"unread"}].
"""
import glob
import logging
import math
import os
import re
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import guards
import limits
from featuremap import WORKER, unit_env
from settings import TIMEZONE

log = logging.getLogger('beacon.safety')
CLIENT = os.path.join(limits.ROOT, 'client')
DISPATCHER = os.path.join(CLIENT, 'answer-dispatcher')
LIVE_AGENT = os.path.join(CLIENT, 'beacon-agent')
TASKS_CLI = os.path.join(CLIENT, 'tasks')
QUESTIONS = os.path.join(limits.ROOT, 'hub', 'questions.py')
TASKS = os.path.join(limits.ROOT, 'hub', 'tasks.py')


@dataclass
class Job:
    name: str
    setup: str  # the owner's setup repo on this box, '' without one
    store: Any  # the hub's database (hub/store.py)
    loose: Any = None  # the open PRs (hub/loose.py)

    def env(self, app: str) -> dict[str, str]:
        """What this job's unit sets for it."""
        return unit_env(os.path.join(self.setup, 'apps', app)).get(self.name, {})

    def file(self, *path: str) -> str:
        """A file of the setup repo (a `*` stands for a machine's folder)."""
        hits = glob.glob(os.path.join(self.setup, *path)) if self.setup else []
        if not hits:
            raise ValueError(f'{path[-1]} is not here')
        return limits.source_text(hits[0])


def product(text: str) -> float:
    return math.prod(float(x) for x in text.split('*'))


def number(text: str, name: str, env: Mapping[str, str] | None = None) -> float:
    """`NAME = 45 * 60`, or `NAME = int(os.environ.get('VAR', 30))` with the box's own VAR first."""
    m = re.search(rf"^{name} = (?:(?:int|float)\(os\.environ\.get\('(\w+)', (?:str\()?'?)?(\d[\d.]*(?: \* \d+)*)", text, re.M)
    if not m:
        raise ValueError(f'{name} not found')
    return float((env or {}).get(m.group(1) or '') or product(m.group(2)))


def proof(text: str, *lines: str) -> None:
    """The code that makes a rule true must still be there."""
    for line in lines:
        if line not in text:
            raise ValueError(f'{line[:60]!r} is gone')


def waiting(n: int) -> str:
    return f'{n} waiting' if n else 'Nothing waiting'


# ------------------------------------------------------------ his answers on decision cards

def answers_queue(job: Job) -> str:
    text = limits.source_text(DISPATCHER)
    proof(text, "'/api/questions?status=answered&pending=1", 'if busy_with(q, running()):', 'if len(busy) >= AT_ONCE:')
    with job.store.connect() as con:
        n = con.execute("SELECT COUNT(*) FROM questions WHERE status = 'answered' AND applied_at IS NULL").fetchone()[0]
    return f"{waiting(n)}, up to {number(text, 'AT_ONCE', job.env('claude-remote-control')):g} at once, one per project"


def answers_once(_job: Job) -> str:
    proof(limits.source_text(DISPATCHER), 'if not claim(q):')
    proof(limits.source_text(QUESTIONS), "'UPDATE questions SET applied_at = ?, taken_by = ? WHERE id = ? AND status = ? '\n"
          "                              'AND applied_at IS NULL'")
    return 'Each answer has an ID and is taken once'


def answers_again(_job: Job) -> str:
    proof(limits.source_text(DISPATCHER), "retried = os.path.join(STATE, 'retried', f'{qid}.json')",
          'if not os.path.exists(retried) and',
          "/release', {'by': ME}", "note(task['id'], f\"🤖 Resumed after his answer")
    return 'Cut off: once more. Failed: a note on its task, then it is yours'


def answers_limit(job: Job) -> str:
    text, live, env = limits.source_text(DISPATCHER), limits.source_text(LIVE_AGENT), job.env('claude-remote-control')
    proof(text, 'if len(recent_runs()) >= RUNS_PER_HOUR:', 'timeout=RUN_TIMEOUT)', "*agentrun.flags('answer')",
          "os.environ.get('BEACON_LIVE_AGENTS', '1')")
    proof(live, 'if live_count() >= MAX_LIVE:', 'if idle > IDLE_H * 3600')
    policy = guards.found(r"^    'answer': (\{.*\}),", limits.source_text(guards.AGENTRUN))
    proof(policy, "'budget': USD")
    return (f"{number(text, 'RUNS_PER_HOUR', env):g} runs an hour, "
            f"{number(text, 'RUN_TIMEOUT') / 60:g} min and ${guards.run_limits()['usd']} of work each. "
            f"A live chat: no time limit, {number(live, 'MAX_LIVE', env):g} at most, "
            f"closed after {number(live, 'IDLE_H', env):g} h idle")


# ------------------------------------------------------------ the task agent's runs

def for_later(bodies: list[str]) -> int:
    """How many of these tasks name a `Not before` still ahead (`tasks handoff --at`): no worker takes them yet."""
    later = re.compile(guards.found(r"^NOT_BEFORE = re\.compile\(r'(.+)', re\.I\)$", limits.source_text(TASKS_CLI)), re.I)
    now = datetime.now(ZoneInfo(TIMEZONE)).strftime('%Y-%m-%dT%H:%M')
    return sum(any((f'{d}T{t.zfill(5)}' > now) if t else d > now[:10] for d, t in later.findall(body)) for body in bodies)


def tasks_queue(job: Job) -> str:
    text = limits.source_text(limits.TASK_AGENT)
    proof(text, "WAITS = ('parked', 'needs-spec')", "and not cli.not_yet(t.get('body'))]", 'return work(ready[0]')
    with job.store.connect() as con:
        rows = con.execute("SELECT id, body FROM tasks WHERE status = 'todo' AND tags LIKE '%\"claude\"%' "
                           "AND tags NOT LIKE '%\"parked\"%' AND tags NOT LIKE '%\"needs-spec\"%'").fetchall()
    now = [{'id': r[0], 'body': r[1]} for r in rows if not for_later([r[1] or ''])]
    held = limits.held_tasks(now, job.loose.own_pr() if job.loose else None)
    if held is None:
        raise ValueError('GitHub is unread, so which tasks are held is not known')
    later = len(rows) - len(now)
    return (waiting(len(now) - len(held)) + (f', {later} for later' if later else '')
            + (f', {len(held)} held until the open PRs are finished' if held else '') + ', one run each')


def tasks_once(_job: Job) -> str:
    proof(limits.source_text(limits.TASK_AGENT), "{'status': 'doing', 'if_status': 'todo', 'claim':")
    proof(limits.source_text(TASKS), 'WHERE id = ? AND status = ifnull(?, status)')
    return 'A task is taken once, by one run'


def ordinal(n: int) -> str:
    return f"{n}{'th' if 10 < n % 100 < 14 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def tasks_again(_job: Job) -> str:
    text = limits.source_text(limits.TASK_AGENT)
    proof(text, 'again = (died == 0', "{'status': 'todo', 'tags': [t for t in now['tags'] if t != TAG]}",
          'if len(seen.get(str(tid), [])) >= RETRIES_A_DAY:')
    pauses = limits.tries(text)
    last = len(pauses) + 1
    when = ' and '.join(filter(None, (', '.join(map(str, pauses[:-1])), str(pauses[-1]))))
    return (f"Failed: again after {when} min, the {ordinal(last)} is yours. Cut off: once more. "
            f"Could not start: {number(text, 'RETRIES_A_DAY'):g} times a day")


def tasks_limit(job: Job) -> str:
    text, env = limits.source_text(limits.TASK_AGENT), job.env('task-agent')
    proof(text, 'sum(len(runs_today(d)) for d in counted_states()) >= MAX_RUNS_A_DAY', 'if spent >= DAILY_USD:',
          'week >= WEEK_PCT:')
    usd = float(env.get('TASK_AGENT_RUN_USD') or guards.run_limits()['usd'])
    day = [words for n, words in ((number(text, 'MAX_RUNS_A_DAY', env), '{:g} runs a day'),
                                  (number(text, 'DAILY_USD', env), '${:g} of work a day')) if n < guards.NO_CAP
           for words in [words.format(n)]]
    whose = '' if not day or env.get('TASK_AGENT_TAPPED') == '1' else ' for all runs together'
    week = number(text, 'WEEK_PCT', env)
    caps = (' and '.join(day) or 'no daily limit') + whose
    return (f"{number(text, 'TIMEOUT', env) / 60:g} min and ${usd:g} of work a run, {caps}. "
            f"Stops when {'the' if week >= 100 else f'{week:g}% of the'} week's plan is used up")


# ------------------------------------------------------------ the scouts and the App Store numbers

def events_file(job: Job) -> str:
    return job.file('apps', 'event-scout', 'event-scout')


def events_once(job: Job) -> str:
    proof(events_file(job), 'and not told(e, seen):', 'and not told(e, asked):')
    return 'An event you were told about is not sent again'


def events_again(job: Job) -> str:
    text = events_file(job)
    proof(text, "Failed(said, 'the login was refused', False", "Failed(said, 'the plan is used up for now', False",
          "Failed(said, 'the AI service was busy', True", 'if n == TRIES or not error.retry')
    return (f"{number(text, 'TRIES'):g} tries, {number(text, 'RETRY_PAUSE'):g} s apart, when it hung or the AI was busy. "
            'Never after a refused login or a used-up plan')


def events_limit(job: Job) -> str:
    text = events_file(job)
    proof(text, 'runs_today(today) >= MAX_RUNS_DAY', "'--max-budget-usd'", 'int(min(one, end - began))')

    def budget(kind: str) -> str:
        total, usd = guards.found(rf"^BUDGETS = .*'{kind}': \([\d* ]+, ([\d* ]+, [\d.]+)\)", text).split(',')
        return f'{product(total) / 60:g} min and ${float(usd):g} of work'
    return f"{number(text, 'MAX_RUNS_DAY'):g} runs a day. Each scout {budget('scout')}, the merge {budget('merge')}"


def jobs_once(_job: Job) -> str:
    text = limits.source_text(limits.SCOUT)
    proof(text, "i['key'] in seen", 'or fresh(seen, d)', 'mark(seen, new[idx])')
    return f"An opening is rated once. The same job at the same firm: once in {number(text, 'DEDUP_DAYS'):g} days"


def jobs_again(_job: Job) -> str:
    text = limits.source_text(limits.SCOUT)
    proof(text, 'if e.code in (400, 401, 403, 404, 405, 410) or i == tries - 1:', 'time.sleep(5 * (i + 1))',
          'if e.code != 429 or attempt == 2:', 'time.sleep(3 * LINKEDIN_GAP)', 'for idx in rated:')
    tries = int(guards.found(r'^def get\(.*tries=(\d+)', text))
    return (f"A job board: {tries} tries, {pauses(tries)} s apart, never when refused. A LinkedIn search: once more after "
            f"{3 * number(text, 'LINKEDIN_GAP') / 60:g} min. Not rated: the next night")


def jobs_limit(_job: Job) -> str:
    return limits.job_scout(0, {})[0]['rule']


def pauses(tries: int) -> str:
    """The pauses of `time.sleep(5 * (i + 1))` between so many tries."""
    return ' and '.join(str(5 * (i + 1)) for i in range(tries - 1))


def store_file(job: Job) -> str:
    return job.file('hosts', '*', 'files', 'app-store-metrics.py')


def store_once(job: Job) -> str:
    proof(store_file(job), 'if (folder / f"{stem}.done").exists():', 'if not tsv.exists()')
    return 'A report already saved is skipped'


def store_again(job: Job) -> str:
    text = store_file(job)
    proof(text, 'time.sleep(5 * (i + 1))', 'until then it is fetched again whole on the next run')
    tries = int(guards.found(r'^def fetch\(url, attempts=(\d+)\)', text))
    return f'A download: {tries} tries, {pauses(tries)} s apart. A report still missing: the next day'


def store_limit(job: Job) -> str:
    whole = guards.found(r'^TimeoutStartSec=(\d+)min$', job.file('hosts', '*', 'files', 'app-store-metrics.service'))
    call = guards.found(r'subprocess\.run\(\["asc", .*timeout=(\d+)\)', store_file(job))
    return f'{whole} min a run, {int(call) / 60:g} min a call to Apple'


Rule = Callable[[Job], str]
RULES: dict[str, dict[str, Rule | None]] = {
    'answer-dispatcher': {'queue': answers_queue, 'once': answers_once, 'again': answers_again, 'limit': answers_limit},
    'task-agent': {'queue': tasks_queue, 'once': tasks_once, 'again': tasks_again, 'limit': tasks_limit},
    'event-scout': {'once': events_once, 'again': events_again, 'limit': events_limit},
    'job-scout': {'once': jobs_once, 'again': jobs_again, 'limit': jobs_limit},
    'app-store-metrics': {'once': store_once, 'again': store_again, 'limit': store_limit},
}


def view(name: str, setup: str, store: Any, loose: Any = None) -> list[dict[str, str]]:
    """A job's rules as they are now; [] for a job nobody has read the rules of yet."""
    job, out = Job(name, setup, store, loose), list[dict[str, str]]()
    for kind, rule in RULES.get('task-agent' if WORKER.match(name) else name, {}).items():
        if rule is None:
            out.append({'kind': kind, 'text': 'Not there yet', 'state': 'none'})
            continue
        try:
            out.append({'kind': kind, 'text': rule(job), 'state': 'ok'})
        except (OSError, ValueError, KeyError, AttributeError, TypeError, IndexError, sqlite3.Error) as e:
            log.warning('%s %s: %s', name, kind, e)
            out.append({'kind': kind, 'text': 'Not read', 'state': 'unread'})
    return out
