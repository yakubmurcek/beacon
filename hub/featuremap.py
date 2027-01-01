# pyright: strict
"""The Beacon map (task 2497, a Labs experiment at http://beacon/beacon-map): everything Beacon does, whether it works, what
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
import ast
import fnmatch
import json
import os
import re
import sys
import time
import urllib.parse
from collections.abc import Callable
from functools import lru_cache
from typing import Any, cast

import jobruns
import plainwords
from flows import Registry, as_dict, as_list, step_state, unit_of
from flows import build as build_flows
from flows import settings as workflow_settings
from settings import local
from tasks import HOLD_TAG

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FEATURES = os.path.join(ROOT, 'web', 'features.json')
WEB = os.path.join(ROOT, 'web')
UX_MAP = os.path.join(WEB, 'ux-map.json')
SERVER = os.path.join(ROOT, 'hub', 'server.py')
LABS = os.path.join(ROOT, 'hub', 'labs.py')
ELSEWHERE = {'wall': 'TV wall', 'desk': 'Desk box'}  # readers outside this repo a feed may name
IMPORT = re.compile(r"""(?:\bfrom|\bimport)\s*(?:\(\s*)?['"]\./([\w.-]+\.js)['"]""")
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


def own_unit(wf: Obj, boxes: dict[str, Obj], names: dict[str, str]) -> str | None:
    """The job a workflow's state is read from: its check's unit, else (its check is a command or a person) the job on
    its machine that carries its own name."""
    unit = unit_of({}, wf)
    if unit or wf.get('jobs'):
        return unit
    box = boxes.get(names.get(str(wf.get('machine') or ''), str(wf.get('machine') or '')), {})
    name = str(wf.get('name') or '')
    return name if any(as_dict(j).get('name') == name for j in as_list(box.get('jobs'))) else None


def job_units(doc: Obj, machines: list[Obj], name: str, alias: dict[str, str] | None = None) -> list[Obj] | None:
    """Every job, as its machine reports it, that a registry workflow is made of: its unit and its `jobs` list, each once.
    [{'machine', 'name', 'kind', 'status', 'why', 'bad_since'}]; None when the registry has no such workflow."""
    names = alias if alias is not None else {str(k): str(v) for k, v in as_dict(workflow_settings().get('machines')).items()}
    wf = next((w for w in map(as_dict, as_list(doc.get('workflow'))) if str(w.get('name')) == name), None)
    if wf is None:
        return None
    boxes = {str(m.get('machine')): m for m in machines}
    want = [(str(r['machine']), str(r['name'])) for r in listed_rows(wf, boxes, names)]
    unit = own_unit(wf, boxes, names)
    if unit:
        want.insert(0, (names.get(str(wf.get('machine') or ''), str(wf.get('machine') or '')), unit))
    out: list[Obj] = []
    for box, job in dict.fromkeys(want):
        got = next((as_dict(j) for j in as_list(boxes.get(box, {}).get('jobs')) if as_dict(j).get('name') == job), None)
        if got:
            out.append({'machine': box, **{k: got.get(k) for k in ('name', 'kind', 'status', 'why', 'bad_since')}})
    return out


def job_owners(doc: Obj, machines: list[Obj], alias: dict[str, str] | None = None) -> dict[tuple[str, str], Obj]:
    """(machine, job) -> {'name', 'title', 'jobs'}: the registry workflow a machine's job belongs to and how many jobs
    that workflow has, so Machines counts a failing workflow once, as the Workflows page does. The first one wins."""
    out: dict[tuple[str, str], Obj] = {}
    for wf in map(as_dict, as_list(doc.get('workflow'))):
        name = str(wf.get('name') or '')
        units = (job_units(doc, machines, name, alias) or []) if name else []
        owner: Obj = {'name': name, 'title': str(wf.get('title') or name), 'jobs': len(units)}
        for u in units:
            out.setdefault((str(u['machine']), str(u['name'])), owner)
    return out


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
                    'what': f'What runs by itself in "{area}": {len(rows)}, each with its live state.',
                    'auto': 'area', 'link': f"/map#{urllib.parse.quote(area, safe='')}", 'parts': [], 'code': [],
                    'jobs': [r['name'] for r in rows],
                    'state': worst(rows), 'jobs_live': rows, 'jobs_missing': []})
    return out


def read(path: str) -> str:
    try:
        with open(path, encoding='utf-8') as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return ''


