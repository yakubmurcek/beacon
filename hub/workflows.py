# pyright: strict
"""Every automation as one flow: the workflows registry joined with the machines' live job status.

The single source of truth for what runs for the owner is a TOML registry kept in the machine-setup repo
(settings `workflows.registry`, default ~/projects/linux-setup/workflows/registry.toml). Each entry names its
machine, trigger, parts, outputs and how it is checked; this module reads it as data, never runs its checks.

Live status comes from the machines view (hub/machines.py), joined by the registry's `check`:
  systemd unit `x.service` / `x.timer` -> job id `systemd:x`; launchd label -> `launchd:<label>`;
  schtask name -> `schtask:<name>`. Other check kinds (cmd, http, manual) have no live status here: "not watched".
Registry machine names differ from the hub's on some boxes; settings `workflows.machines` maps them
(e.g. {"mac": "notebook"}). A job not found on its own machine is looked up by id on every machine.

Links between workflows: a part written `→ name …`, and any registry name that appears in `outputs`. A flow is one
workflow with everything upstream and downstream of it (not its siblings), drawn in order from the first trigger.
"""
import logging
import os
import re
import threading
import tomllib
from typing import Any, Protocol, cast

from settings import CONFIG

Entry = dict[str, Any]  # one [[workflow]] of the registry, as TOML gave it
Job = dict[str, Any]    # one job of the machines view
Jobs = tuple[dict[tuple[str, str], Job], dict[str, list[tuple[str, Job]]]]


class MachinesView(Protocol):
    def view(self) -> dict[str, Any]: ...


log = logging.getLogger('beacon.workflows')

SETTINGS = cast('dict[str, Any]', CONFIG.get('workflows') or {})
REGISTRY = os.path.expanduser(str(SETTINGS.get('registry') or '~/projects/linux-setup/workflows/registry.toml'))
MACHINE_NAMES = cast('dict[str, str]', SETTINGS.get('machines') or {})
MAX_STEPS = 12
TONE = {'ok': 'good', 'running': 'good', 'failed': 'bad', 'overdue': 'bad', 'gone': 'bad',
        'never': 'warn', 'unknown': 'warn', 'moved': 'warn', 'off': '', 'unwatched': '', 'missing': 'warn'}


def job_id(raw: object) -> str | None:
    """The machines view's job id for a registry check, or None when the check is not a job the hub sees."""
    if not isinstance(raw, dict):
        return None
    check = cast('dict[str, Any]', raw)
    t = check.get('type')
    if t == 'systemd' and check.get('unit'):
        return 'systemd:' + re.sub(r'\.(service|timer)$', '', str(check['unit']))
    if t == 'launchd' and check.get('label'):
        return 'launchd:' + str(check['label'])
    if t == 'schtask' and (check.get('name') or check.get('task')):
        return 'schtask:' + str(check.get('name') or check.get('task')).lstrip('\\')
    return None


def clean(w: Entry) -> Entry:
    """One entry with the fields the flow reads in the shape it reads them: a typo in the registry must not break Labs."""
    parts = cast('object', w.get('parts'))
    return {**w, 'name': str(w['name']),
            'parts': [str(p) for p in cast('list[object]', parts)] if isinstance(parts, list) else []}


