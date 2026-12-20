# pyright: strict
"""The system graph: every machine, every job on it and the workflow each job serves, built live (/api/graph).

Jobs label themselves where they are defined (collector/host.py "Beacon labels": a [X-Beacon] section in a systemd
unit, an XBeacon dict in a launchd plist, an X-Beacon line in a Windows task). The collectors report those labels
with each job, so this graph is read from what really runs; no list of jobs is kept here or anywhere else.
The workflow registry adds only what a job cannot say about itself: a workflow's title, purpose and area.

  machines        [{id, state, online}]
  workflows       [{id, title, purpose, area, state, machines, jobs, failing}]   state: ok | bad | asleep
  jobs            [{id, machine, name, title, workflow, uses, status, last_run, next_run, why}]
  resources       [{id, jobs, failing}]   what jobs share (Uses=: a disk, an outside service)
  edges           [{from, to}]   job → job, from each job's Next label
  workflow_edges  [{from, to}]   the same, one per pair of workflows (the Workflows map's arrows)
  unlabelled      [job id]       his own jobs with no label: shown as not on the map yet, so a new job is seen at once
  dangling        [{from, machine, to}]   a Next that names no job Beacon sees
  problems        failing jobs grouped by cause, worst first: jobs that share a resource or a workflow, or hand
                  work to each other, fail together, so they are one problem (cascading failures as one issue)

A labelled job that vanished keeps its last labels (hub/machines.py jobs_seen) and counts as failing; one that
moved to another box is drawn there, not here.
"""
from typing import Any, cast

Obj = dict[str, Any]
BAD = {'failed', 'overdue', 'gone'}


def as_dict(v: object) -> Obj:
    return cast('Obj', v) if isinstance(v, dict) else {}


def as_list(v: object) -> list[Any]:
    return cast('list[Any]', v) if isinstance(v, list) else []


def strs(v: object) -> list[str]:
    return [str(x) for x in as_list(v)]


def resolve(target: str, machine: str, by_name: dict[str, list[str]], ids: set[str]) -> str | None:
    """A Next label as a job id: `box:job` as written, else the job of that name on the same box, else the only one."""
    if ':' in target and target in ids:
        return target
    same = f'{machine}:{target}'
    if same in ids:
        return same
    found = by_name.get(target) or []
    return found[0] if len(found) == 1 else None


class Groups:
    """Union-find over job ids: which failing jobs are one problem."""

    def __init__(self, items: list[str]):
        self.up = {i: i for i in items}

    def top(self, i: str) -> str:
        while self.up[i] != i:
            self.up[i] = self.up[self.up[i]]
            i = self.up[i]
        return i

    def join(self, a: str, b: str) -> None:
        if a in self.up and b in self.up:
            self.up[self.top(a)] = self.top(b)


def read_jobs(machines: list[Obj]) -> tuple[list[Obj], list[Obj], list[str], set[str]]:
    boxes: list[Obj] = []
    jobs: list[Obj] = []
    unlabelled: list[str] = []
    asleep: set[str] = set()
    ids: set[str] = set()
    for m in machines:
        box = str(m.get('machine') or '')
        if not box:
            continue
        boxes.append({'id': box, 'state': m.get('state'), 'online': m.get('online')})
        if m.get('state') in ('asleep', 'offline'):
            asleep.add(box)
        for j in map(as_dict, as_list(m.get('jobs'))):
            name, status = str(j.get('name') or ''), j.get('status')
            if not name or status == 'moved':  # a moved job is drawn on the box it moved to
                continue
            label = as_dict(j.get('beacon'))
            jid = f'{box}:{name}'
            if jid in ids:  # a unit and a cron line of the same name
                jid = f'{jid}#{j.get("kind") or len(ids)}'
            ids.add(jid)
            if not label.get('workflow'):
                if j.get('own', True) and status != 'gone':
                    unlabelled.append(jid)
                continue
            jobs.append({'id': jid, 'machine': box, 'name': name, 'title': label.get('title') or name,
                         'workflow': str(label['workflow']), 'uses': strs(label.get('uses')),
                         'next': strs(label.get('next')), 'status': status, 'last_run': j.get('last_run'),
                         'next_run': j.get('next_run'), 'why': j.get('why')})
    return boxes, jobs, unlabelled, asleep


