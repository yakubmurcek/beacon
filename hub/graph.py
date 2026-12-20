# pyright: strict
"""The system graph: every machine, every job on it and the workflow each job serves, built live (/api/graph).

Jobs label themselves where they are defined (collector/host.py "Beacon labels": a [X-Beacon] section in a systemd
unit, an XBeacon dict in a launchd plist, an X-Beacon line in a Windows task). The collectors report those labels
with each job, so this graph is read from what really runs; no list of jobs is kept here or anywhere else.
The workflow registry adds only what a job cannot say about itself: a workflow's title and purpose.

  machines    [{id, state, online}]
  workflows   [{id, title, purpose, state, machines, jobs, failing}]   state: ok | bad | asleep
  jobs        [{id, machine, name, title, workflow, status, last_run, next_run, why}]
  edges       [{from, to}]   job → job, from each job's `next` label
  unlabelled  [job id]       his own jobs with no label: drawn as not on the map yet, so a new job is seen at once
  dangling    [{from, to}]   a `next` that names no job Beacon sees
  problems    one per workflow with failing jobs (the jobs of one cause fail together), worst first
"""
from typing import Any, cast

Obj = dict[str, Any]
BAD = {'failed', 'overdue', 'gone'}


def as_dict(v: object) -> Obj:
    return cast('Obj', v) if isinstance(v, dict) else {}


def as_list(v: object) -> list[Any]:
    return cast('list[Any]', v) if isinstance(v, list) else []


def job_id(machine: str, name: str) -> str:
    return f'{machine}:{name}'


def resolve(target: str, machine: str, by_name: dict[str, list[str]], ids: set[str]) -> str | None:
    """A `next` label as a job id: `box:job` as written, else the job of that name on the same box, else the only one."""
    if ':' in target and target in ids:
        return target
    same = job_id(machine, target)
    if same in ids:
        return same
    found = by_name.get(target) or []
    return found[0] if len(found) == 1 else None


def build(machines: list[Obj], registry: Obj) -> Obj:
    meta = {str(as_dict(w).get('name')): as_dict(w) for w in as_list(registry.get('workflow'))}
    boxes: list[Obj] = []
    jobs: list[Obj] = []
    unlabelled: list[str] = []
    asleep: set[str] = set()
    for m in machines:
        box = str(m.get('machine') or '')
        if not box:
            continue
        boxes.append({'id': box, 'state': m.get('state'), 'online': m.get('online')})
        if m.get('state') in ('asleep', 'offline'):
            asleep.add(box)
        for j in map(as_dict, as_list(m.get('jobs'))):
            name = str(j.get('name') or '')
            if not name:
                continue
            label = as_dict(j.get('beacon'))
            if not label.get('workflow'):
                if j.get('own', True) and j.get('status') != 'gone':
                    unlabelled.append(job_id(box, name))
                continue
            jobs.append({'id': job_id(box, name), 'machine': box, 'name': name,
                         'title': label.get('title') or name, 'workflow': str(label['workflow']),
                         'next': [str(n) for n in as_list(label.get('next'))],
                         'status': j.get('status'), 'last_run': j.get('last_run'), 'next_run': j.get('next_run'),
                         'why': j.get('why')})
    ids = {j['id'] for j in jobs}
    by_name: dict[str, list[str]] = {}
    for j in jobs:
        by_name.setdefault(j['name'], []).append(j['id'])
    edges: list[Obj] = []
    dangling: list[Obj] = []
    for j in jobs:
        for target in j.pop('next'):
            to = resolve(target, j['machine'], by_name, ids)
            (edges if to else dangling).append({'from': j['id'], 'to': to or target})
    workflows: dict[str, Obj] = {}
    for j in jobs:
        w = workflows.setdefault(j['workflow'], {'id': j['workflow'], 'jobs': [], 'machines': [], 'failing': []})
        w['jobs'].append(j['id'])
        if j['machine'] not in w['machines']:
            w['machines'].append(j['machine'])
        if j['status'] in BAD:
            w['failing'].append(j['id'])
    for w in workflows.values():
        info = meta.get(w['id'], {})
        w['title'] = str(info.get('title') or w['id'])
        w['purpose'] = str(info['purpose']) if info.get('purpose') else None
        w['state'] = 'bad' if w['failing'] else 'asleep' if set(w['machines']) <= asleep else 'ok'
    problems = [{'workflow': w['id'], 'title': w['title'], 'machines': sorted({i.split(':', 1)[0] for i in w['failing']}),
                 'jobs': w['failing']} for w in workflows.values() if w['failing']]
    problems.sort(key=lambda p: (-len(p['jobs']), p['workflow']))
    return {'machines': boxes, 'workflows': sorted(workflows.values(), key=lambda w: w['id']), 'jobs': jobs,
            'edges': edges, 'unlabelled': sorted(unlabelled), 'dangling': dangling, 'problems': problems}
