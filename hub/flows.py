# pyright: strict
"""Workflows: every outcome end to end, drawn live on the machines page (http://beacon/machines#/flows).

The one source is the owner's workflow registry, a TOML file kept in their setup repo (settings
`workflows.registry`). Agents read it with that repo's own tool; this module reads the same file and joins each
step with the live job state the collectors already report. No pipeline is described here or anywhere else in
Beacon, so the picture and what the agents know can never drift.

Registry shape read here:
  [[workflow]]  name, title, area, machine, kind, purpose, why, trigger, state, jobs = ["[machine:]name or glob"],
                check = {type: systemd|launchd|schtask|..., unit | label | task}
  [[pipeline]]  name, title, why
  [[pipeline.step]]  id, title, label, kind (you|service|job|ai|store|notify), machine, workflow, unit, next, breaks

Two views of it: `automations` (one tile per area and title, with every live job its entries own, and `loose`: his own
jobs no entry owns) and `pipelines` (each step joined with its job, and `auto`, the key of the tile it belongs to).

A step's live state comes from the job named `unit` (or the workflow's systemd unit / launchd label) on its
machine (registry machine names map to Beacon's through settings `workflows.machines`):
  ok | running   the job is fine            bad      failed, overdue or gone
  moved          runs on another box now (the registry names the old one; shown, never colours the pipeline)
  asleep         its machine is off         missing  Beacon sees no such job there (the registry is wrong, or
  unwatched      nothing reports it (his own step, an outside service): drawn as such, never as fine
"""
import fnmatch
import logging
import os
import threading
import tomllib
from typing import Any, cast

from settings import CONFIG

log = logging.getLogger('beacon.flows')

Obj = dict[str, Any]
BAD = {'failed', 'overdue', 'gone'}
WATCH = {'systemd': 'unit', 'launchd': 'label', 'schtask': 'task'}


def as_dict(v: object) -> Obj:
    return cast('Obj', v) if isinstance(v, dict) else {}


def as_list(v: object) -> list[Any]:
    return cast('list[Any]', v) if isinstance(v, list) else []


def settings() -> Obj:
    return as_dict(CONFIG.get('workflows'))


class Registry:
    """The registry file, parsed again only when it changes."""

    def __init__(self, path: str | None = None):
        self.path = os.path.expanduser(str(settings().get('registry') or '') if path is None else path)
        self._lock = threading.Lock()
        self._seen: tuple[int, int] | None = None
        self._doc: Obj = {}
        self.error: str | None = None

    def read(self) -> Obj:
        if not self.path:
            return {}
        try:
            st = os.stat(self.path)
        except OSError as e:
            self.error = f'cannot read the workflow registry: {e.strerror}'
            self._seen = None  # read it again once it is back, even with the same time and size
            return self._doc
        key = (st.st_mtime_ns, st.st_size)
        with self._lock:
            if key != self._seen:
                try:
                    with open(self.path, 'rb') as f:
                        self._doc = tomllib.load(f)
                    self.error = None
                except (OSError, ValueError) as e:  # bad TOML or bad UTF-8: keep the last good copy, say why
                    self.error = f'the workflow registry does not parse: {e}'
                    log.warning('%s', self.error)
                self._seen = key
            return self._doc


def unit_of(step: Obj, wf: Obj) -> str | None:
    if step.get('unit'):
        return str(step['unit'])
    check = as_dict(wf.get('check'))
    field = WATCH.get(str(check.get('type') or ''))
    name = str(check.get(field) or '') if field else ''
    return name.removesuffix('.service').removesuffix('.timer') or None


def text(v: object) -> str | None:
    """A registry value as page text: a TOML date or number never reaches json.dumps raw."""
    return None if v is None or v == '' else str(v)


