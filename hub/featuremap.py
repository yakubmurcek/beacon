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

Everything that runs by itself is on the map too, read live from the owner's workflow registry (hub/flows.py), never
listed here by hand (his ask 2026-12-15, said many times: a background job built in one session was missing from the
map): each registry pipeline is a star, and every registry workflow that no pipeline step and no feature's `jobs`
already shows joins one star per registry area ("Backup jobs"). A new job in the registry is on the map the
moment the registry has it.

Data feeds (task 2543, his words 2026-12-15: "I would see that we have some data and it is not plugged in"): every
piece of data Beacon makes (a table, or a field Haiku writes into another answer) is a `feeds` entry naming where it is
stored and served. Who reads it is never written down: `readers()` finds it in the code itself, in the pages (each
page's modules, imports followed), the agents (client/) and the collectors, plus the Labs sources and the readers
outside this repo the feed names. A feed nothing reads is drawn unplugged; one only agents read is flagged as on no
page.
"""
import fnmatch
import json
import os
import re
import sys
import time
import urllib.parse
from collections.abc import Callable
from typing import Any, cast

from flows import Registry, as_dict, as_list, step_state, unit_of
from flows import build as build_flows
from flows import settings as workflow_settings
from tasks import HOLD_TAG

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FEATURES = os.path.join(ROOT, 'web', 'features.json')
WEB = os.path.join(ROOT, 'web')
UX_MAP = os.path.join(WEB, 'ux-map.json')
SERVER = os.path.join(ROOT, 'hub', 'server.py')
LABS = os.path.join(ROOT, 'hub', 'labs.py')
ELSEWHERE = {'wall': 'TV wall', 'desk': 'Desk box'}  # readers outside this repo a feed may name
IMPORT = re.compile(r"""(?:\bfrom|\bimport)\s*\(?\s*['"]\./([\w.-]+\.js)['"]""")
ENTRY = re.compile(r'<script[^>]*\bsrc="([\w-]+\.js)"')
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


AUTO_AREA = 'runs'  # web/features.json area for the stars read from the workflow registry
CALM_STATES = {'asleep': 'ok', 'moved': 'ok'}  # a sleeping laptop or a job that moved is no alarm (hub/flows.py)
# what a machine reports for one job -> the star's word; 'never' = not due yet, 'unknown' = the box can't tell
REPORTED = {'ok': 'ok', 'running': 'ok', 'never': 'ok', 'moved': 'ok', 'unknown': 'unwatched'}


def short_title(title: str) -> str:
    """A pipeline title as a star label: the part before the colon, or cut to 40 characters."""
    head = title.split(':')[0].strip()
    return head if len(head) <= 40 else head[:39].rstrip() + '…'


def job_row(name: str, st: Obj) -> Obj:
    return {'name': name, 'machine': st.get('machine'), 'status': CALM_STATES.get(str(st['state']), st['state']),
            'last_run': st.get('last_run'), 'next_run': st.get('next_run'), 'why': st.get('why')}


def listed_rows(wf: Obj, boxes: dict[str, Obj], names: dict[str, str]) -> list[Obj]:
    """Rows for a workflow's `jobs = [...]`: names as machines report them, a `machine:` prefix, globs allowed."""
    rows: list[Obj] = []
    for entry in map(str, as_list(wf.get('jobs'))):
        machine, _, pattern = entry.rpartition(':') if ':' in entry else ('', '', entry)
        machine = names.get(machine, machine) or names.get(str(wf.get('machine') or ''), str(wf.get('machine') or ''))
        on = [boxes[machine]] if machine in boxes else ([] if machine else list(boxes.values()))
        hits = [(str(b.get('machine')), as_dict(j)) for b in on for j in as_list(b.get('jobs'))
                if fnmatch.fnmatchcase(str(as_dict(j).get('name')), pattern)]
        if not hits:
            rows.append({'name': pattern, 'machine': machine or None, 'status': 'missing', 'last_run': None,
                         'next_run': None, 'why': 'no machine reports it'})
        for box, j in hits:
            status = 'bad' if j.get('status') not in REPORTED else REPORTED[str(j.get('status'))]
            rows.append({'name': str(j.get('name')), 'machine': box, 'status': status, 'last_run': j.get('last_run'),
                         'next_run': j.get('next_run'), 'why': j.get('why')})
    return rows


def settled(row: Obj, boxes: dict[str, Obj]) -> Obj:
    """A job the box reports as 'never' (not due yet) or 'unknown' is no alarm; flows.step_state says 'missing'."""
    if row['status'] != 'missing':
        return row
    box = boxes.get(str(row['machine'] or ''), {})
    got = next((as_dict(j) for j in as_list(box.get('jobs')) if as_dict(j).get('name') == row['name']), None)
    status = str(got.get('status')) if got else ''
    return dict(row, status=REPORTED[status]) if status in ('never', 'unknown') else row


def worst(rows: list[Obj]) -> str:
    states = {str(r['status']) for r in rows}
    return ('bad' if 'bad' in states else 'missing' if 'missing' in states
            else 'ok' if states & {'ok', 'running'} else 'unwatched')


def registry_stars(doc: Obj, machines: list[Obj], claimed: set[str], alias: dict[str, str] | None = None) -> list[Obj]:
    """Stars for everything the workflow registry runs: one per pipeline, then one per area for the rest."""
    names = alias if alias is not None else {str(k): str(v) for k, v in as_dict(workflow_settings().get('machines')).items()}
    out: list[Obj] = []
    drawn: set[str] = set()
    boxes = {str(m.get('machine')): m for m in machines}
    for p in build_flows(doc, machines, names):
        rows = [settled(job_row(str(s['job'] or s['workflow'] or s['id']), s), boxes)
                for s in p['steps'] if s.get('workflow') or s.get('job')]
        drawn |= {str(s['workflow']) for s in p['steps'] if s.get('workflow')}
        out.append({'id': f"flow-{p['name']}", 'area': AUTO_AREA, 'title': short_title(str(p['title'])),
                    'what': str(p.get('why') or p['title']), 'auto': 'pipeline',
                    'link': f"/machines#/flow/{urllib.parse.quote(str(p['name']), safe='')}",
                    'parts': [], 'code': [], 'jobs': [r['name'] for r in rows], 'state': worst(rows), 'jobs_live': rows,
                    'jobs_missing': []})
    areas: dict[str, list[Obj]] = {}
    for wf in map(as_dict, as_list(doc.get('workflow'))):
        name = str(wf.get('name') or '')
        unit = unit_of({}, wf)
        listed = {str(j).rpartition(':')[2] for j in as_list(wf.get('jobs'))}
        if not name or name in drawn or ({name, unit} | listed) & claimed:  # a feature already shows it
            continue
        area = areas.setdefault(str(wf.get('area') or 'other'), [])
        if listed and not unit:  # the job names live in its `jobs` list, not in a check
            area += listed_rows(wf, boxes, names)
            continue
        area.append(settled(job_row(unit or name, step_state({'workflow': name}, wf, boxes, names)), boxes))
    for area, rows in sorted(areas.items()):
        out.append({'id': f'jobs-{area}', 'area': AUTO_AREA, 'title': f'{area.capitalize()} jobs',
                    'what': f'{len(rows)} background jobs from the machine registry in "{area}", each with its live state.',
                    'auto': 'area', 'link': '/machines#/flows', 'parts': [], 'code': [], 'jobs': [r['name'] for r in rows],
                    'state': worst(rows), 'jobs_live': rows, 'jobs_missing': []})
    return out


def read(path: str) -> str:
    try:
        with open(path, encoding='utf-8') as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return ''


COMMENT = re.compile(r'(?m)(?:^\s*#.*$|\s#\s.*$|(?<![:\'"\w])//.*$)')


def code(path: str) -> str:
    """A file without its comments: a route named in a comment is not a reader."""
    return COMMENT.sub('', read(path))


def closure(entry: str, web: str = WEB) -> str:
    """A page module and everything it imports, as one text."""
    seen: set[str] = set()
    todo: list[str] = [entry]
    out: list[str] = []
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        text = code(os.path.join(web, name))
        out.append(text)
        todo += cast(list[str], IMPORT.findall(text))
    return '\n'.join(out)


def page_files(server_text: str) -> dict[str, str]:
    """href -> html file, from the server's PAGE_FILES (read as text: the map must not import the server)."""
    m = re.search(r'^PAGE_FILES = \{(.*?)\}\s*(?:#.*)?$', server_text, re.M | re.S)
    return dict(re.findall(r"'(/[\w-]*)':\s*'([\w-]+\.html)'", m.group(1))) if m else {}


def page_texts(web: str = WEB, server: str = SERVER, ux_map: str = UX_MAP) -> list[Obj]:
    """Every page of this repo with the code it runs: [{id, label, href, text}]; 'shell' is the header every page has."""
    pages = cast(dict[str, Obj], json.loads(read(ux_map) or '{}').get('pages') or {})
    files = page_files(read(server))
    out: list[Obj] = []
    for pid, p in pages.items():
        html = files.get(str(p.get('href')))
        if not html:
            continue
        entries = [e for e in ENTRY.findall(read(os.path.join(web, html))) if e != 'hub.js']
        out.append({'id': pid, 'label': p.get('label') or pid, 'href': p.get('href'),
                    'text': '\n'.join(closure(e, web) for e in entries)})
    out.append({'id': 'shell', 'label': 'Every page', 'href': '', 'text': closure('hub.js', web)})
    return out


def agent_texts(root: str = ROOT) -> list[Obj]:
    """The agents (client/) and collectors that call the hub: [{id, label, text}]."""
    out: list[Obj] = []
    for folder, kind in (('client', 'agent'), ('collector', 'collector')):
        d = os.path.join(root, folder)
        for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            path = os.path.join(d, name)
            if os.path.isfile(path) and not name.endswith('.pyc'):
                out.append({'id': f'{folder}/{name}', 'label': name, 'kind': kind, 'text': code(path)})
    return out


def labs_sources(text: str) -> set[str]:
    m = re.search(r'SOURCES = \{(.*?)\n    \}', text, re.S)
    return set(re.findall(r"^        '(\w+)':", m.group(1), re.M)) if m else set()


def reads(text: str, api: str) -> bool:
    """Does this code read the route (and, for `route#field`, that field of its answer)?"""
    route, _, field = api.partition('#')
    # a prefix route reads on into its path; `/api/tasks` is read by `/api/tasks/${id}` but not by `/api/tasks/auth`
    if not re.search(re.escape(route) + ('' if route.endswith('/') else r'(?![\w-]|/[\w-])'), text):
        return False
    # the field on its answer; `Date.now()` is the clock, not the narrator's `now`
    prop = rf'(?<!Date)(?<!performance)\.{field}\b(?!\()'
    return not field or bool(re.search(rf"""{prop}|\[['"]{field}['"]\]|get\(['"]{field}['"]""", text))


def feeds_view(doc: Obj, pages: list[Obj], agents: list[Obj], sources: set[str]) -> list[Obj]:
    """Each feed with who reads it: pages, Labs, readers outside the repo, agents; and its state."""
    features = {f['id']: f['title'] for f in cast(list[Obj], doc['features'])}
    labels = {p['id']: p for p in pages}
    out: list[Obj] = []
    for fd in cast(list[Obj], doc.get('feeds') or []):
        api = cast(list[str], fd.get('api') or [])
        views: list[Obj] = [{'id': p['id'], 'label': p['label'], 'href': p['href']}
                            for p in pages if any(reads(p['text'], a) for a in api)]
        labs = [x for x in cast(list[str], fd.get('labs') or []) if x in sources]
        if labs and not any(v['id'] == 'labs' for v in views):
            lp = labels.get('labs')
            views.append({'id': 'labs', 'label': lp['label'] if lp else 'Labs', 'href': lp['href'] if lp else '/labs'})
        for e in cast(list[str], fd.get('elsewhere') or []):
            views.append({'id': e, 'label': ELSEWHERE.get(e, e), 'href': ''})
        bots = [a['label'] for a in agents if any(reads(a['text'], x) for x in api)]
        state = 'ok' if views else 'agents' if bots else 'unplugged'
        out.append(dict(fd, made_by=features.get(str(fd.get('from')), fd.get('from')), views=views, labs_live=labs,
                        agents=bots, state=state, stored='memory' if not fd.get('tables') else 'tables'))
    return out


class FeatureMap:
    def __init__(self, store: Any, machines: Any = None, loose: Any = None, ux: Any = None,
                 units: Callable[[], str] = units_dir, path: str = FEATURES):
        self.store, self.machines, self.loose, self.ux = store, machines, loose, ux
        self.units, self.path = units, path
        self.registry: Any = Registry()  # the owner's workflow registry (hub/flows.py); tests swap it

    # ------------------------------------------------------------ reads

    def machine_list(self) -> list[Obj]:
        """Every machine's last report, read once per view."""
        if not self.machines:
            return []
        try:
            return cast(list[Obj], self.machines.view().get('machines') or [])
        except Exception:  # a machines read failing must not take the map down
            return []

    def jobs(self, machines: list[Obj] | None = None) -> dict[str, list[Obj]]:
        """job name -> [{machine, status, last_run, next_run}] for every job a machine reports."""
        out: dict[str, list[Obj]] = {}
        for m in self.machine_list() if machines is None else machines:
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
        machines = self.machine_list()
        jobs = self.jobs(machines)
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
        out += self.auto_stars({n for f in cast(list[Obj], doc['features']) for n in cast(list[str], f.get('jobs') or [])},
                               machines)
        feeds = self.feeds(doc)
        for item in out:
            item['feeds'] = [fd['id'] for fd in feeds if fd['from'] == item['id']]
        return {'read_at': now, 'areas': doc['areas'], 'features': out, 'feeds': feeds,
                'unplugged': sum(fd['state'] == 'unplugged' for fd in feeds),
                'no_view': sum(fd['state'] != 'ok' for fd in feeds),
                'mapped': sum(bool(f.get('flow')) for f in doc['features']), 'total': len(doc['features'])}

    def feeds(self, doc: Obj) -> list[Obj]:
        """Read on every call: a page edit shows on reload, without a hub restart."""
        return feeds_view(doc, page_texts(), agent_texts(), labs_sources(read(LABS)))

    def auto_stars(self, claimed: set[str], machines: list[Obj] | None = None) -> list[Obj]:
        """The registry's stars; a registry read failing leaves them out and says why, never takes the map down."""
        try:
            stars = registry_stars(self.registry.read(), machines or [], claimed)
        except Exception as e:  # a hand edit in the registry must not take the map down (hub/flows.py says why there)
            print(f'featuremap: the workflow registry gave no stars: {type(e).__name__}: {e}', file=sys.stderr)
            return [{'id': 'jobs-registry', 'area': AUTO_AREA, 'title': 'Machine registry', 'auto': 'area',
                     'what': f'The workflow registry did not read ({type(e).__name__}), so its jobs are not drawn.',
                     'link': '/machines#/flows', 'parts': [], 'code': [], 'jobs': [], 'state': 'bad', 'jobs_live': [],
                     'jobs_missing': [], 'used': {'measured': False, 'last_seen': None, 'last_tap': None}}]
        for s in stars:
            s['used'] = {'measured': False, 'last_seen': None, 'last_tap': None}
        return stars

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
        items += [{'icon': '🔌', 'title': 'Data: ' + fd['title'],
                   'sub': 'made by ' + str(fd['made_by']) + (' · plugged into nothing' if fd['state'] == 'unplugged'
                                                            else ' · only agents read it, no page shows it'),
                   'tone': 'bad' if fd['state'] == 'unplugged' else 'warn'} for fd in v['feeds'] if fd['state'] != 'ok']
        return {'kind': 'items', 'count': len(items), 'items': items}
