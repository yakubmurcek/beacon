# pyright: strict
"""The Beacon map (task 2497, a Labs experiment at http://beacon/map): everything Beacon does, whether it works, what
watches it and whether its owner uses it.

His ask (2026-12-14): "Beacon displays what Beacon does" - a feature is built, then forgotten, and found stuck or
stale by chance weeks later. One source for him and the agents: `web/features.json` lists each outcome (layer 1) and
only points at the other layers, never copies them: page parts in `web/ux-map.json` (where it shows, and his taps,
hub/ux.py), files in this repo, and background jobs as the machines report them (hub/machines.py).

Everything a card shows is read when the page asks:
- each feature: the state of its jobs (ok / failing / not seen), and the last time he saw or tapped one of its parts;
- the task agent, drawn as a flow: worker jobs and their state, the router's model, the worker model (pinned in
  `client/task-agent` or not), the run caps the worker units really run with (the owner's setup repo,
  `apps/task-agent/*.service`, next to the workflow registry; a unit's Environment beats the code's default), the queue,
  the tasks stuck in doing, and the open PRs with and without a merge path (hub/loose.py).
"""
import json
import os
import re
import time
from collections.abc import Callable
from typing import Any, cast

from flows import settings as workflow_settings
from tasks import HOLD_TAG

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FEATURES = os.path.join(ROOT, 'web', 'features.json')
TASK_AGENT = os.path.join(ROOT, 'client', 'task-agent')
STUCK_HOURS = 48  # hub/loose.py STALL_HOURS: the same line Team draws
WORKER = re.compile(r'^task-agent(-\d+)?$')  # the shard workers; task-agent-moves works page taps, drawn apart
Obj = dict[str, Any]


def load(path: str = FEATURES) -> Obj:
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def code_default(text: str, name: str) -> str | None:
    """`NAME = os.environ.get('TASK_AGENT_X', 'value')` or `int(os.environ.get(..., str(80 * 60)))` -> the default."""
    m = re.search(rf"^{name}\s*=\s*(?:int\()?os\.environ\.get\('(\w+)',\s*(?:str\()?([^)\n]+?)\)*\s*(?:#.*)?$", text, re.M)
    if not m:
        return None
    raw = m.group(2).strip().strip("'\"")
    if re.fullmatch(r'\d+(\s*\*\s*\d+)*', raw):
        n = 1
        for part in raw.split('*'):
            n *= int(part)
        return str(n)
    return raw


def env_name(text: str, name: str) -> str | None:
    m = re.search(rf"^{name}\s*=.*?os\.environ\.get\('(\w+)'", text, re.M)
    return m.group(1) if m else None


def worker_model(text: str) -> str | None:
    """The model a worker run is started with, when the code pins one (router and health pings aside)."""
    for m in re.finditer(r"'--model',\s*([A-Za-z_'\"][\w'\"-]*)", text):
        v = m.group(1)
        if v not in ('ROUTE_MODEL', "'haiku'"):
            return v.strip("'\"")
    return None


def unit_env(units_dir: str) -> dict[str, dict[str, str]]:
    """Each worker unit's Environment= lines, from the owner's setup repo (what systemd runs, not the code's default)."""
    out: dict[str, dict[str, str]] = {}
    if not units_dir or not os.path.isdir(units_dir):
        return out
    for name in sorted(os.listdir(units_dir)):
        if not name.endswith('.service'):
            continue
        env: dict[str, str] = {}
        with open(os.path.join(units_dir, name), encoding='utf-8') as f:
            for line in f:
                m = re.match(r'Environment=(\w+)=(.*)$', line.strip())
                if m:
                    env[m.group(1)] = m.group(2)
        out[name[:-len('.service')]] = env
    return out


def units_dir() -> str:
    reg = str(workflow_settings().get('registry') or '')
    if not reg:
        return ''
    repo = os.path.dirname(os.path.dirname(os.path.expanduser(reg)))
    return os.path.join(repo, 'apps', 'task-agent')