def build(machines: list[Obj], registry: Obj) -> Obj:
    meta = {str(as_dict(w).get('name')): as_dict(w) for w in as_list(registry.get('workflow'))}
    boxes, jobs, unlabelled, asleep = read_jobs(machines)
    ids = {j['id'] for j in jobs}
    by_name: dict[str, list[str]] = {}
    for j in jobs:
        by_name.setdefault(j['name'], []).append(j['id'])
    wf_of = {j['id']: j['workflow'] for j in jobs}
    edges: list[Obj] = []
    dangling: list[Obj] = []
    for j in jobs:
        for target in j.pop('next'):
            to = resolve(target, j['machine'], by_name, ids)
            if to:
                edges.append({'from': j['id'], 'to': to})
            else:
                dangling.append({'from': j['id'], 'machine': j['machine'], 'to': target})
    pairs = sorted({(wf_of[e['from']], wf_of[e['to']]) for e in edges if wf_of[e['from']] != wf_of[e['to']]})
    workflows: dict[str, Obj] = {}
    resources: dict[str, Obj] = {}
    for j in jobs:
        w = workflows.setdefault(j['workflow'], {'id': j['workflow'], 'jobs': [], 'machines': [], 'failing': []})
        w['jobs'].append(j['id'])
        if j['machine'] not in w['machines']:
            w['machines'].append(j['machine'])
        bad = j['status'] in BAD
        if bad:
            w['failing'].append(j['id'])
        for u in j['uses']:
            r = resources.setdefault(u, {'id': u, 'jobs': [], 'failing': []})
            r['jobs'].append(j['id'])
            if bad:
                r['failing'].append(j['id'])
    for w in workflows.values():
        info = meta.get(w['id'], {})
        w['title'] = str(info.get('title') or w['id'])
        w['purpose'] = str(info['purpose']) if info.get('purpose') else None
        w['area'] = str(info['area']) if info.get('area') else None
        w['state'] = 'bad' if w['failing'] else 'asleep' if set(w['machines']) <= asleep else 'ok'
    return {'machines': boxes, 'workflows': sorted(workflows.values(), key=lambda w: w['id']), 'jobs': jobs,
            'resources': sorted(resources.values(), key=lambda r: r['id']), 'edges': edges,
            'workflow_edges': [{'from': a, 'to': b} for a, b in pairs], 'unlabelled': sorted(unlabelled),
            'dangling': dangling, 'problems': problems(jobs, edges, workflows, resources)}


def problems(jobs: list[Obj], edges: list[Obj], workflows: dict[str, Obj], resources: dict[str, Obj]) -> list[Obj]:
    failing = [j['id'] for j in jobs if j['status'] in BAD]
    g = Groups(failing)
    for group in [w['failing'] for w in workflows.values()] + [r['failing'] for r in resources.values()]:
        for a in group[1:]:
            g.join(a, group[0])
    for e in edges:
        g.join(e['from'], e['to'])
    by: dict[str, list[str]] = {}
    for i in failing:
        by.setdefault(g.top(i), []).append(i)
    jobs_by_id = {j['id']: j for j in jobs}
    out: list[Obj] = []
    for members in by.values():
        shared = sorted({u for i in members for u in jobs_by_id[i]['uses']
                         if set(members) <= set(resources[u]['failing']) or len(members) == 1})
        wfs = sorted({jobs_by_id[i]['workflow'] for i in members})
        cause = shared[0] if shared else wfs[0]
        out.append({'cause': cause, 'kind': 'resource' if shared else 'workflow', 'workflows': wfs,
                    'title': cause if shared else workflows[wfs[0]]['title'],
                    'machines': sorted({jobs_by_id[i]['machine'] for i in members}), 'jobs': sorted(members)})
    out.sort(key=lambda p: (-len(p['jobs']), p['cause']))
    return out