# a string is matched first and kept, so what looks like a comment inside one (a URL, a glob) stays
SCRIPT_COMMENT = re.compile(r"""('(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"|`(?:\\.|[^`\\])*`)"""  # a string
                            r"""|/\*.*?\*/|(?<![:\w\\])//[^\n]*""", re.S)
HASH_COMMENT = re.compile(r'(?m)(?:^\s*#.*$|\s#\s.*$)')


def python_code(text: str) -> str:
    """Python without its comments and docstrings (every string that stands alone as a statement)."""
    tree = ast.parse(text)
    for node in ast.walk(tree):
        for name in ('body', 'orelse', 'finalbody'):
            block = getattr(node, name, None)
            if isinstance(block, list):
                lines = cast(list[ast.stmt], block)
                setattr(node, name, [x for x in lines if not (
                    isinstance(x, ast.Expr) and isinstance(x.value, ast.Constant) and isinstance(x.value.value, str))])
    return ast.unparse(tree)  # comments are not in the tree


def code(path: str) -> str:
    """A file without its comments and docstrings: a route named only there is not a reader. Read again when it changes."""
    try:
        return stripped(path, os.stat(path).st_mtime_ns)
    except OSError:
        return ''


@lru_cache(maxsize=512)
def stripped(path: str, _changed: int) -> str:
    text = read(path)
    if path.endswith(('.js', '.mjs', '.ts', '.swift')):
        return SCRIPT_COMMENT.sub(lambda m: m.group(1) or ' ', text)
    if path.endswith('.py') or 'python' in text.partition('\n')[0]:
        try:
            return python_code(text)
        except (SyntaxError, ValueError):  # a newer Python's syntax: its comments still go
            pass
    return HASH_COMMENT.sub('', text)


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
    shown: set[str] = set()

    def add(pid: str, label: object, href: object, html: str) -> None:
        shown.add(html)
        entries = [e for e in ENTRY.findall(read(os.path.join(web, html))) if e != 'hub.js']
        out.append({'id': pid, 'label': label, 'href': href, 'text': '\n'.join(closure(e, web) for e in entries)})
    for pid, p in pages.items():
        html = files.get(str(p.get('href')).partition('#')[0])  # a view of a page (/outreach#leads) runs the page's code
        if html:
            add(pid, p.get('label') or pid, p.get('href'), html)
    for href, html in files.items():  # a page the usage map leaves out (/notes-only) reads data all the same
        if html not in shown:
            add(href.strip('/'), href.strip('/').replace('-', ' ').capitalize(), href, html)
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


# ------------------------------------------------------------ Automations (the Workflows page, /map)
# One constellation per registry area, one star per workflow, a line per real hand-off. Every word comes from the
# registry (title, purpose, why, trigger) and every state from what the machines report: nothing is written here.

ROLE_ORDER = ['collects', 'works', 'serves', 'keeps', 'tells']  # the Cards view's columns, left to right
ROLE_RULES = [  # first match wins: on the workflow's title first (what he reads), then on its purpose
    ('keeps', re.compile(r'backup|snapshot|zaloha|vault|restore|mirror|archive', re.I)),
    ('tells', re.compile(r'alarm|alert|notif|telegram|remind|check-in|watchdog|\bwatch|\bcheck\b|health|guard', re.I)),
    ('collects', re.compile(r'collect|\bsync|ingest|import|fetch|scrap|poll|corpus|\blog\b|feed|transcri|record|usage', re.I)),
]
# scheduler words a person does not say: what they mean instead
WHEN_WORDS = [(re.compile(r'\bKeepAlive\b', re.I), 'always running'), (re.compile(r'\bRunAtLoad\b', re.I), 'at login'),
              (re.compile(r'\s*\((SYSTEM|user)\)', re.I), ''), (re.compile(r'\bScheduled tasks? ', re.I), ''),
              (re.compile(r'\blogon\b', re.I), 'login'),
              (re.compile(r'\bWatchPaths on\b', re.I), 'when a file lands in'),
              (re.compile(r'\s*\([^)]*\)'), ''), (re.compile(r'`[^`]*`|,?\s*https?://\S+|,?\s*127\.0\.\S+.*'), ''),
              (re.compile(r"^'[^']*',\s*"), ''), (re.compile(r'^com\.[\w.-]+,?\s*', re.I), ''),
              (re.compile(r'[\w.-]+\.(timer|service|app)\b,?\s*(timer\b\s*)?', re.I), ''),
              (re.compile(r'\bOnFailure\b', re.I), 'when a job fails'),
              (re.compile(r'^agent, skill.*|^on demand.*', re.I), 'when you ask'),
              (re.compile(r'^timers?$', re.I), 'on a schedule'),
              (re.compile(r'^([\w-]+ ){0,3}(timers?|scheduled tasks?),\s*', re.I), ''), (re.compile(r'^agent, ', re.I), ''),
              (re.compile(r'(?<!\S)~?/[\w./-]*/'), ''), (re.compile(r'\b\w+ cron (?=\w)', re.I), ''),
              (re.compile(r'\bsystemd timer\s+(?:\w+-[\w-]+\s+)?', re.I), ''),
              (re.compile(r'^a connection to .*', re.I), 'when something connects'),
              (re.compile(r'^(?=\d\d:\d\d(?! on\b))'), 'daily ')]
