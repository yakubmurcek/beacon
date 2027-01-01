# pyright: strict
"""The rules the background jobs obey: when each may act and how much, read live from the files the jobs read.

His rule (2026-12-13, "nothing should be hidden in background … this applies to anything, any script job like this"):
a job that only acts in some hours, or stops after a daily cap, must say so on Beacon, so a quiet night or a held merge
reads as the rule working, not as something broken. Nothing here is a copy: every number comes from the job's own
file at the moment the page asks (the repo's `.agent/automerge.json`, `client/task-agent`'s constants, `hub/notify.py`),
so changing the job changes the page.

GET /api/machines carries them as `limits`: [{"id", "icon", "title", "rule", "state": "open"|"closed"|"info"|"broken", "now",
"source"}]; the Jobs tab draws them on top. A job's own panel on
Workflows shows its hard limits too (hub/safety.py). The merge gate's switches (the kill switch, a reverted merge, the merges
of the last 24 h) live in its state on its own box: that box's collector sends them with every push
(collector/host.py `gate`), and only a report under 15 minutes old lets the card say "Merging" or "Switched off";
without one it says "inside merge hours" and that the switches are not reported. This checkout's rules file (main, as
deployed) and the built-in rule of his projects that have none (docs/automerge.starter.json) are shown; a repo of another
checkout with its own automerge.json is not.
`tests/test_limits.py` fails when a new hour comparison or daily cap appears in the hub or the task agent inside a
function or constant not listed here (COVERS); a new one inside a listed function is for the review to catch.
"""
import ast
import json
import math
import os
import re
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any, cast
from zoneinfo import ZoneInfo

from featuremap import WORKER, unit_env, units_dir
from settings import CONFIG, TIMEZONE, merge_lists

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUTOMERGE = os.path.join(ROOT, '.agent', 'automerge.json')
MERGE_DEFAULT = os.path.join(ROOT, 'docs', 'automerge.starter.json')
TASK_AGENT = os.path.join(ROOT, 'client', 'task-agent')
AGENTRUN = os.path.join(ROOT, 'client', 'agentrun.py')
NOTIFY = os.path.join(ROOT, 'hub', 'notify.py')
LABS = os.path.join(ROOT, 'hub', 'labs.py')
TRIPS = os.path.join(ROOT, 'hub', 'trips.py')
SCOUT = os.path.join(ROOT, 'jobsearch', 'scout.py')
MARKET = os.path.join(ROOT, 'jobsearch', 'market.py')
STORY = os.path.join(ROOT, 'jobsearch', 'story.py')
SALES = os.path.join(ROOT, 'hub', 'sales.py')
# The nightly paid step of the owner's search index, installed next to it on the hub's box (settings `paths.brain_embed`)
BRAIN_EMBED = os.path.expanduser(CONFIG['paths'].get('brain_embed') or '~/.gbrain/embed.py')
# The owner's Mac job that tests his plugged-in iPhone, read from the setup repo's checkout on the hub's box: the repo
# that holds the workflow registry (settings `workflows.registry`), unless settings `paths.iphone_watch` names the file
SETUP_REPO = os.path.dirname(os.path.dirname(os.path.expanduser(CONFIG.get('workflows', {}).get('registry') or '')))
IPHONE_WATCH = os.path.expanduser(CONFIG['paths'].get('iphone_watch')
                                  or os.path.join(SETUP_REPO, 'hosts', 'mac', 'files', 'iphone-watch.py'))

Limit = dict[str, str]
Ctx = dict[str, Any]
NO_CAP = 10000  # a day's cap this high is no cap: say so
GATE_FRESH = 15 * 60  # the gate's box reports every minute: older than this, its switches are not known now

