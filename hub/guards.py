# pyright: strict
"""The guardrails of the agents that work on tasks, for the Journey page (hub/journey.py).

Each one is read from the file that holds it each time the page asks, so the page can't say something the code no
longer does: the merge rules (`.agent/automerge.json`), `client/task-agent`, `client/agentrun.py` and the worker units
of the owner's setup repo. A file that changed its shape shows as "not read", never as an old number.
"""
import json
import logging
import os
import re
from typing import Any, cast

import limits
from featuremap import unit_env

log = logging.getLogger('beacon.guards')
Obj = dict[str, Any]

AGENTRUN = os.path.join(limits.ROOT, 'client', 'agentrun.py')
RULES = '.agent/automerge.json'
NO_CAP = 10000  # a day's cap this high is no cap: say so
# what a protected path holds, in a stranger's words (the first that fits)
AREAS = (('logins and secrets', re.compile(r'auth|secret|login|whois|token|gate\.py|webpush|settings|npmrc|gitleaks', re.I)),
         ('the database', re.compile(r'sql|store|/db|drizzle|migration|tasks\\?\.py', re.I)),
         ('checks and rules', re.compile(
             r'check|test|ratchet|scores|canar|nightly|exceptions|baseline|ruff|pyright|biome|jscpd|knip|eslint|vitest|coverage'
             r'|tsconfig|toml|cfg|\.ini|\.git|\.agent|\.claude|requirements|package|\.md|supply|release|fail_first|uv', re.I)),
         ("the agents' own tools", re.compile(r'client/|agent', re.I)),
         ('the server', re.compile(r'server|hub/|ts/', re.I)))


def area_of(path: str) -> str:
    return next((name for name, rx in AREAS if rx.search(path)), 'other')


def view(gate: Obj, folder: str) -> list[Obj]:
    """Every guardrail as one card; `gate` is the merge gate's state now, `folder` the worker units."""
    out: list[Obj] = []
    for gid, title, build in (('protected', 'Protected parts', protected), ('review', 'Second opinion', review),
                              ('checks', 'Checks', checks), ('runs', 'Limits', lambda: runs(folder)),
                              ('breaker', 'Circuit breaker', lambda: breaker(gate))):
        try:
            out.append({'id': gid, 'title': title, **build()})
        except (OSError, ValueError, KeyError, AttributeError, TypeError) as e:
            log.warning('guardrail %s: %s', gid, e)
            out.append({'id': gid, 'title': title, 'icon': '⚠️', 'value': '?', 'unit': 'not read', 'file': '', 'bad': True,
                        'line': 'Its file changed shape.'})
    return out


def rules() -> Obj:
    return cast(Obj, json.loads(limits.source_text(limits.AUTOMERGE)))


def found(pattern: str, text: str) -> str:
    m = re.search(pattern, text, re.M)
    if not m:
        raise ValueError(f'{pattern[:40]} not found')
    return m.group(1)


def protected() -> Obj:
    paths = cast(list[str], rules()['deny_paths'])
    by: dict[str, int] = {}
    for p in paths:
        by[area_of(p)] = by.get(area_of(p), 0) + 1
    return {'icon': '🔑', 'value': str(len(paths)), 'unit': 'rules', 'line': 'Touch one, and only a person can merge it.',
            'bars': [{'label': k, 'n': n} for k, n in sorted(by.items(), key=lambda x: -x[1])], 'file': RULES}


def review() -> Obj:
    policy = found(r"^    'review': (\{.*\}),", limits.source_text(AGENTRUN))
    if 'agentrun.merge_gate(' not in limits.source_text(limits.TASK_AGENT):
        raise ValueError('the gate no longer reviews')
    usd = float(found(r"'budget': ([\d.]+)", policy))
    return {'icon': '👀', 'value': 'Every', 'unit': 'merge by code',
            'line': 'A fresh AI reads the change first. It never saw how it was made.',
            'facts': [['🧰', 'reads only, no tools' if "'tools': ''" in policy else 'has tools'], ['💵', f'${usd:g} at most']],
            'file': 'client/agentrun.py'}


def checks() -> Obj:
    r = rules()
    return {'icon': '✅', 'value': f"{int(r['min_checks'])}+", 'unit': 'must be green',
            'line': 'Tests, types, security, secrets. One red, no merge.',
            'facts': [['📏', f"{int(r['max_lines'])} lines at most"], ['📄', f"{int(r['max_files'])} files at most"]],
            'file': RULES}


def run_limits() -> Obj:
    """What one run may use: minutes, dollars of work at list prices, and the most failed runs a task can get before it
    is the owner's (one more than the pauses between them; most go back to him after the first). What a file does not
    say is left out."""
    agent, run = limits.source_text(limits.TASK_AGENT), limits.source_text(AGENTRUN)
    minutes = re.search(r"'TASK_AGENT_TIMEOUT', str\((\d+) \* 60\)", agent)
    usd = re.search(r"'TASK_AGENT_RUN_USD', '(\d+)'", run)
    pauses = re.search(r'^AGAIN = \((.+)\)$', agent, re.M)
    out: Obj = {'minutes': int(minutes.group(1))} if minutes else {}
    if usd:
        out['usd'] = int(usd.group(1))
    if pauses:
        out['tries'] = len(pauses.group(1).split(',')) + 1
    return out


def runs(folder: str) -> Obj:
    text, may = limits.source_text(limits.TASK_AGENT), run_limits()
    default = int(limits.need(limits.env_default(text, 'MAX_RUNS_A_DAY')[0], 'runs a day'))
    cap = max((int(e.get('TASK_AGENT_MAX_RUNS') or default) for e in unit_env(folder).values() if 'TASK_AGENT_SHARD' in e),
              default=default)
    return {'icon': '⏱️', 'value': str(may['minutes']), 'unit': 'minutes a run',
            'line': 'Then it is stopped. All stop when the paid plan is used up.',
            'facts': [['💵', f"${may['usd']} of work a run"],
                      *([['🔁', f"{may['tries']} failed runs at most, then it is yours"]] if 'tries' in may else []),
                      ['📆', 'no daily limit' if cap >= NO_CAP else f'{cap} runs a day']],
            'file': 'client/task-agent'}


def breaker(gate: Obj) -> Obj:
    fails = int(found(r'^FAILS_IN_A_ROW = (\d+)', limits.source_text(limits.TASK_AGENT)))
    broken, known = gate.get('state') == 'broken', gate and 'not reported' not in str(gate.get('now'))
    lo, hi = cast(list[int], rules()['hours'])
    return {'icon': '🧯', 'value': 'Tripped' if broken else 'Armed' if known else 'Not reported', 'unit': '', 'bad': broken,
            'line': f'One undone merge stops all merging. {fails} failed bug fixes in a row stop that agent.',
            'hours': [lo, hi], 'file': 'client/task-agent'}