WHEN_NOISE = re.compile(r'^(launchd|systemd(\s+(timer|service|unit))?|cron|schtask|windows (scheduled )?task|timer)[:,]?\s+',
                        re.I)


def role_of(wf: Obj) -> str:
    """What a workflow is for, in five words: collects, works (does work), serves (you), keeps (safe), tells (you)."""
    for text in (str(wf.get('title') or wf.get('name') or ''), str(wf.get('purpose') or '')):
        for role, rule in ROLE_RULES:
            if rule.search(text):
                return role
    return 'serves' if str(wf.get('kind') or '') in ('service', 'app') else 'works'


def plain_when(trigger: object) -> str:
    """'launchd every 5 min + at login' -> 'Every 5 min + at login': when it runs, without the scheduler's name."""
    if '(disabled)' in str(trigger or ''):
        return 'Switched off'
    t = WHEN_NOISE.sub('', str(trigger or '').split(';')[0].strip())
    for words, plain in WHEN_WORDS:
        t = words.sub(plain, t).strip(' ,;+—')
    return plainwords.you(t)


def pipeline_handoffs(p: Obj) -> list[tuple[str, str]]:
    """A pipeline's (from, to) workflow pairs: each step's workflow to the next workflow, through steps that are no job."""
    steps = {str(as_dict(st).get('id')): as_dict(st) for st in as_list(p.get('step'))}

    def jobs_after(sid: str, path: frozenset[str] = frozenset()) -> list[str]:
        st = steps.get(sid)
        if not st or sid in path:
            return []
        if st.get('workflow'):
            return [str(st['workflow'])]
        return [w for n in as_list(st.get('next')) for w in jobs_after(str(n), path | {sid})]
    return [(str(st['workflow']), w) for st in steps.values() if st.get('workflow')
            for n in as_list(st.get('next')) for w in jobs_after(str(n))]


def handoffs(doc: Obj) -> list[list[str]]:
    """[[from, to]] between workflows: a pipeline step handing to the next workflow (through steps that are no job), a
    workflow's purpose, parts or outputs naming another, or one's trigger naming the workflow it runs after. One
    line per pair, the first direction found wins."""
    flows = [as_dict(w) for w in as_list(doc.get('workflow'))]
    names = [str(w.get('name')) for w in flows if len(str(w.get('name') or '')) >= 5]
    found: list[list[str]] = []
    seen: set[frozenset[str]] = set()

    def add(a: str, b: str) -> None:
        key = frozenset((a, b))
        if a != b and key not in seen:
            seen.add(key)
            found.append([a, b])

    def named(text: str) -> list[str]:
        return [n for n in names if re.search(rf'(?<![\w-]){re.escape(n)}(?![\w./-])', text)]

    for p in map(as_dict, as_list(doc.get('pipeline'))):
        for a, b in pipeline_handoffs(p):
            add(a, b)
    for w in flows:
        me = str(w.get('name') or '')
        says = ' '.join([str(w.get('outputs') or ''), str(w.get('purpose') or ''), *map(str, as_list(w.get('parts')))])
        for other in named(says):
            add(me, other)
        for other in named(str(w.get('trigger') or '')):
            add(other, me)
        for dep in map(str, as_list(w.get('depends_on'))):
            if dep in names:
                add(dep, me)
    return found


def failing_words(live: Obj) -> str | None:
    """Why a job is failing, in one readable sentence (hub/jobruns.py); its log is one call away (/api/job-runs)."""
    if live['state'] not in ('bad', 'missing', 'down') or not live.get('why'):
        return None
    if live['state'] == 'bad':
        return jobruns.plain(live['why'])
    return str(live['why'])