# The names (functions or constants) whose hour windows and daily caps this module shows; the test reads it.
COVERS: dict[str, set[str]] = {
    'task-agent': {'merge_hours', 'automerge_repo', 'merge_round', 'quiet_now', 'QUIET', 'MAX_RUNS_A_DAY',
                   'working_days_since',
                   'RETRIES_A_DAY', 'DAILY_USD', 'MOVES_DAILY_USD', 'weekly'},
    'narrate.py': {'DAILY_CALLS'}, 'studio.py': {'DAILY_CALLS'}, 'titles.py': {'DAILY_CALLS'},
    'endings.py': {'REWORD_DAILY'}, 'cardrules.py': {'DAILY'},
    'notify.py': {'awake', 'WAKE', 'DAY_CAP'},
    'labs.py': {'DAY_CAP'}, 'story.py': {'DAILY_CALLS'}, 'sales.py': {'friday_notice'},
    'trips.py': {'DAILY', 'worth', 'there'},  # worth, there: the hour a train leaves or arrives, not when a job may act
    'scout.py': {'MAX_BATCHES', 'BATCH', 'BUDGET', 'LINKEDIN_ADS', 'LINKEDIN_GAP'},
    'market.py': {'missing'},
}


def constants(path: str) -> dict[str, Any]:
    """{NAME: value} for the plain literal assignments at the top of a Python file (no import, so no side effects)."""
    with open(path, encoding='utf-8') as f:
        tree = ast.parse(f.read(), path)
    out: dict[str, Any] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                out[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                continue
    return out


def source_text(path: str) -> str:
    with open(path, encoding='utf-8') as f:
        return f.read()


def env_default(text: str, name: str) -> tuple[int | float | None, str | None]:
    """The default of `NAME = int(os.environ.get('VAR', 'N'))` (or float): (N, VAR), or (None, None)."""
    m = re.search(rf"^{name}\s*=\s*(?:int|float)\(os\.environ\.get\('(\w+)',\s*'([\d.]+)'\)\)", text, re.M)
    return (float(m.group(2)) if '.' in m.group(2) else int(m.group(2)), m.group(1)) if m else (None, None)


def hub_cap(path: str, name: str) -> int:
    """A daily cap of a module the hub itself runs: its env is this process's env, so the value is the live one."""
    text = source_text(path)
    cap, var = env_default(text, name)
    if var:
        return int(os.environ.get(var, str(cap)))
    return int(need(constants(path).get(name), name))


def gate_defaults(text: str) -> tuple[list[int] | None, int | None]:
    """What the merge gate assumes when a rules file leaves `hours` or `per_day` out (client/task-agent)."""
    h = re.search(r"rules\.get\('hours',\s*\[(\d+),\s*(\d+)\]\)", text)
    p = re.search(r"rules\.get\('per_day',\s*(\d+)\)", text)
    return ([int(h.group(1)), int(h.group(2))] if h else None), (int(p.group(1)) if p else None)


def need(value: Any, what: str) -> Any:
    """A number the page must show: one the file no longer gives is a broken line, never 'at most None'."""
    if value is None:
        raise ValueError(f'{what} not found')
    return value


def hhmm(hour: int | str) -> str:
    return f'{hour}:00'


# Each window is tested exactly as its job tests it, so the card can't disagree with the job:
def merge_open(lo: int, hi: int, hour: int) -> bool:
    """client/task-agent merge_hours: `lo <= hour < hi` (no wrap past midnight)."""
    return lo <= hour < hi


def agent_quiet(q: tuple[int, int], hour: int) -> bool:
    """client/task-agent quiet_now: `hour >= QUIET[0] or hour < QUIET[1]`."""
    return hour >= q[0] or hour < q[1]


def notify_awake(w: tuple[int, int], hour: int) -> bool:
    """hub/notify.py awake: `WAKE[0] <= hour < WAKE[1]`."""
    return w[0] <= hour < w[1]


def now_words(is_open: bool, open_word: str, closed_word: str, until: int, again: int) -> tuple[str, str]:
    if is_open:
        return 'open', f'{open_word} · until {hhmm(until)}'
    return 'closed', f'{closed_word} · again at {hhmm(again)}'


def gate_now(inside: bool, lo: int, hi: int, cap: int, repo: str, ctx: Ctx) -> tuple[str, str]:
    """('open'|'closed'|'broken', words for right now): the hours, and the switches its box reported (the kill switch,
    a reverted merge, the day's cap). Without a fresh report only the hours are known: "inside merge hours", never
    "merging"."""
    gate = ctx.get('gate')
    fresh = isinstance(gate, dict) and ctx.get('gate_seen') and ctx['now'] - ctx['gate_seen'] < GATE_FRESH
    if not fresh:
        state, words = now_words(inside, 'Inside merge hours', 'Outside merge hours', hi, lo)
        return state, words + ' · its switches not reported'
    g = cast(dict[str, Any], gate)
    repos = cast(dict[str, Any], g.get('repos') or {})
    mine = cast(dict[str, Any], repos.get(repo) or {})
    breaker = str(mine.get('breaker') or g.get('every') or '')
    if g.get('stopped'):
        return 'broken', 'Switched off · nothing merges until it is started again'
    if breaker:
        return 'broken', 'Stopped for good: one of its merges was reverted'
    done = int(mine.get('merged_24h') or 0)
    if done >= cap:
        return 'closed', f'Done for now: {done} of {cap} in 24 h'
    if not inside:
        return 'closed', f'Outside merge hours · again at {hhmm(lo)}'
    return 'open', f'Merging · until {hhmm(hi)} · {done} of {cap} in 24 h'


def merge_default(hour: int, ctx: Ctx) -> list[Limit]:
    """The gate's built-in rule (client/task-agent `default_repos`): which of his projects it covers and when. No line
    where the settings list no project: it is off there."""
    own, clients = merge_lists()
    own = [n for n in own if n not in clients]
    if not own:
        return []
    with open(MERGE_DEFAULT, encoding='utf-8') as f:
        rules = cast(dict[str, Any], json.load(f))
    lo, hi = need(rules.get('hours'), 'merge hours')
    state, now = now_words(merge_open(lo, hi, hour), 'Inside merge hours', 'Outside merge hours', hi, lo)
    gate = ctx.get('gate')
    if isinstance(gate, dict) and cast(dict[str, Any], gate).get('stopped'):
        state, now = 'broken', 'Switched off · nothing merges until it is started again'
    many = f"{len(own)} project{'' if len(own) == 1 else 's'} listed as yours, each unless it has its own rules"
    return [{'id': 'merge-default', 'icon': '🧩', 'title': 'Your other projects',
            'rule': f"Merges {hhmm(lo)} to {hhmm(hi)}, every day · {many} · at most {need(rules.get('per_day'), 'merges a day')} "
                    'a day in each · only when its tests ran green · money, messages to people, sign-in, deleting and '
                    f"access wait for you · so do client sites ({len(clients)}) and any project not listed",
            'state': state, 'now': now, 'source': os.path.relpath(MERGE_DEFAULT, ROOT)}]


def merge_gate(hour: int, ctx: Ctx) -> list[Limit]:
    if not os.path.exists(AUTOMERGE):  # a deployment whose repo merges nothing by itself
        return []
    default_hours, default_cap = gate_defaults(source_text(TASK_AGENT))
    with open(AUTOMERGE, encoding='utf-8') as f:
        rules = json.load(f)
    if not isinstance(rules, dict):
        raise ValueError('the rules file is not an object')
    rules = cast(dict[str, Any], rules)
    lo, hi = need(rules.get('hours') or default_hours, 'merge hours')
    cap = need(rules.get('per_day', default_cap), 'merges a day')
    state, now = gate_now(merge_open(lo, hi, hour), lo, hi, cap, str(rules.get('repo') or ''), ctx)
    deps = rules.get('dependabot')
    deps = ('Dependabot patch updates merge too, minors and majors wait for you'
            if isinstance(deps, dict) and cast(dict[str, Any], deps).get('merge') == 'patch'
            else 'Dependabot updates wait for you')
    return [{'id': 'merge-gate', 'icon': '🔀', 'title': 'Agent PRs merge by themselves',
            'rule': f'Only {hhmm(lo)} to {hhmm(hi)}, every day · at most {cap} a day · '
                    f'one reverted merge stops it for good · nothing merges while main is red · {deps} · '
                    'a green PR left open over '
                    f"{need(constants(TASK_AGENT).get('STUCK_DAYS'), 'stuck days')} working day shows as stuck",
            'state': state, 'now': now, 'source': os.path.relpath(AUTOMERGE, ROOT)}]


def day_words(runs: float, usd: float) -> str:
    """A day's caps in words; one set so high that it is none is said to be none."""
    many = '' if runs >= NO_CAP else f'at most {runs:g} runs in 24 h'
    much = '' if usd >= NO_CAP else f'stops for the day past {usd:g} USD of work at API prices'
    if not many and not much:
        return 'no daily limit on runs or work'
    return f"{many or 'no limit on runs'} · {much or 'no limit on work'}"


def agent_units() -> list[dict[str, str]]:
    """The settings of the general agent's units (not the one for tapped moves), from the setup repo's `apps/task-agent`."""
    return [e for name, e in unit_env(units_dir()).items() if WORKER.match(name) and e.get('TASK_AGENT_TAPPED') != '1']


def tries(text: str) -> list[int]:
    """The pauses, in minutes, before the task agent tries a failed run again (its `AGAIN`); one failure more is his."""
    m = re.search(r'^AGAIN = \(([\d *,]+)\)$', text, re.M)
    if not m or 'if failed > len(AGAIN)' not in text:
        raise ValueError('the pauses after a failed run not found')
    return [math.prod(int(n) for n in part.split('*')) // 60 for part in m.group(1).split(',') if part.strip()]


def finish_only() -> bool:
    """The agent's unit lets only tasks whose own PR is open start (client/task-agent FINISH_ONLY)."""
    return any(e.get('TASK_AGENT_FINISH_ONLY') == '1' for e in agent_units())


MOVE = re.compile(r'^Beacon move: \S+$', re.M)  # a move he tapped (client/task-agent TAPPED)


def held_tasks(rows: list[Any], own_pr: list[int] | None) -> set[int] | None:
    """Of these tasks handed to the agent (id, body), the ones it leaves on purpose while it only finishes open PRs: no PR of
    their own is open (`own_pr`, hub/loose.py), and he did not tap them. Nobody while that switch is off; None = not known,
    GitHub is unread."""
    asked = {int(r['id']) for r in rows if not MOVE.search(str(r['body'] or ''))} if finish_only() else set[int]()
    if asked and own_pr is None:
        return None
    return asked - set(own_pr or [])


def worker_caps(text: str) -> str:
    """The agent's caps as its unit sets them (what systemd runs), else the code's defaults. No unit to read here: the
    defaults, and that the machine's own are not known. Units that differ: the highest, the one that still runs when the
    others have stopped."""
    runs, usd, week = (float(need(env_default(text, name)[0], what)) for name, what in (
        ('MAX_RUNS_A_DAY', 'runs a day'), ('DAILY_USD', 'work a day'), ('WEEK_PCT', 'share of the week')))
    units = agent_units()
    if not units:
        return f'Its caps are not known here · without its own: {day_words(runs, usd)}'
    words = day_words(max(float(e.get('TASK_AGENT_MAX_RUNS') or runs) for e in units),
                      max(float(e.get('TASK_AGENT_DAILY_USD') or usd) for e in units))
    pct = max(float(e.get('TASK_AGENT_WEEK_PCT') or week) for e in units)
    whose = '' if words.startswith('no daily') else ', all runs together'
    return (f'{words[0].upper()}{words[1:]}{whose} · stops when '
            f"{'the' if pct >= 100 else f'{pct:g} % of the'} week's plan is used up")


def at_once(text: str) -> str:
    """How many runs go side by side: as many as the day's money (client/task-agent `room`) and the box's free memory
    (`admit`) have room for."""
    def gb(name: str, var: str, what: str) -> str:
        default = need(env_default(text, name)[0], what)
        return f"{max([float(e[var]) for e in agent_units() if e.get(var)] or [float(default)]) / 1024:.1f} GB"
    share, kept = gb('RUN_MB', 'TASK_AGENT_RUN_MB', 'memory a run'), gb('RESERVE_MB', 'TASK_AGENT_RESERVE_MB', 'memory kept')
    ceiling = re.search(r"'TASK_AGENT_RUN_USD', '(\d+)'", source_text(AGENTRUN))
    usd = max([float(e['TASK_AGENT_RUN_USD']) for e in agent_units() if e.get('TASK_AGENT_RUN_USD')]
              or [float(need(ceiling and ceiling.group(1), 'work a run'))])
    return (f"as many at once as fit in the day's money (each sets aside the {usd:g} USD it may spend) and in free memory: each "
            f'sets aside what runs on its product took ({share} until known), {kept} always stays free')


def tapped_moves(text: str) -> list[Limit]:
    """The instance that works only the moves he tapped: its own count and its own money, from its unit."""
    env = next((e for e in unit_env(units_dir()).values() if e.get('TASK_AGENT_TAPPED') == '1'), None)
    if env is None:
        return []
    runs = float(env.get('TASK_AGENT_MAX_RUNS') or need(env_default(text, 'MAX_RUNS_A_DAY')[0], 'runs a day'))
    usd = float(env.get('TASK_AGENT_DAILY_USD') or need(constants(TASK_AGENT).get('MOVES_DAILY_USD'), 'work a day'))
    words = day_words(runs, usd)
    return [{'id': 'agent-moves', 'icon': '👆', 'title': 'Moves you tapped', 'rule': f'{words[0].upper()}{words[1:]}',
             'state': 'info', 'now': '', 'source': 'client/task-agent'}]


def agent_runs(hour: int, _ctx: Ctx) -> list[Limit]:
    text = source_text(TASK_AGENT)
    c = constants(TASK_AGENT)
    quiet = need(c.get('QUIET'), 'quiet hours')
    retries = need(c.get('RETRIES_A_DAY'), 'retries a day')
    week = re.search(r'weekday\(\) != (\d) or now\.hour < (\d+)', text)
    state, now = now_words(not agent_quiet(quiet, hour), 'Messages go out', 'Messages wait', quiet[0], quiet[1])
    only = 'Only finishes open PRs, new tasks wait · ' if finish_only() else ''
    days = ('Mondays', 'Tuesdays', 'Wednesdays', 'Thursdays', 'Fridays', 'Saturdays', 'Sundays')
    return [{'id': 'agent-quiet', 'icon': '🌙', 'title': 'Task agent messages',
             'rule': f'Its phone messages wait {hhmm(quiet[0])} to {hhmm(quiet[1])}; the agent may still work',
             'state': state, 'now': now, 'source': 'client/task-agent'},
            {'id': 'agent-cap', 'icon': '🧮', 'title': 'Task agent runs',
             'rule': f'{only}{worker_caps(text)} · {at_once(text)} · a run that could not start is tried again '
                     f'at most {retries} times in 24 h',
             'state': 'info', 'now': (f'Weekly scorecard: {days[int(week.group(1))]} from {hhmm(week.group(2))}'
                                      if week else ''), 'source': 'client/task-agent'}, *tapped_moves(text)]


def phone_pings(hour: int, _ctx: Ctx) -> list[Limit]:
    c = constants(NOTIFY)
    lo, hi = need(c.get('WAKE'), 'digest hours')
    state, now = now_words(notify_awake((lo, hi), hour), 'Pings go out', 'Pings wait', hi, lo)
    return [{'id': 'phone', 'icon': '📱', 'title': 'Phone pings',
            'rule': f'Only {hhmm(lo)} to {hhmm(hi)}, urgent ones too · digests at most {need(c.get("DAY_CAP"), "pushes a day")} '
                    'a day',
            'state': state, 'now': now, 'source': 'hub/notify.py'}]


def labs(_hour: int, _ctx: Ctx) -> list[Limit]:
    cap = hub_cap(LABS, 'DAY_CAP')  # Labs runs in this process: its env is this env
    return [{'id': 'labs', 'icon': '🧪', 'title': 'Labs answers',
            'rule': f'At most {need(cap, "answers a day")} answers a day, then it waits for tomorrow', 'state': 'info',
            'now': '', 'source': 'hub/labs.py'}]


def model_calls(_hour: int, _ctx: Ctx) -> list[Limit]:
    """The hub's own model helpers, each with a daily cap; past it the plain version stays (no model words)."""
    hub = os.path.join(ROOT, 'hub')
    parts = [f'Live narration {hub_cap(os.path.join(hub, "narrate.py"), "DAILY_CALLS")}',
             f'team view {hub_cap(os.path.join(hub, "studio.py"), "DAILY_CALLS")}',
             f'session names {hub_cap(os.path.join(hub, "titles.py"), "DAILY_CALLS")}',
             f'decision cards from replies {hub_cap(os.path.join(hub, "endings.py"), "REWORD_DAILY")}',
             f'lessons from 👎 {hub_cap(os.path.join(hub, "cardrules.py"), "DAILY")}',
             f'job-search mail stories {hub_cap(STORY, "DAILY_CALLS")}']
    return [{'id': 'model-calls', 'icon': '🤖', 'title': 'Model calls a day',
            'rule': ' · '.join(parts) + ' · past a cap the plain version stays', 'state': 'info', 'now': '',
            'source': 'hub/narrate.py, studio.py, titles.py, endings.py, cardrules.py, jobsearch/story.py'}]


def event_rides(_hour: int, _ctx: Ctx) -> list[Limit]:
    """Rides on the Events page (hub/trips.py): asked while he looks at a trip, never by a timer."""
    return [{'id': 'event-rides', 'icon': '🚆', 'title': 'Event rides',
             'rule': f'At most {hub_cap(TRIPS, "DAILY")} questions a day to the carriers, only while a trip is open on Events',
             'state': 'info', 'now': '', 'source': 'hub/trips.py'}]


def job_scout(_hour: int, _ctx: Ctx) -> list[Limit]:
    """The nightly job scout (jobsearch/scout.py): how much it may rate and read in one night."""
    text, c = source_text(SCOUT), constants(SCOUT)
    ads, _var = env_default(text, 'LINKEDIN_ADS')
    gap, _var = env_default(text, 'LINKEDIN_GAP')
    runs, batch = need(c.get('MAX_BATCHES'), 'model runs a night'), need(c.get('BATCH'), 'openings a run')
    hours = need(c.get('BUDGET'), 'hours a night') / 3600
    return [{'id': 'job-scout', 'icon': '💼', 'title': 'Job scout',
             'rule': f'At most {runs} model runs a night, {batch} openings each (the rest wait for the next night) · '
                     f'reads at most {need(ads, "LinkedIn ads")} LinkedIn ads, '
                     f'one call every {need(gap, "LinkedIn gap") // 60} min · '
                     f'stops after {hours:g} h',
             'state': 'info', 'now': '', 'source': 'jobsearch/scout.py'}]


def job_market(_hour: int, _ctx: Ctx) -> list[Limit]:
    """The nightly market archive (jobsearch/market.py): from which hour a missing file is an alarm."""
    c = constants(MARKET)
    return [{'id': 'job-market', 'icon': '📈', 'title': 'Job market archive',
             'rule': f"Alarms when the night's vacancy file is not here by {hhmm(need(c.get('PUBLISHED'), 'the hour'))} · "
                     f'or when no change file came for over {need(c.get("GAP"), "days")} days',
             'state': 'info', 'now': '', 'source': 'jobsearch/market.py'}]


def brain_embed(_hour: int, _ctx: Ctx) -> list[Limit]:
    """The nightly job that pays for search by meaning: its cap a run, from the script the box runs."""
    if not os.path.exists(BRAIN_EMBED):  # a deployment without that index
        return []
    cap = need(constants(BRAIN_EMBED).get('DAILY_TOKENS'), 'tokens a night')
    return [{'id': 'brain-embed', 'icon': '🧠', 'title': 'Brain search by meaning',
             'rule': f'Once a night, at most {cap / 1e6:g} million tokens of new text (the rest waits for the next night) · '
                     'an empty OpenAI credit pauses it, search by words keeps working',
             'state': 'info', 'now': '', 'source': os.path.basename(BRAIN_EMBED)}]


def iphone_watch(hour: int, _ctx: Ctx) -> list[Limit]:
    """The Mac job that starts waiting phone tests when his iPhone is plugged in: its hours and caps a run."""
    if not os.path.exists(IPHONE_WATCH):  # a deployment without that job
        return []
    c = constants(IPHONE_WATCH)
    lo, hi = need(c.get('HOURS'), 'hours')
    state, now = now_words(merge_open(lo, hi, hour), 'A plug-in may start a test', 'A plug-in waits', hi, lo)
    return [{'id': 'iphone-watch', 'icon': '🔌', 'title': 'iPhone plugged in: test',
             'rule': f'Only {hhmm(lo)} to {hhmm(hi)}, only when a task tagged {need(c.get("TAG"), "tag")} waits · one run per '
                     f'connection, {need(c.get("GAP_H"), "hours apart")} h apart · each at most '
                     f'{need(c.get("MAX_MIN"), "minutes a run")} min and {need(c.get("MAX_USD"), "work a run")} USD of work '
                     'at API prices',
             'state': state, 'now': now, 'source': os.path.basename(IPHONE_WATCH)}]


def sales_notice(_hour: int, _ctx: Ctx) -> list[Limit]:
    """The sales scoreboard's weekly notice (hub/sales.py friday_notice)."""
    hour = need(constants(SALES).get('FRIDAY_HOUR'), 'the notice hour')
    return [{'id': 'sales-week', 'icon': '📊', 'title': 'Sales week notice',
             'rule': f'Once a week, from Friday {hhmm(hour)} to Sunday, in the next digest', 'state': 'info',
             'now': '', 'source': 'hub/sales.py'}]


Builder = Callable[[int, Ctx], list[Limit]]
BUILDERS: tuple[tuple[str, str, Builder], ...] = (
    ('merge-gate', 'Merge gate', merge_gate), ('merge-default', 'Merge rule', merge_default),
    ('task-agent', 'Task agent', agent_runs),
    ('phone', 'Phone pings', phone_pings), ('labs', 'Labs answers', labs),
    ('model-calls', 'Model calls a day', model_calls), ('job-scout', 'Job scout', job_scout),
    ('job-market', 'Job market archive', job_market),
    ('sales-week', 'Sales week notice', sales_notice),
    ('event-rides', 'Event rides', event_rides),
    ('brain-embed', 'Brain search by meaning', brain_embed),
    ('iphone-watch', 'iPhone plugged in: test', iphone_watch))


def view(now: float | None = None, gate: dict[str, Any] | None = None, gate_seen: float | None = None) -> list[Limit]:
    """Every limit, worded for right now; a file that can't be read becomes a line that says so, never a gap.
    gate: the merge gate's switches as its box last reported them (collector/host.py gate), at gate_seen."""
    t = now or time.time()
    hour = datetime.fromtimestamp(t, ZoneInfo(TIMEZONE)).hour
    ctx: Ctx = {'now': t, 'gate': gate, 'gate_seen': gate_seen}
    out: list[Limit] = []
    for lid, title, build in BUILDERS:
        try:
            got = build(hour, ctx)
        except Exception as e:  # any odd file is one broken line, never a broken Machines page
            got = [{'id': lid, 'icon': '⚠️', 'title': title, 'rule': f'Its rules could not be read: {e}',
                   'state': 'broken', 'now': '', 'source': ''}]
        out.extend(got)
    return out