def step_state(step: Obj, wf: Obj, boxes: dict[str, Obj], alias: dict[str, str]) -> Obj:
    """{'state', 'machine', 'job', 'last_run', 'next_run', 'why'} for one step."""
    reg_machine = str(step.get('machine') or wf.get('machine') or '')
    machine = alias.get(reg_machine, reg_machine) or None
    unit = unit_of(step, wf)
    out: Obj = {'machine': machine, 'job': unit}
    if step.get('workflow') and not wf:  # a typo in the registry: said, never drawn as merely unwatched
        return dict(out, state='missing', why=f"no workflow named {step.get('workflow')}")
    if not unit:
        return dict(out, state='unwatched')
    box = boxes.get(machine or '', {})
    if box and box.get('state') == 'bad' and box.get('online') is False:  # an always-on box that went silent:
        return dict(out, state='bad', why=f'{machine} stopped reporting')  # its last job list is stale
    asleep = box.get('state') in ('asleep', 'offline')
    job = next((as_dict(j) for j in as_list(box.get('jobs')) if as_dict(j).get('name') == unit), None)
    if job is None:
        return dict(out, state='asleep' if asleep else 'missing')
    status = job.get('status')
    # 'moved': the job runs on another box now. Never an alarm (machines.py), but the registry names the old box,
    # so the step says so instead of drawing the old box's last state as fine
    state = ('bad' if status in BAD else 'running' if status == 'running' else 'ok' if status == 'ok'
             else 'moved' if status == 'moved' else 'missing')
    if state != 'bad' and asleep:
        state = 'asleep'
    why = f"moved to {job.get('moved_to')}" if status == 'moved' else text(job.get('why'))
    return dict(out, state=state, last_run=job.get('last_run'), next_run=job.get('next_run'), why=why)


# worst first: a family of jobs shows its worst; off and unwatched never hide a broken one
RANK = ('bad', 'missing', 'down', 'running', 'ok', 'moved', 'asleep', 'unwatched', 'off')
JOB_STATE = {'failed': 'bad', 'overdue': 'bad', 'gone': 'bad', 'running': 'running', 'moved': 'moved', 'ok': 'ok'}
JOB_KEYS = ('name', 'kind', 'desc', 'last_run', 'next_run', 'why', 'ai')


def worst(states: list[str]) -> str:
    return min(states, key=RANK.index) if states else 'unwatched'


def claims(wf: Obj, machine: str, alias: dict[str, str], boxes: dict[str, Obj]) -> list[tuple[str, str]]:
    """(machine, job name or glob) for every job a workflow owns: its check's unit and its `jobs` list."""
    out: list[tuple[str, str]] = []
    unit = unit_of({}, wf)
    if unit:
        out.append((machine, unit))
    for j in as_list(wf.get('jobs')):
        if isinstance(j, str) and j:
            box, _, name = j.partition(':')  # only a known machine is a prefix: a job name may hold a colon
            known = box in boxes or box in alias
            out.append((alias.get(box, box), name) if name and known else (machine, j))
    return out


def job_state(job: Obj, box: Obj) -> str:
    if box.get('always_on') and box.get('online') is False:
        return 'down'  # an always-on box went silent: its job list is old, the box is the problem
    state = JOB_STATE.get(str(job.get('status')), 'unwatched')  # never ran, or unreadable: not drawn as working
    return 'asleep' if state != 'bad' and box.get('state') in ('asleep', 'offline') else state


def owned(wf: Obj, machine: str, boxes: dict[str, Obj], alias: dict[str, str]) -> tuple[list[Obj], str | None]:
    """The live jobs a workflow owns, and the state it has when none is found (None when some are)."""
    jobs: list[Obj] = []
    for m, pattern in claims(wf, machine, alias, boxes):
        box = boxes.get(m, {})
        for j in map(as_dict, as_list(box.get('jobs'))):
            name = str(j.get('name'))
            if name == pattern or ('*' in pattern and fnmatch.fnmatchcase(name, pattern)):
                jobs.append(dict({k: j.get(k) for k in JOB_KEYS}, machine=m, state=job_state(j, box)))
    if jobs:
        return jobs, None
    box = boxes.get(machine, {})
    check = as_dict(wf.get('check'))
    unit = unit_of({}, wf) or ''
    if check.get('user') or unit.endswith(('.socket', '.path', '.mount')):
        return [], 'unwatched'  # a kind the collectors never list: its absence proves nothing
    if unit and box:  # the registry names a job its machine does not run
        if job_state({}, box) == 'down':
            return [], 'down'
        return [], 'asleep' if box.get('state') in ('asleep', 'offline') else 'missing'
    return [], 'unwatched'