def automations(doc: Obj, machines: list[Obj], alias: dict[str, str] | None = None) -> Obj:
    """GET /api/automations: {'areas': [{id, count, bad, running}], 'jobs': [...], 'handoffs': [[from, to]]}.
    A job: name, title, area, machine (Beacon's name), role, what (purpose), why, steps and gives (hub/plainwords.py: how
    it works and what the owner gets, never code), raw (the registry's own trigger, parts and outputs, for the folded
    technical details), code (where the registry says it is set up), units (the machine jobs it is made of), flow (the
    pipeline it is a step of, or None), when (its trigger in words), state (ok | running | bad | down: its machine is off
    | missing | asleep | unwatched | off), last_run, next_run, fail (why it is failing)."""
    names = alias if alias is not None else {str(k): str(v) for k, v in as_dict(workflow_settings().get('machines')).items()}
    boxes = {str(m.get('machine')): m for m in machines}
    jobs: list[Obj] = []
    flow_of = {str(st.get('workflow')): str(p.get('name') or '') for p in map(as_dict, as_list(doc.get('pipeline')))
               for st in map(as_dict, as_list(p.get('step'))) if st.get('workflow')}
    for wf in map(as_dict, as_list(doc.get('workflow'))):
        name = str(wf.get('name') or '')
        if not name:
            continue
        unit = own_unit(wf, boxes, names)
        rows: list[Obj] = []
        if wf.get('jobs') and not unit:  # its job names live in `jobs`: the worst of them, the newest run
            rows = [settled(r, boxes) for r in listed_rows(wf, boxes, names)]
            state = {'bad': 'bad', 'missing': 'missing', 'ok': 'ok', 'unwatched': 'unwatched'}[worst(rows)]
            live: Obj = {'state': state, 'machine': next((r['machine'] for r in rows if r['machine']), None),
                         'last_run': max((r['last_run'] or 0 for r in rows), default=0) or None,
                         'next_run': min((r['next_run'] for r in rows if r['next_run']), default=None),
                         'why': next((r['why'] for r in rows if r['status'] in ('bad', 'missing') and r['why']), None)}
        else:
            live = step_state({'workflow': name, 'unit': unit}, wf, boxes, names)
            if live['state'] == 'missing':
                live = dict(live, state=settled({'name': unit, 'machine': live['machine'], 'status': 'missing'}, boxes)['status'])
        reg_machine = str(wf.get('machine') or '')
        box = boxes.get(str(live.get('machine') or ''))
        if box is not None and not box.get('online') and (live['state'] == 'bad' or (
                live['state'] in ('unwatched', 'missing') and unit and box.get('state') == 'bad')):
            live = dict(live, state='down')  # its machine is off: one cause, shown on the machine, not a job failure
        jobs.append({'name': name, 'title': str(wf.get('title') or name), 'area': str(wf.get('area') or 'other'),
                     'machine': live.get('machine') or names.get(reg_machine, reg_machine) or None,
                     'kind': str(wf.get('kind') or 'job'), 'role': role_of(wf),
                     'what': plainwords.you(wf.get('purpose')), 'why': plainwords.you(wf.get('why')),
                     'steps': plainwords.steps(as_list(wf.get('parts')), tuple(sorted({*boxes, *names}))),
                     'gives': plainwords.gives(wf.get('outputs')), 'flow': flow_of.get(name),
                     'code': str(wf.get('installed_by') or ''),
                     'units': [{'machine': r['machine'], 'name': r['name']} for r in rows]
                     or ([{'machine': live.get('machine'), 'name': unit}] if unit else []),
                     'raw': {'trigger': str(wf.get('trigger') or ''), 'parts': [str(p) for p in as_list(wf.get('parts'))],
                             'outputs': str(wf.get('outputs') or '')},
                     'when': plain_when(wf.get('trigger')),
                     'state': 'off' if str(wf.get('state') or '') == 'off' else str(live['state']),
                     'last_run': live.get('last_run'), 'next_run': live.get('next_run'),
                     'fail': failing_words(live)})
    known = {j['name'] for j in jobs}
    lines = [e for e in handoffs(doc) if e[0] in known and e[1] in known]
    areas: dict[str, Obj] = {}
    for j in jobs:
        a = areas.setdefault(j['area'], {'id': j['area'], 'count': 0, 'bad': 0, 'running': 0})
        a['count'] += 1
        a['bad'] += j['state'] == 'bad'
        a['running'] += j['state'] == 'running'
    return {'areas': sorted(areas.values(), key=lambda a: (-a['count'], a['id'])), 'jobs': jobs, 'handoffs': lines,
            'roles': ROLE_ORDER}


