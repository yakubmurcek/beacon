# pyright: strict
"""Workflows: every outcome end to end, drawn live on the machines page (http://beacon/machines#/flows).

The one source is the owner's workflow registry, a TOML file kept in their setup repo (settings
`workflows.registry`). Agents read it with that repo's own tool; this module reads the same file and joins each
step with the live job state the collectors already report. No pipeline is described here or anywhere else in
Beacon, so the picture and what the agents know can never drift.

Registry shape read here:
  [[workflow]]  name, machine, purpose, check = {type: systemd|launchd|..., unit | label}
  [[pipeline]]  name, title, why
  [[pipeline.step]]  id, title, label, kind (you|client|service|job|ai|store|notify), machine, workflow, unit, next, breaks,
                     part (the check of a client app's watch that this step stands for: hub/clients.py)

A step's live state comes from the job named `unit` (or the workflow's systemd unit / launchd label) on its
machine (registry machine names map to Beacon's through settings `workflows.machines`):
  ok | running   fine, or not due yet       bad      failed, overdue or gone
  moved          runs on another box now (the registry names the old one; shown, never colours the pipeline)
  asleep         its machine is off         missing  Beacon sees no such job there (the registry is wrong, or
  unwatched      nothing reports it (his own step, an outside service), or its box can't tell: drawn as such, never
                 as fine
"""
import logging
import os
import re
import threading
import tomllib
from typing import Any, cast

from settings import CONFIG

log = logging.getLogger('beacon.flows')

Obj = dict[str, Any]
BAD = {'failed', 'overdue', 'gone'}
UNSEEN = ('.path', '.mount', '.target')  # unit kinds the collector does not list as jobs
WATCH = {'systemd': 'unit', 'launchd': 'label', 'schtask': 'task'}  # Windows: the task's name is its job name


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
    if check.get('system') is True or check.get('user') is True or name.endswith(UNSEEN):
        return None  # the collector can't see it: "no live check", never "missing"
    return name.removesuffix('.service') or None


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
    # 'never' is not due yet and any other word means the box can't tell: the job is there, so never 'missing'
    state = ('bad' if status in BAD else 'running' if status == 'running' else 'ok' if status in ('ok', 'never')
             else 'moved' if status == 'moved' else 'unwatched')
    if state != 'bad' and asleep:
        state = 'asleep'
    why = (f"moved to {job.get('moved_to')}" if status == 'moved'
           else text(job.get('why')) or ('it has not run yet' if status == 'never' else None))
    return dict(out, state=state, last_run=job.get('last_run'), next_run=job.get('next_run'), why=why)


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
            steps.append({'id': text(st.get('id')), 'title': text(st.get('title')), 'part': text(st.get('part')),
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


# words that say nothing about what flows between two machines (a link's label is the most common other word)
LINK_STOP = {'to', 'the', 'and', 'of', 'for', 'a', 'on', 'in', 'from', 'into', 'by', 'its', 'pc', 'mac', 'check',
             'every', 'one', 'off', 'day', 'daily', 'nightly', 'hourly', 'up', 'new', 'old', 'all', 'my', 'his'}


def links(doc: Obj, alias: dict[str, str] | None = None) -> list[Obj]:
    """What flows between two machines, read from the registry: each workflow on one machine whose purpose, parts or
    outputs name another machine joins that pair. {'a', 'b', 'label', 'workflows': [titles]}, the busiest pair first;
    the label is the word its workflows' titles share most ("Corpus"), else its first title's first word. Machine
    names come out as Beacon calls them (settings `workflows.machines`)."""
    names = alias if alias is not None else {str(k): str(v) for k, v in as_dict(settings().get('machines')).items()}
    flows = [as_dict(w) for w in as_list(doc.get('workflow'))]
    boxes = sorted({str(w.get('machine')) for w in flows if w.get('machine')} - {'agent', 'claude-app'})
    pairs: dict[tuple[str, str], list[str]] = {}
    for w in flows:
        here = str(w.get('machine') or '')
        if here not in boxes:
            continue
        said = ' '.join([str(w.get('purpose') or ''), str(w.get('outputs') or ''), *map(str, as_list(w.get('parts')))])
        for other in boxes:
            a, b = names.get(here, here), names.get(other, other)
            if a != b and re.search(rf'(?<![\w-]){re.escape(other)}(?![\w-])', said, re.I):
                pairs.setdefault((min(a, b), max(a, b)), []).append(str(w.get('title') or w.get('name') or ''))
    out: list[Obj] = []
    for (a, b), titles in sorted(pairs.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        skip = LINK_STOP | {a.lower(), b.lower()} | {k.lower() for k, v in names.items() if v in (a, b)}
        words = [x.strip(':,.').lower() for t in titles for x in t.split()]
        words = [x for x in words if len(x) > 2 and x not in skip]
        counts = {x: words.count(x) for x in words}
        top = max(counts, key=lambda x: (counts[x], -words.index(x))) if counts else (titles[0].split() or [''])[0]
        out.append({'a': a, 'b': b, 'label': top.capitalize(), 'workflows': titles})
    return out


class Flows:
    def __init__(self, path: str | None = None):
        self.registry = Registry(path)

    def view(self, machines: list[Obj]) -> Obj:
        """{'pipelines': [...], 'links': [...], 'error': str | None, 'source': str}; empty when no registry is set."""
        try:
            doc = self.registry.read()
            pipes = build(doc, machines)
            joins = links(doc)
        except Exception as e:  # anything a hand edit does: the machines page still loads, and says why
            log.warning('flows: %s: %s', type(e).__name__, e)
            return {'pipelines': [], 'links': [], 'error': f'the workflow registry has an odd entry: {e}',
                    'source': self.registry.path}
        return {'pipelines': pipes, 'links': joins, 'error': self.registry.error, 'source': self.registry.path}
