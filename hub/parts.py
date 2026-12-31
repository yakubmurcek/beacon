# pyright: strict
"""Setup parts: what the owner's machine setup can give each machine, and which of it is on (Machines > Setup).

The list is the owner's, never Beacon's: the [[part]] tables of the workflow registry (hub/flows.py reads the file), the
same ones the setup's own installer reads. Per part: id, title, group, icon, gives, `workflows` (whose jobs prove it is
on), `machines` (where it exists when no job can prove it), `add` {machine: command}, `after`, `undo`. [prepare] holds, per
machine, what a fresh one needs before any `add`; the page copies both as one command.

A part's state on a machine is read from the jobs that machine reports, never typed in:
  on       its job is there           failing  its job is there and broken (`why`)
  off      the machine reports, the job is not there
  unknown  nobody can say: the machine sends no reports, or the part has no job to look at. What a silent machine sent
           last is not used: it may have been reset since (2026-12-31, the owner's Mac)
"""
from fnmatch import fnmatchcase

from flows import BAD, Obj, as_dict, as_list, settings, text, unit_of

ORDER = {'failing': 0, 'off': 1, 'unknown': 2, 'on': 3}
ABSENT = {'gone', 'moved'}  # listed once, not there now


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


def build(doc: Obj, machines: list[Obj], alias: dict[str, str] | None = None) -> list[Obj]:
    """[{machine, label, role, os, reports, seen_at, parts: [...]}] for every machine a part exists on: the ones with
    something to add first, then the ones that report, then by name."""
    names = alias if alias is not None else {str(k): str(v) for k, v in as_dict(settings().get('machines')).items()}
    flows = {str(as_dict(w).get('name')): as_dict(w) for w in as_list(doc.get('workflow'))}
    boxes = {str(m.get('machine')): m for m in machines}
    prepare = as_dict(doc.get('prepare'))
    out: dict[str, Obj] = {}
    for p in map(as_dict, as_list(doc.get('part'))):
        wfs = [flows.get(str(n), {}) for n in as_list(p.get('workflows'))]
        add, first = as_dict(p.get('add')), [str(m) for m in as_list(p.get('machines'))]
        for m in sorted({*first, *add, *(box for w in wfs for box in homes(w))}):
            box = boxes.get(names.get(m, m), {})
            row = out.setdefault(m, {'machine': names.get(m, m), 'label': m.capitalize() if m in names else m,
                                     'role': text(box.get('role')),
                                     'os': text(as_dict(box.get('tailscale')).get('os')
                                                or as_dict(box.get('versions')).get('os')),
                                     'reports': reports(box), 'seen_at': box.get('seen_at'), 'parts': []})
            is_on = state([n for w in wfs for n in units(w, m)], box)
            command = ' && '.join(str(c) for c in (prepare.get(m), add[m]) if c) if m in add else None
            row['parts'].append({**{k: text(p.get(k)) for k in ('id', 'title', 'group', 'icon', 'gives')}, **is_on,
                                 'add': command, 'after': text(p.get('after')) if command else None,
                                 'undo': text(p.get('undo')) if command else None})
    return sorted(out.values(), key=lambda r: (not any(p['add'] and p['state'] != 'on' for p in r['parts']),
                                               not r['reports'], r['label']))