class FeatureMap:
    def __init__(self, store: Any, machines: Any = None, loose: Any = None, ux: Any = None,
                 units: Callable[[], str] = units_dir, path: str = FEATURES):
        self.store, self.machines, self.loose, self.ux = store, machines, loose, ux
        self.units, self.path = units, path

    # ------------------------------------------------------------ reads

    def jobs(self) -> dict[str, list[Obj]]:
        """job name -> [{machine, status, last_run, next_run}] for every job a machine reports."""
        out: dict[str, list[Obj]] = {}
        if not self.machines:
            return out
        try:
            view: Obj = self.machines.view()
        except Exception:  # a machines read failing must not take the map down
            return out
        machines = cast(list[Obj], view.get('machines') or [])
        for m in machines:
            for j in cast(list[Obj], m.get('jobs') or []):
                out.setdefault(str(j.get('name')), []).append(
                    {'machine': m.get('machine'), 'status': j.get('status'), 'last_run': j.get('last_run'),
                     'next_run': j.get('next_run'), 'online': m.get('online')})
        return out

    def used(self, parts: list[str], last: dict[str, dict[str, float | None]]) -> Obj:
        seen = [t for p in parts if (t := last.get(p, {}).get('last_seen')) is not None]
        taps = [t for p in parts if (t := last.get(p, {}).get('last_tap')) is not None]
        return {'measured': bool(parts), 'last_seen': max(seen) if seen else None, 'last_tap': max(taps) if taps else None}

    def tasks_now(self, now: float) -> Obj:
        cut = now - STUCK_HOURS * 3600
        with self.store.connect() as con:
            queue = con.execute("SELECT COUNT(*) FROM tasks WHERE status = 'todo' AND tags LIKE '%\"claude\"%' "
                                "AND tags NOT LIKE '%\"parked\"%' AND tags NOT LIKE '%\"needs-spec\"%'").fetchone()[0]
            doing = con.execute("SELECT COUNT(*) FROM tasks WHERE status = 'doing' AND tags LIKE '%\"claude\"%'").fetchone()[0]
            stuck = con.execute("SELECT COUNT(*) FROM tasks WHERE status = 'doing' AND tags LIKE '%\"claude\"%' "
                                "AND updated_at < ? AND tags NOT LIKE ?", (cut, f'%"{HOLD_TAG}"%')).fetchone()[0]
            stuck_all = con.execute("SELECT COUNT(*) FROM tasks WHERE status = 'doing' AND updated_at < ? "
                                    "AND tags NOT LIKE ?", (cut, f'%"{HOLD_TAG}"%')).fetchone()[0]
        return {'queue': int(queue), 'agent_doing': int(doing), 'stuck': int(stuck), 'stuck_all': int(stuck_all),
                'stuck_hours': STUCK_HOURS}

    def prs(self) -> Obj:
        prs: list[Obj] = list(getattr(self.loose, 'prs', None) or []) if self.loose else []
        read = bool(self.loose) and getattr(self.loose, 'prs', None) is not None
        return {'read': read, 'open': len(prs), 'no_path': sum(p.get('path') == 'none' for p in prs),
                'red': sum(bool(p.get('red')) for p in prs)}

    def task_agent(self, jobs: dict[str, list[Obj]], now: float) -> Obj:
        try:
            with open(TASK_AGENT, encoding='utf-8') as f:
                text = f.read()
        except OSError:
            text = ''
        workers = [dict(j, name=n) for n, js in jobs.items() if WORKER.match(n) for j in js]
        units = {n: e for n, e in unit_env(self.units()).items() if WORKER.match(n)}
        runs_env = env_name(text, 'MAX_RUNS_A_DAY') or 'TASK_AGENT_MAX_RUNS'
        week_env = 'TASK_AGENT_WEEK_PCT'
        caps = sorted({e.get(runs_env, '') for e in units.values()})
        weeks = sorted({e.get(week_env, '') for e in units.values()})
        default_runs = code_default(text, 'MAX_RUNS_A_DAY')
        runs = caps[0] if len(caps) == 1 and caps[0] else default_runs
        timeout = code_default(text, 'TIMEOUT')
        return {
            'workers': {'count': len(workers), 'ok': sum(w['status'] == 'ok' for w in workers),
                        'bad': sum(w['status'] not in ('ok', 'running') for w in workers),
                        'machines': sorted({str(w['machine']) for w in workers}),
                        'last_run': max((w['last_run'] or 0 for w in workers), default=None) or None},
            'router': {'model': code_default(text, 'ROUTE_MODEL'), 'per_run': code_default(text, 'ROUTE_PER_RUN') or
                       (m.group(1) if (m := re.search(r'^ROUTE_PER_RUN\s*=\s*(\d+)', text, re.M)) else None),
                       'every': 'minute'},
            'model': {'pinned': worker_model(text)},
            'caps': {'runs_a_day': None if runs and int(runs) >= 10000 else runs, 'runs_code_default': default_runs,
                     'runs_from': 'units' if len(caps) == 1 and caps[0] else 'code',
                     'week_pct': weeks[0] if len(weeks) == 1 and weeks[0] else None,
                     'timeout_min': int(timeout) // 60 if timeout and timeout.isdigit() else None,
                     'units': len(units)},
            'tasks': self.tasks_now(now),
            'prs': self.prs(),
        }

    # ------------------------------------------------------------ the view

    def view(self, now: float | None = None) -> Obj:
        now = time.time() if now is None else now
        doc = load(self.path)
        jobs = self.jobs()
        last: dict[str, dict[str, float | None]] = {}
        if self.ux:
            try:
                last = self.ux.last()
            except Exception:  # usage is a bonus on the map, never a reason to fail it
                last = {}
        out: list[Obj] = []
        for f in cast(list[Obj], doc['features']):
            names = cast(list[str], f.get('jobs') or [])
            fj = [dict(j, name=n) for n in names for j in jobs.get(n, [])]
            bad = [j for j in fj if j['status'] not in ('ok', 'running')]
            missing = [n for n in names if n not in jobs]
            state = 'bad' if bad else 'missing' if missing else 'ok' if fj else 'unwatched'
            parts = cast(list[str], f.get('parts') or [])
            item = dict(f, state=state, jobs_live=fj, jobs_missing=missing, used=self.used(parts, last))
            if f['id'] == 'agent-tasks':
                live = self.task_agent(jobs, now)
                item['live'] = live
                if live['tasks']['stuck']:
                    item['state'] = 'bad'
            elif f['id'] == 'task-sweep':
                # outcome over mechanism: the sweep job running is not tasks closing; stuck work says how it goes
                item['stuck'] = self.tasks_now(now)
                if item['stuck']['stuck_all'] and state == 'ok':
                    item['state'] = 'warn'
            out.append(item)
        return {'read_at': now, 'areas': doc['areas'], 'features': out,
                'mapped': sum(bool(f.get('flow')) for f in doc['features']), 'total': len(doc['features'])}

    def labs(self) -> Obj:
        """Labs source `beacon_map`: every feature, its state and when he last had it on screen."""
        v = self.view()
        icon = {'ok': '🟢', 'bad': '🔴', 'warn': '🟠', 'missing': '🟠', 'unwatched': '⚪'}
        tone = {'ok': 'good', 'bad': 'bad', 'warn': 'warn', 'missing': 'warn', 'unwatched': 'warn'}
        items = [{'icon': icon[f['state']], 'title': f['title'],
                  'sub': {'ok': 'its jobs run', 'bad': 'something is failing or stuck', 'warn': 'its job runs, but work piles up',
                          'missing': 'a job of it is gone',
                          'unwatched': 'no live check yet'}[f['state']]
                         + (' · last on your screen ' + time.strftime('%d %b', time.localtime(f['used']['last_seen']))
                            if f['used']['last_seen'] else ' · not used yet' if f['used']['measured'] else ' · use not measured'),
                  'tone': tone[f['state']]} for f in v['features']]
        return {'kind': 'items', 'count': len(items), 'items': items}