def automations(doc: Obj, machines: list[Obj], alias: dict[str, str] | None = None) -> Obj:
    """Every workflow as the page's tile: one per (area, title), the live jobs it owns, and the jobs nobody owns.

    Same-titled entries on several machines (a sync on every box) are one tile with all their jobs."""
    names = alias if alias is not None else {str(k): str(v) for k, v in as_dict(settings().get('machines')).items()}
    boxes = {str(m.get('machine')): m for m in machines}
    tiles: dict[tuple[str, str], Obj] = {}
    taken: set[tuple[str, str]] = set()
    for wf in map(as_dict, as_list(doc.get('workflow'))):
        name = str(wf.get('name') or '')
        machine = names.get(str(wf.get('machine') or ''), str(wf.get('machine') or ''))
        title = text(wf.get('title')) or name.replace('-', ' ').capitalize()
        area = text(wf.get('area')) or 'other'
        jobs, none_state = owned(wf, machine, boxes, names)
        tile = tiles.setdefault((area, title), {
            'key': name, 'title': title, 'area': area, 'kind': text(wf.get('kind')), 'purpose': text(wf.get('purpose')),
            'why': text(wf.get('why')), 'trigger': text(wf.get('trigger')), 'workflows': [], 'jobs': [], 'states': []})
        tile['workflows'].append(name)
        kept = [j for j in jobs if (j['machine'], j['name']) not in taken]  # a job two entries claim shows once
        taken.update((j['machine'], j['name']) for j in kept)
        tile['jobs'] += kept
        off = wf.get('state') == 'off'
        tile['states'] += ['off'] if off and not kept else [j['state'] for j in kept] or [none_state or 'unwatched']
    out = [dict({k: v for k, v in t.items() if k != 'states'}, state=worst(t['states'])) for t in tiles.values()]
    # without a registry every job would be loose: that says nothing and doubles the page's payload
    loose = [{'name': j.get('name'), 'machine': m, 'state': job_state(j, box)}
             for m, box in boxes.items() for j in map(as_dict, as_list(box.get('jobs')))
             if tiles and j.get('own') and (m, str(j.get('name'))) not in taken]
    return {'automations': out, 'loose': loose}


def build(doc: Obj, machines: list[Obj], alias: dict[str, str] | None = None) -> list[Obj]:
    """The pipelines as the page draws them, from a parsed registry and the /api/machines list."""
    names = alias if alias is not None else {str(k): str(v) for k, v in as_dict(settings().get('machines')).items()}
    workflows = {str(as_dict(w).get('name')): as_dict(w) for w in as_list(doc.get('workflow'))}
    boxes = {str(m.get('machine')): m for m in machines}
    out: list[Obj] = []
    if 'pipeline' in doc and not isinstance(doc['pipeline'], list):
        raise ValueError('[pipeline] must be [[pipeline]] (one table per pipeline)')
    for p in map(as_dict, as_list(doc.get('pipeline'))):
        steps: list[Obj] = []
        for st in map(as_dict, as_list(p.get('step'))):
            wf = workflows.get(str(st.get('workflow')), {})
            steps.append({'id': text(st.get('id')), 'title': text(st.get('title') or st.get('id')),
                          'label': text(st.get('label') or st.get('id')),
                          'kind': text(st.get('kind')) or 'job',
                          'next': [n for n in as_list(st.get('next')) if isinstance(n, str)], 'breaks': text(st.get('breaks')),
                          'workflow': text(st.get('workflow')), 'purpose': text(wf.get('purpose')),
                          **step_state(st, wf, boxes, names)})
        # a sleeping laptop is normal, not a broken pipeline: only bad and missing steps colour the whole
        states = {str(s['state']) for s in steps}
        worst = 'bad' if 'bad' in states else 'missing' if 'missing' in states else 'ok'
        out.append({'name': text(p.get('name')), 'title': text(p.get('title') or p.get('name')), 'why': text(p.get('why')),
                    'state': worst, 'steps': steps})
    return out


class Flows:
    def __init__(self, path: str | None = None):
        self.registry = Registry(path)

    def view(self, machines: list[Obj]) -> Obj:
        """{'pipelines', 'automations', 'loose', 'error': str | None, 'source': str}; empty when no registry is set."""
        try:
            doc = self.registry.read()
            pipes = build(doc, machines)
            tiles = automations(doc, machines)
            of = {w: t['key'] for t in tiles['automations'] for w in t['workflows']}
            for p in pipes:
                for st in p['steps']:
                    st['auto'] = of.get(str(st.get('workflow')))
        except Exception as e:  # anything a hand edit does: the machines page still loads, and says why
            log.warning('flows: %s: %s', type(e).__name__, e)
            return {'pipelines': [], 'automations': [], 'loose': [], 'error': f'the workflow registry has an odd entry: {e}',
                    'source': self.registry.path}
        return dict(tiles, pipelines=pipes, error=self.registry.error, source=self.registry.path)
