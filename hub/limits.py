"""The rules the background jobs obey: when each may act and how much, read live from the files the jobs read.

His rule (2026-12-13, "nothing should be hidden in background … this applies to anything, any script job like this"):
a job that only acts in some hours, or stops after a daily cap, must say so on Beacon, so a quiet night or a held merge
reads as the rule working, not as something broken. Nothing here is a copy: every number comes from the job's own
file at the moment the page asks (the repo's `.agent/automerge.json`, `client/task-agent`'s constants, `hub/notify.py`),
so changing the job changes the page.

GET /api/machines carries them as `limits`: [{"id", "icon", "title", "rule", "state": "open"|"closed"|"info"|"broken", "now",
"source"}]; the Jobs tab draws them on top. `tests/test_limits.py` fails when a new hour window or daily cap appears in
the hub or the task agent without a line here (COVERS), so the next one can't hide either.
"""
import ast
import json
import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from settings import TIMEZONE

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUTOMERGE = os.path.join(ROOT, '.agent', 'automerge.json')
TASK_AGENT = os.path.join(ROOT, 'client', 'task-agent')
NOTIFY = os.path.join(ROOT, 'hub', 'notify.py')
LABS = os.path.join(ROOT, 'hub', 'labs.py')

# The names (functions or constants) whose hour windows and daily caps this module shows; the test reads it.
COVERS = {
    'task-agent': {'merge_hours', 'automerge_repo', 'merge_round', 'quiet_now', 'QUIET', 'MAX_RUNS_A_DAY',
                   'RETRIES_A_DAY', 'weekly'},
    'notify.py': {'awake', 'WAKE', 'DAY_CAP'},
    'labs.py': {'DAY_CAP'},
}


def constants(path):
    """{NAME: value} for the plain literal assignments at the top of a Python file (no import, so no side effects)."""
    with open(path, encoding='utf-8') as f:
        tree = ast.parse(f.read(), path)
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                out[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                continue
    return out


def source_text(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def env_default(text, name):
    """The default of `NAME = int(os.environ.get('VAR', 'N'))`: (N, VAR), or (None, None)."""
    m = re.search(rf"^{name}\s*=\s*int\(os\.environ\.get\('(\w+)',\s*'(\d+)'\)\)", text, re.M)
    return (int(m.group(2)), m.group(1)) if m else (None, None)


def gate_defaults(text):
    """What the merge gate assumes when a rules file leaves `hours` or `per_day` out (client/task-agent)."""
    h = re.search(r"rules\.get\('hours',\s*\[(\d+),\s*(\d+)\]\)", text)
    p = re.search(r"rules\.get\('per_day',\s*(\d+)\)", text)
    return ([int(h.group(1)), int(h.group(2))] if h else None), (int(p.group(1)) if p else None)


def inside(lo, hi, hour):
    """Is `hour` in the window lo:00-hi:00 (a window may run over midnight: 22-8)."""
    return lo <= hour < hi if lo <= hi else hour >= lo or hour < hi


def hhmm(hour):
    return f'{hour}:00'


def window_now(lo, hi, hour, open_word, closed_word):
    """('open'|'closed', words for right now) for a daily window."""
    if inside(lo, hi, hour):
        return 'open', f'{open_word} now · until {hhmm(hi)}'
    return 'closed', f'{closed_word} now · again at {hhmm(lo)}'


def merge_gate(hour):
    if not os.path.exists(AUTOMERGE):  # a deployment whose repo merges nothing by itself
        return []
    text = source_text(TASK_AGENT)
    default_hours, default_cap = gate_defaults(text)
    with open(AUTOMERGE, encoding='utf-8') as f:
        rules = json.load(f)
    lo, hi = rules.get('hours') or default_hours or [9, 17]
    cap = rules.get('per_day', default_cap)
    state, now = window_now(lo, hi, hour, 'Merging', 'Not merging')
    return {'id': 'merge-gate', 'icon': '🔀', 'title': 'Agent PRs merge by themselves',
            'rule': f'Only {hhmm(lo)}–{hhmm(hi)}, every day · at most {cap} a day · '
                    'one reverted merge stops it for good',
            'state': state, 'now': now, 'source': os.path.relpath(AUTOMERGE, ROOT)}


def agent_runs(hour):
    text = source_text(TASK_AGENT)
    c = constants(TASK_AGENT)
    cap, _var = env_default(text, 'MAX_RUNS_A_DAY')
    quiet = c.get('QUIET') or (22, 8)
    retries = c.get('RETRIES_A_DAY')
    out = []
    # the window: messages go out outside QUIET (22-8), i.e. from its end to its start
    state, now = window_now(quiet[1], quiet[0], hour, 'Messages go out', 'Messages wait')
    out.append({'id': 'agent-quiet', 'icon': '🌙', 'title': 'Task agent messages',
                'rule': f'Its Telegram waits {hhmm(quiet[0])}–{hhmm(quiet[1])}; the agent may still work',
                'state': state, 'now': now, 'source': 'client/task-agent'})
    parts = []
    if cap:
        parts.append(f'at most {cap} runs a day, unless its machine sets its own cap')
    if retries:
        parts.append(f'a run that could not start is tried again at most {retries}× a day')
    if parts:
        out.append({'id': 'agent-cap', 'icon': '🧮', 'title': 'Task agent runs',
                    'rule': ' · '.join(parts)[:1].upper() + ' · '.join(parts)[1:],
                    'state': 'info', 'now': '', 'source': 'client/task-agent'})
    return out


def phone_pings(hour):
    c = constants(NOTIFY)
    lo, hi = c.get('WAKE') or (8, 22)
    state, now = window_now(lo, hi, hour, 'Digests go out', 'Digests wait')
    return {'id': 'phone', 'icon': '📱', 'title': 'Phone pings',
            'rule': f'Quiet digests only {hhmm(lo)}–{hhmm(hi)}, at most {c.get("DAY_CAP")} a day · urgent any time',
            'state': state, 'now': now, 'source': 'hub/notify.py'}


def labs(_hour):
    cap, var = env_default(source_text(LABS), 'DAY_CAP')
    cap = int(os.environ.get(var, cap)) if var else cap  # Labs runs in this process: its env is this env
    return {'id': 'labs', 'icon': '🧪', 'title': 'Labs answers',
            'rule': f'At most {cap} answers a day, then it waits for tomorrow', 'state': 'info', 'now': '',
            'source': 'hub/labs.py'}


def view(now=None):
    """Every limit, worded for right now; a file that can't be read becomes a line that says so, never a gap."""
    hour = datetime.fromtimestamp(now, ZoneInfo(TIMEZONE)).hour if now else datetime.now(ZoneInfo(TIMEZONE)).hour
    out = []
    for name, build in (('merge gate', merge_gate), ('task agent', agent_runs), ('phone pings', phone_pings),
                        ('labs', labs)):
        try:
            got = build(hour)
        except (OSError, ValueError, SyntaxError, TypeError, KeyError) as e:
            got = {'id': name.replace(' ', '-'), 'icon': '⚠️', 'title': name.capitalize(),
                   'rule': f'Its rules could not be read: {e}', 'state': 'broken', 'now': '', 'source': ''}
        out.extend(got if isinstance(got, list) else [got])
    return out