class Workflows:
    def __init__(self, machines: MachinesView | None = None, path: str | None = None):
        self.machines = machines
        self.path = path or REGISTRY
        self.lock = threading.Lock()
        self.loaded: tuple[float | None, list[Entry]] = (None, [])  # (mtime, entries)

    def entries(self) -> list[Entry]:
        """The registry's [[workflow]] entries, re-read when the file changes; [] when it is missing or broken."""
        try:
            mtime = os.path.getmtime(self.path)
        except OSError:
            return []
        with self.lock:
            if self.loaded[0] == mtime:
                return self.loaded[1]
            try:
                with open(self.path, 'rb') as f:
                    raw = cast('list[object]', tomllib.load(f).get('workflow') or [])
                items = [clean(cast('Entry', w)) for w in raw if isinstance(w, dict) and cast('Entry', w).get('name')]
            except (OSError, ValueError) as e:  # TOMLDecodeError is a ValueError
                log.warning('registry unreadable: %s', e)
                items = []
            self.loaded = (mtime, items)
            return items

    def names(self) -> list[str]:
        return [str(w['name']) for w in self.entries()]

    def index(self) -> str:
        """One short line per workflow for the model: name (machine): what it does → the workflows it feeds."""
        entries = self.entries()
        nxt = self.links(entries)
        out: list[str] = []
        for w in entries:
            purpose = re.sub(r'\s+', ' ', str(w.get('purpose') or '')).strip()
            feeds = ' → ' + ', '.join(nxt[w['name']]) if nxt.get(w['name']) else ''
            out.append(f"{w['name']} ({w.get('machine', '?')}): {purpose[:60]}{feeds}")
        return '\n'.join(out)

    # ------------------------------------------------------------ live status

    def jobs(self) -> Jobs:
        """{(machine, job id): job} and {job id: [(machine, job)]} from the machines view."""
        by_machine: dict[tuple[str, str], Job] = {}
        by_id: dict[str, list[tuple[str, Job]]] = {}
        if not self.machines:
            return by_machine, by_id
        try:
            view = self.machines.view()
        except Exception:
            log.exception('machines view failed')
            return by_machine, by_id
        for m in cast('list[dict[str, Any]]', view.get('machines') or []):
            name = str(m.get('machine'))
            for j in cast('list[Job]', m.get('jobs') or []):
                if j.get('id'):
                    jid = re.sub(r'^schtask:\\+', 'schtask:', str(j['id']))  # Windows task paths start with a backslash
                    by_machine[(name, jid)] = j
                    by_id.setdefault(jid, []).append((name, j))
        return by_machine, by_id

    @staticmethod
    def status(w: Entry, jobs: Jobs) -> dict[str, Any]:
        by_machine, by_id = jobs
        if str(w.get('state') or '') == 'off':
            return {'status': 'off', 'why': str(w.get('off_reason') or '')[:160]}
        jid = job_id(w.get('check'))
        if not jid:
            return {'status': 'unwatched'}
        machine = str(w.get('machine') or '')
        j = by_machine.get((MACHINE_NAMES.get(machine, machine), jid))
        if j is None and len(by_id.get(jid) or []) == 1:
            j = by_id[jid][0][1]
        if j is None:
            return {'status': 'missing'}
        out: dict[str, Any] = {'status': j.get('status') or 'unknown'}
        for k in ('last_run', 'next_run'):
            if isinstance(j.get(k), (int, float)):
                out[k] = round(j[k])
        if out['status'] in ('failed', 'overdue', 'gone') and j.get('why'):
            out['why'] = str(j['why'])[:160]
        return out

    # ------------------------------------------------------------ the flow

    @staticmethod
    def links(entries: list[Entry]) -> dict[str, list[str]]:
        """{name: [next names]} from `→ name` parts and registry names named in outputs."""
        names = {str(w['name']) for w in entries}
        out: dict[str, list[str]] = {}
        for w in entries:
            nxt: list[str] = []
            for p in cast('list[object]', w.get('parts') or []):
                m = re.match(r'\s*→\s*([\w.-]+)', str(p))
                if m and m.group(1) in names:
                    nxt.append(m.group(1))
            outputs = str(w.get('outputs') or '')
            for n in names:
                if n != w['name'] and re.search(r'(?<![\w./-])' + re.escape(n) + r'(?![\w-])', outputs):
                    nxt.append(n)
            out[w['name']] = list(dict.fromkeys(x for x in nxt if x != w['name']))
        return out

    def flow(self, name: object) -> dict[str, Any]:
        """The connected pipeline around one workflow, steps in order, each with its machine and live status."""
        entries = self.entries()
        by_name = {w['name']: w for w in entries}
        if not isinstance(name, str) or name not in by_name:
            return {'kind': 'flow', 'steps': [], 'missing': str(name or ''), 'count': 0}
        nxt = self.links(entries)
        prev: dict[str, list[str]] = {}
        for a, bs in nxt.items():
            for b in bs:
                prev.setdefault(b, []).append(a)
        # what feeds it (all the way up) and what it feeds (all the way down), never the siblings that merely share a
        # step further on: a search index fed by a dozen workflows must not pull all of them into one pipeline
        seen = [name]
        for graph in (prev, nxt):
            todo = list(graph.get(name, []))
            while todo and len(seen) < MAX_STEPS:
                n = todo.pop(0)
                if n not in seen:
                    seen.append(n)
                    todo += graph.get(n, [])
        order = self.order(seen, nxt)
        jobs = self.jobs()
        steps: list[dict[str, Any]] = []
        for n in order:
            w = by_name[n]
            parts = [str(p) for p in cast('list[object]', w.get('parts') or [])][:10]
            steps.append({'name': n, 'machine': str(w.get('machine') or ''), 'purpose': str(w.get('purpose') or ''),
                          'trigger': str(w.get('trigger') or ''), 'parts': parts,
                          'outputs': str(w.get('outputs') or ''),
                          'next': [x for x in nxt.get(n, []) if x in seen], **self.status(w, jobs)})
        for s in steps:
            s['tone'] = TONE.get(s['status'], 'warn')
        return {'kind': 'flow', 'focus': name, 'steps': steps, 'count': len(steps),
                'problems': sum(s['tone'] in ('bad', 'warn') for s in steps)}

    @staticmethod
    def order(names: list[str], nxt: dict[str, list[str]]) -> list[str]:
        """Upstream first: a topological order of the subgraph, ties kept in discovery order; cycles fall back to it."""
        inside = set(names)
        indeg = {n: 0 for n in names}
        for n in names:
            for x in nxt.get(n, []):
                if x in inside:
                    indeg[x] += 1
        out: list[str] = []
        ready = [n for n in names if indeg[n] == 0]
        while ready:
            n = ready.pop(0)
            out.append(n)
            for x in nxt.get(n, []):
                if x in inside:
                    indeg[x] -= 1
                    if indeg[x] == 0:
                        ready.append(x)
        return out + [n for n in names if n not in out]

    def overview(self) -> dict[str, Any]:
        """Every workflow with its status, problems first: the list the model reads to find one."""
        jobs = self.jobs()
        items: list[dict[str, str]] = []
        for w in self.entries():
            st = self.status(w, jobs)
            tone = TONE.get(str(st['status']), 'warn')
            items.append({'title': w['name'], 'sub': f"{w.get('machine', '?')} · {st['status']}"
                          + (f" · {st['why']}" if st.get('why') else ''), 'tone': tone})
        rank = {'bad': 0, 'warn': 1, 'good': 2, '': 3}
        items.sort(key=lambda x: rank.get(x['tone'], 3))
        return {'kind': 'items', 'items': items, 'count': len(items),
                'problems': sum(x['tone'] in ('bad', 'warn') for x in items)}
