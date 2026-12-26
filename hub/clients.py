# pyright: strict
"""Client apps at http://beacon/clients: is each app a client pays for up, which part broke, and what ran in it.

Settings `clients` name each app: {"<id>": {name, what, url, project, pipeline, machine, status: [command], runs: [command]}}.
Nothing is measured here; three sources are joined, each owned elsewhere:

  pipeline  the diagram: a [[pipeline]] in the owner's workflow registry (hub/flows.py), each step with its job's state
  status    the app's own watch, a command printing JSON:
            {at, since, checks: {<part>: {ok, confirmed, unread, value, note}}, outages: [{start, end, part, note}],
             gaps: [{start, end}]}; unread = this run could not tell, gaps = nobody watched: neither ever counts as up
            A step whose registry entry has `part = "<part>"` takes that check's verdict on top of its job's.
            Parts `site` and `app` are what the client needs: either one down = the app is down. Any other = needs a look.
  runs      the app's own run log, a command printing JSON:
            {total, rules: {active, total}, runs: [{id, at, file, items, findings, suspected, unverifiable, ms, state, error,
             archived}]}
            newest first; state = ok | failed | empty | running | cut. Steps with part `runs` take the last run's outcome,
            part `data` says whether the app's data could be read at all. A last run that failed, or a log that cannot
            be read, needs a look.

A watch that went quiet (older than STALE_SEC) or cannot be read makes the app "not checked", never green.

GET /api/clients: his login or the token only: file names say which jobs a client works on.
"""
import json
import logging
import subprocess
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Any, cast
from zoneinfo import ZoneInfo

from settings import CONFIG, TIMEZONE
from swr import SWR

log = logging.getLogger('beacon.clients')

Obj = dict[str, Any]
Reader = Callable[[list[str]], Obj]

TIMEOUT = 15
STALE_SEC = 20 * 60        # the watch runs every 5 minutes: silent this long = nobody is watching
HOUR = 3600
DAYS = 30
VITAL = ('site', 'app')    # what the client needs to work at all
RUN_STATES = ('ok', 'failed', 'empty', 'running', 'cut')
RUNS_MAX = 500
UNSET = 'not set up'       # no command in the settings: said as such, never an alarm
RUN_KEYS = ('id', 'file', 'items', 'findings', 'suspected', 'unverifiable', 'ms', 'error', 'archived')


def as_dict(v: object) -> Obj:
    return cast('Obj', v) if isinstance(v, dict) else {}


def as_list(v: object) -> list[Any]:
    return cast('list[Any]', v) if isinstance(v, list) else []


def configured() -> dict[str, Obj]:
    return {k: as_dict(v) for k, v in as_dict(CONFIG.get('clients')).items() if not k.startswith('_') and as_dict(v)}


def read(cmd: list[str]) -> Obj:
    """The JSON object a command prints, or {'error': why} in words for the page; the detail goes to the log."""
    try:
        out: object = json.loads(subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT, check=True).stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        log.warning('client command failed: %s: %s', ' '.join(cmd), e)
        return {'error': 'no answer'}
    return as_dict(out) or {'error': 'an odd answer'}


# ------------------------------------------------------------ the watch: up or down, since when

def outages_of(status: Obj) -> list[Obj]:
    """Every outage, newest first; the open ones have no end."""
    rows = [as_dict(o) for o in as_list(status.get('outages'))]
    out = [{'start': float(o['start']), 'end': float(o['end']) if o.get('end') else None, 'part': str(o.get('part') or ''),
            'note': str(o.get('note') or '')} for o in rows if isinstance(o.get('start'), (int, float))]
    return sorted(out, key=lambda o: cast('float', o['start']), reverse=True)


def down_seconds(outages: list[Obj], lo: float, hi: float) -> float:
    """Seconds in [lo, hi] when a vital part was down; two parts down at once count once."""
    spans = sorted((max(lo, o['start']), min(hi, o['end'] or hi)) for o in outages if o['part'] in VITAL)
    total, reach = 0.0, lo
    for a, b in spans:
        if b > max(a, reach):
            total += b - max(a, reach)
            reach = b
    return total


