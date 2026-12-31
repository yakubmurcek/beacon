# pyright: strict
"""Setup parts: what the owner's machine setup can give each machine, and which of it is on (Machines > Setup).

The list is the owner's, never Beacon's: the [[part]] tables of the workflow registry (hub/flows.py reads the file), the
same ones the setup's own installer reads. Per part: id, title, group, icon, gives, `workflows` (whose jobs prove it is
on), `machines` (where it exists when no job can prove it), `add` {machine: command}, `after`, `undo`. [prepare] holds, per
machine, what a fresh one needs before any `add`; the page copies both as one command.

A part's state on a machine is read from the jobs that machine reports, never typed in:
  on       its job is there, or the part itself said it was used lately (`used_at`)
  failing  its job is there and broken (`why`)
  off      the machine reports, the job is not there
  unknown  nobody can say: the machine sends no reports, or the part has no job to look at. What a silent machine sent
           last is not used: it may have been reset since (2026-12-31, the owner's Mac)

POST /api/setup/used (the agents' token) {"machine", "part"}: a part with no job, on a machine with no collector, says it
was just used. Names as in the registry; the time is the hub's. Kept: machine, part, time (class Used), no table.
"""
import json
import logging
import threading
import time
from collections.abc import Iterator
from fnmatch import fnmatchcase
from typing import cast

from eventscout import whole
from flows import BAD, Obj, as_dict, as_list, settings, text, unit_of

ABSENT = {'gone', 'moved'}  # listed once, not there now
LATELY = 30 * 86400  # a part used within this counts as on; after that nobody can say
AGAIN = 60           # a second use this soon is not written again
log = logging.getLogger('hub.parts')


def units(wf: Obj, machine: str) -> list[str]:
    """The jobs that stand for a workflow on one machine: its own list ("name" or "machine:name") and its check's."""
    home = str(wf.get('machine') or '')
    listed = [str(j).rpartition(':') for j in as_list(wf.get('jobs'))]
    unit = unit_of({}, wf) if home == machine else None
    return [name for box, _, name in listed if (box or home) == machine] + ([unit] if unit else [])


def homes(wf: Obj) -> set[str]:
    """Every registry machine a workflow runs on."""
    boxes = {str(j).rpartition(':')[0] for j in as_list(wf.get('jobs'))} - {''}
    return boxes | ({str(wf['machine'])} if wf.get('machine') else set())


def reports(box: Obj) -> bool:
    return bool(box.get('online') and box.get('seen_at') and box.get('jobs'))


def state(names: list[str], box: Obj) -> Obj:
    """{'state', 'why'} of a part on one machine from the jobs that stand for it there."""
    if not reports(box) or not names:
        return {'state': 'unknown', 'why': None}
    jobs = [as_dict(j) for j in as_list(box.get('jobs')) if as_dict(j).get('status') not in ABSENT | {None}]
    mine = [j for j in jobs if any(fnmatchcase(str(j.get('name')), n) for n in names)]
    bad = next((j for j in mine if j.get('status') in BAD), None)
    if bad:
        return {'state': 'failing', 'why': text(bad.get('why'))}
    return {'state': 'on' if mine else 'off', 'why': None}


def places(doc: Obj) -> Iterator[tuple[str, Obj, list[str]]]:
    """(registry machine, part, the jobs that stand for it there) for every place a part exists."""
    flows = {str(as_dict(w).get('name')): as_dict(w) for w in as_list(doc.get('workflow'))}
    for p in map(as_dict, as_list(doc.get('part'))):
        wfs = [flows.get(str(n), {}) for n in as_list(p.get('workflows'))]
        named = [str(m) for m in (*as_list(p.get('machines')), *as_dict(p.get('add')))]
        for m in sorted({*named, *(box for w in wfs for box in homes(w))}):
            yield m, p, [n for w in wfs for n in units(w, m)]


class Used:
    """When a part last said it was used: {registry machine: {part: epoch}} in one small file by the hub's database."""

    def __init__(self, path: str) -> None:
        self.path, self.lock = path, threading.Lock()

    def read(self) -> dict[str, dict[str, float]]:
        try:
            with open(self.path, encoding='utf-8') as f:
                kept = as_dict(json.load(f))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as e:  # a broken file is nothing known; the next use writes it new
            log.warning('setup parts used: %s', e)
            return {}
        return {m: {p: float(cast(float, t)) for p, t in as_dict(ps).items() if isinstance(t, int | float)}
                for m, ps in kept.items()}

    def save(self, doc: Obj, body: Obj, now: float | None = None) -> Obj:
        """One use. Only a part the registry has on that machine is taken, so the file can't grow past the registry."""
        now = time.time() if now is None else now
        machine, part = body.get('machine'), body.get('part')
        if not any(m == machine and p.get('id') == part for m, p, _ in places(doc)):
            raise ValueError('expected {"machine", "part"}: a part the setup list has on that machine')
        with self.lock:
            kept = self.read()
            mine = kept.setdefault(str(machine), {})
            if not 0 <= now - mine.get(str(part), 0) < AGAIN:
                mine[str(part)] = round(now)
                whole(self.path, kept)
        return {'ok': True}


def build(doc: Obj, machines: list[Obj], alias: dict[str, str] | None = None,
          used: dict[str, dict[str, float]] | None = None, now: float | None = None) -> list[Obj]:
    """[{machine, label, role, os, reports, seen_at, parts: [...]}] for every machine a part exists on: the ones a part
    can be added to first (on or not: a machine keeps its place), then the ones that report, then by name."""
    names = alias if alias is not None else {str(k): str(v) for k, v in as_dict(settings().get('machines')).items()}
    now = time.time() if now is None else now
    boxes = {str(m.get('machine')): m for m in machines}
    prepare = as_dict(doc.get('prepare'))
    out: dict[str, Obj] = {}
    for m, p, jobs in places(doc):
        box, add = boxes.get(names.get(m, m), {}), as_dict(p.get('add')).get(m)
        os_name = as_dict(box.get('tailscale')).get('os') or as_dict(box.get('versions')).get('os')
        row = out.setdefault(m, {'machine': names.get(m, m), 'label': m.capitalize() if m in names else m,
                                 'role': text(box.get('role')), 'os': text(os_name),
                                 'reports': reports(box), 'seen_at': box.get('seen_at'), 'parts': []})
        is_on = state(jobs, box)
        used_at = (used or {}).get(m, {}).get(str(p.get('id')))
        if used_at and now - used_at < LATELY and is_on['state'] == 'unknown':  # a machine that reports knows better
            is_on = {'state': 'on', 'why': None}
        command = ' && '.join(str(c) for c in (prepare.get(m), add) if c) if add else None
        row['parts'].append({**{k: text(p.get(k)) for k in ('id', 'title', 'group', 'icon', 'gives')}, **is_on,
                             'used_at': used_at, 'add': command, 'after': text(p.get('after')) if command else None,
                             'undo': text(p.get('undo')) if command else None})
    return sorted(out.values(), key=lambda r: (not any(p['add'] for p in r['parts']), not r['reports'], r['label']))