class FeatureMap:
    def __init__(self, store: Any, machines: Any = None, loose: Any = None, ux: Any = None,
                 units: Callable[[], str] = units_dir, path: str = FEATURES):
        # keeps the feeds a while on the hub (server.py open_map): they read every page and agent file
        self.cached: Callable[[Callable[[], list[Obj]]], list[Obj]] = lambda build: build()
        self.store, self.machines, self.loose, self.ux = store, machines, loose, ux
        self.units, self.path = units, path
        self.registry: Any = Registry()  # the owner's workflow registry (hub/flows.py); tests swap it
        if machines:
            machines.owners = self.owners  # Machines names each job's workflow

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
                'path_unread': sum(p.get('path') == 'unread' for p in prs),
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
        """Read from the files, not from start-up: a page edit shows within a minute, without a hub restart."""
        return self.cached(lambda: feeds_view(doc, page_texts(), agent_texts(), labs_sources(read(LABS))))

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

    def automations(self) -> Obj:
        """GET /api/automations (the Workflows page): read live, a registry that does not read says why."""
        try:
            out = automations(self.registry.read(), self.machine_list())
            import safety  # here, not on top: it reads the worker units through this module
            setup = os.path.dirname(os.path.dirname(self.units())) if self.units() else ''
            for j in out['jobs']:  # its queue, repeats, retries and hard limits, read from its own files now
                j['safety'] = safety.view(j['name'], setup, self.store)
        except Exception as e:  # a hand edit in the registry must not take the page down
            print(f'featuremap: automations: {type(e).__name__}: {e}', file=sys.stderr)
            return {'areas': [], 'jobs': [], 'handoffs': [], 'roles': ROLE_ORDER,
                    'error': f'the workflow registry did not read ({type(e).__name__})'}
        return dict(out, error=getattr(self.registry, 'error', None), read_at=time.time())

    def owners(self, machines: list[Obj]) -> dict[tuple[str, str], Obj]:
        """job_owners() of the registry as it reads now; an unreadable registry leaves every job on its own."""
        try:
            return job_owners(self.registry.read(), machines)
        except Exception as e:  # a hand edit in the registry must not take the Machines page down
            print(f'featuremap: owners: {type(e).__name__}: {e}', file=sys.stderr)
            return {}

    def job_runs(self, name: str, run_id: str | None = None,
                 only: tuple[str | None, str | None] = (None, None)) -> Obj | None:
        """GET /api/job-runs and /api/job-runs/log (hub/jobruns.py): a registry job's last runs, or one run's log.
        only: (machine, unit), when one job of the workflow is asked about: a busy sibling must not push its runs out."""
        units = job_units(self.registry.read(), self.machine_list(), name)
        store = getattr(self.machines, 'runs', None)
        if units is None or store is None:
            return None
        units = [u for u in units if only[0] in (None, u.get('machine')) and only[1] in (None, u.get('name'))]
        return store.log(units, run_id) if run_id is not None else store.view(name, units)

    def labs(self) -> Obj:
        """Labs source `beacon_map`: every feature, its state and when he last had it on screen."""
        v = self.view()
        icon = {'ok': '🟢', 'bad': '🔴', 'warn': '🟠', 'missing': '🟠', 'unwatched': '⚪'}
        tone = {'ok': 'good', 'bad': 'bad', 'warn': 'warn', 'missing': 'warn', 'unwatched': 'warn'}
        items = [{'icon': icon[f['state']], 'title': f['title'],
                  'sub': {'ok': 'its jobs run', 'bad': 'something is failing or stuck', 'warn': 'its job runs, but work piles up',
                          'missing': 'a job of it is gone',
                          'unwatched': 'no live check yet'}[f['state']]
                         + (' · last on your screen ' + local(f['used']['last_seen']).strftime('%d %b')
                            if f['used']['last_seen'] else ' · not used yet' if f['used']['measured'] else ' · use not measured'),
                  'tone': tone[f['state']]} for f in v['features']]
        items += [{'icon': '🔌', 'title': 'Data: ' + fd['title'],
                   'sub': 'made by ' + str(fd['made_by']) + (' · plugged into nothing' if fd['state'] == 'unplugged'
                                                            else ' · only agents read it, no page shows it'),
                   'tone': 'bad' if fd['state'] == 'unplugged' else 'warn'} for fd in v['feeds'] if fd['state'] != 'ok']
        return {'kind': 'items', 'count': len(items), 'items': items}