def watched(status: Obj, lo: float, hi: float) -> list[tuple[float, float]]:
    """The stretches of [lo, hi] when the watch was running: after it started, up to its last check, minus its gaps."""
    lo, hi = max(lo, float(status.get('since') or hi)), min(hi, float(status.get('at') or lo))
    out: list[tuple[float, float]] = []
    for g in sorted((as_dict(g) for g in as_list(status.get('gaps'))), key=lambda g: float(g.get('start') or 0)):
        a, b = float(g.get('start') or 0), float(g.get('end') or 0)
        if b > lo and a < hi:
            out.append((lo, a))
            lo = max(lo, b)
    return [(a, b) for a, b in [*out, (lo, hi)] if b > a]


def day_state(outages: list[Obj], spans: list[tuple[float, float]], length: float, whole: bool) -> str:
    """down | ok | unwatched. A day with over an hour nobody watched is never "ok" (whole = it should have been watched)."""
    if any(down_seconds(outages, a, b) for a, b in spans):
        return 'down'
    seen = sum(b - a for a, b in spans)
    return 'ok' if seen and not (whole and length - seen > HOUR) else 'unwatched'


def uptime(status: Obj, outages: list[Obj], now: float) -> Obj:
    """{'pct', 'days': [{start, state: ok|down|unwatched}]} for the last 30 calendar days, only over the time it was watched."""
    midnight = datetime.fromtimestamp(now, ZoneInfo(TIMEZONE)).replace(hour=0, minute=0, second=0, microsecond=0)
    starts = [(midnight - timedelta(days=i)).timestamp() for i in range(DAYS - 1, -1, -1)]
    spans = watched(status, starts[0], now)
    seen = sum(b - a for a, b in spans)
    down = sum(down_seconds(outages, a, b) for a, b in spans)
    days: list[Obj] = []
    for a, b in pairwise([*starts, now]):
        lo, hi = max(a, float(status.get('since') or now)), min(b, float(status.get('at') or a))
        days.append({'start': a, 'state': day_state(outages, watched(status, a, b), hi - lo, hi > lo)})
    return {'pct': round(100 * (1 - down / seen), 2) if seen else None, 'days': days}


# ------------------------------------------------------------ the run log

def epoch(v: object) -> float | None:
    try:
        d = datetime.fromisoformat(str(v))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=UTC)).timestamp()


def runs_of(raw: Obj) -> Obj:
    """The run log as the page draws it, or {'error'}."""
    if raw.get('error'):
        return {'error': str(raw['error'])}
    rows: list[Obj] = []
    for r in map(as_dict, as_list(raw.get('runs'))[:RUNS_MAX]):
        at = epoch(r.get('at'))
        if at is None:
            continue
        state = str(r.get('state'))
        rows.append({**{k: r.get(k) for k in RUN_KEYS}, 'at': at, 'state': state if state in RUN_STATES else 'failed'})
    rules = as_dict(raw.get('rules'))
    return {'total': int(raw.get('total') or len(rows)), 'rules': {'active': rules.get('active'), 'total': rules.get('total')},
            'list': rows}


# ------------------------------------------------------------ one app, all sources joined

def check_state(step: Obj, checks: Obj, fresh: bool, runs: Obj) -> Obj:
    """One diagram step with its part's verdict on top of its job's state. A broken job stays broken; a fine job never
    hides a failed check; a part nobody checked lately is 'unwatched'."""
    part = step.get('part')
    if not part:
        return step
    if part == 'data':
        state = 'ok' if not runs.get('error') else 'unwatched' if runs['error'] == UNSET else 'warn'
        return dict(step, state=state, why='its data could not be read' if state == 'warn' else None)
    if part == 'runs':
        rows = as_list(runs.get('list'))
        state = 'unwatched' if not rows else 'ok' if rows[0]['state'] in ('ok', 'empty', 'running') else 'warn'
        return dict(step, state=state, last_run=rows[0]['at'] if rows else None)
    if step.get('state') == 'bad':
        return step
    check = as_dict(checks.get(part))
    if not fresh or not check or check.get('unread'):
        why = str(check.get('note') or '') if fresh and check else 'not checked lately'
        return dict(step, state='unwatched', why=why)
    if check.get('ok'):
        return dict(step, state='ok')
    # one bad answer is no outage yet: the watch looks again before it calls it one
    return dict(step, state='bad' if check.get('confirmed') else 'warn', why=str(check.get('note') or ''))


def verdict(checks: Obj, steps: list[Obj], fresh: bool, runs: Obj) -> str:
    """down | attention | up | unknown."""
    if not fresh or not any(p in checks for p in VITAL):
        return 'unknown'
    failed = {p for p, c in checks.items() if not as_dict(c).get('ok') and as_dict(c).get('confirmed')}
    if failed & set(VITAL) or any(s.get('part') in VITAL and s.get('state') == 'bad' for s in steps):
        return 'down'
    rows = as_list(runs.get('list'))
    log_bad = runs.get('error', UNSET) != UNSET or (bool(rows) and rows[0]['state'] in ('failed', 'cut'))
    return 'attention' if failed or log_bad or any(s.get('state') == 'bad' for s in steps) else 'up'


def check_row(part: str, c: Obj) -> Obj:
    return {'part': part, 'ok': bool(c.get('ok')), 'confirmed': bool(c.get('confirmed')),
            'unread': bool(c.get('unread')),
            'value': str(c.get('value') or ''), 'note': str(c.get('note') or '')}


def join(key: str, cfg: Obj, flows: Obj, status: Obj, raw_runs: Obj, now: float) -> Obj:
    pipe = as_dict(next((p for p in as_list(flows.get('pipelines')) if as_dict(p).get('name') == cfg.get('pipeline')), None))
    checks = as_dict(status.get('checks'))
    at = float(status.get('at') or 0)
    fresh = at > 0 and now - at < STALE_SEC
    runs = runs_of(raw_runs)
    outages = outages_of(status)
    steps = [check_state(as_dict(s), checks, fresh, runs) for s in as_list(pipe.get('steps'))]
    return {'id': key, 'name': str(cfg.get('name') or key), 'what': str(cfg.get('what') or ''), 'url': cfg.get('url'),
            'project': cfg.get('project'), 'machine': cfg.get('machine'), 'pipeline': cfg.get('pipeline'),
            'why': pipe.get('why'),
            'state': verdict(checks, steps, fresh, runs), 'checked_at': at or None, 'since': status.get('since'),
            'steps': steps, 'checks': [check_row(p, as_dict(c)) for p, c in checks.items()],
            'outages': outages, 'uptime': uptime(status, outages, now), 'runs': runs}


class Clients:
    def __init__(self, flows: Callable[[], Obj], run: Reader = read) -> None:
        self.flows, self.run = flows, run
        self.cache: Any = SWR()

    def _output(self, cfg: Obj, field: str) -> Obj:
        cmd = [str(x) for x in as_list(cfg.get(field))]
        return self.run(cmd) if cmd else {'error': UNSET}

    def _build(self) -> Obj:
        now = time.time()
        flows = self.flows()
        apps = [join(k, c, flows, self._output(c, 'status'), self._output(c, 'runs'), now) for k, c in configured().items()]
        return {'now': now, 'clients': apps}

    def view(self) -> Obj:
        """GET /api/clients. Served from the last read, rebuilt behind it; only a first or long-idle visit waits."""
        return cast('Obj', self.cache.get('view', self._build, fresh=20, stale=120))

    def labs(self) -> Obj:
        """The Labs source: one row per app. Counts only, a client's file names never reach a model."""
        words = {'up': ('good', 'up'), 'down': ('bad', 'DOWN'), 'attention': ('warn', 'works, one part needs a look'),
                 'unknown': ('warn', 'not checked lately')}
        items: list[Obj] = []
        for c in self.view()['clients']:
            tone, word = words[c['state']]
            rows = as_list(c['runs'].get('list'))
            last = datetime.fromtimestamp(rows[0]['at'], ZoneInfo(TIMEZONE)).date().isoformat() if rows else 'never'
            pct = c['uptime']['pct']
            up = '?' if pct is None else pct
            items.append({'title': c['name'], 'tone': tone, 'href': '/clients',
                          'sub': f"{word} · {up} % up in 30 days · {c['runs'].get('total', '?')} uses, last {last}"})
        return {'kind': 'items', 'count': len(items), 'items': items}
