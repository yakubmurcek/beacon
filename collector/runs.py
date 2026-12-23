# pyright: strict
"""Each background job's last runs and the end of what they wrote, from what this machine already keeps.

  Linux    systemd's journal: one run per invocation, its start, length, result and output
  macOS    launchd keeps only a run counter and the last exit code, so a run is written down when the counter moves
           (collector/host.py), with what the job's log file gained since; no length
  Windows  the last start and result code of each task, written down when they move; its output is not kept anywhere

Read on the machine, secrets hidden here (hub/jobruns.py hide) before anything is sent, then pushed once with the
normal report as `host.job_runs` {job name: [runs]}. A run stays pending until the hub says it has it (sent()), so a
push that fails, or a hub too old to know about runs, loses nothing. Each scan reads a few jobs only (PER_SCAN, the
failed ones first), and one that runs every minute is read every EVERY seconds, not every scan."""
from __future__ import annotations  # the Mac's own Python is 3.9

import json
import os
import re
import subprocess
import sys
from typing import Any, cast

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'hub'))
from jobruns import KEEP, cap, hide, reason

Obj = dict[str, Any]
PER_SCAN = 6            # jobs whose journal is read per scan (about 0.1-0.4 s each)
EVERY = 600              # seconds between two reads of the same job, unless its state changed
JOURNAL_LINES = 1500     # of one unit, newest first
SEND_MAX = 1024 * 1024   # bytes of runs waiting to go out; the rest waits for the next scan
LOG_TAIL = 16 * 1024     # of a launchd log
# systemd's own message ids for a unit's life (systemd.journal-fields, sd-messages.h)
STARTING, STARTED = '7d4958e842da4a758f6c1cdc7b36dcc5', '39f53479d3a045ac8e11786248231fbf'
FAILED, JOB_FAILED = 'd9b373ed55a64feb8242e02dbe79a49c', 'be02cf6855d2428ba40df7e9d022f03d'
ENDED = '7ad2d189f7e94e70a38c781354912448'   # deactivated successfully
USED = 'ae8f7b866b0347b9af31fe1c80b127c0'    # consumed CPU time
FIELDS = 'MESSAGE,MESSAGE_ID,INVOCATION_ID,_SYSTEMD_INVOCATION_ID,_SOURCE_REALTIME_TIMESTAMP'


def journal(unit: str) -> list[Obj]:
    """The unit's newest journal entries, oldest first; [] when it can't be read."""
    try:
        text = subprocess.run(['journalctl', '-u', unit, '-r', '-n', str(JOURNAL_LINES), '-o', 'json',
                               '--output-fields=' + FIELDS, '--no-pager', '-q'],
                              capture_output=True, text=True, timeout=20, errors='replace', check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    out: list[Obj] = []
    for line in text.splitlines():
        try:
            got: object = json.loads(line)
        except ValueError:
            continue
        if isinstance(got, dict):
            out.append(cast(Obj, got))
    return out[::-1]


def said(v: object) -> str:
    """A journal MESSAGE as text: binary output comes as a list of bytes, colours are dropped."""
    if isinstance(v, list):
        v = bytes(b for b in cast(list[Any], v) if isinstance(b, int) and 0 <= b < 256).decode('utf-8', 'replace')
    return re.sub(r'\x1b\[[0-9;?]*[A-Za-z]', '', str(v or ''))


def from_journal(entries: list[Obj]) -> list[Obj]:
    """Journal entries (oldest first) as runs, oldest first. The oldest one is left out when its start was cut off."""
    runs: dict[str, Obj] = {}
    for e in entries:
        inv = str(e.get('INVOCATION_ID') or e.get('_SYSTEMD_INVOCATION_ID') or '')
        stamp = str(e.get('_SOURCE_REALTIME_TIMESTAMP') or e.get('__REALTIME_TIMESTAMP') or '')
        if not inv or not stamp.isdigit():
            continue
        t = int(stamp) / 1e6
        r = runs.setdefault(inv, {'id': inv[:12], 'at': t, 'end': None, 'ok': None, 'whole': False, 'lines': []})
        mid = str(e.get('MESSAGE_ID') or '')
        if mid == STARTING:
            r.update(at=t, whole=True)
        elif mid in (FAILED, JOB_FAILED):
            r.update(ok=False, end=r['end'] or t)
            if mid == FAILED:
                r['lines'].append(said(e.get('MESSAGE')))
        elif mid == ENDED:
            r.update(ok=True, end=t)
        elif mid not in (STARTED, USED):
            r['lines'] += said(e.get('MESSAGE')).split('\n')
    out = list(runs.values())
    if len(out) > 1 and not out[0]['whole']:
        out = out[1:]
    return [finish(r) for r in out[-KEEP:]]


def finish(r: Obj) -> Obj:
    """A run as it is sent: capped, secrets hidden, with its reason when it failed."""
    lines = hide('\n'.join(r['lines'])).split('\n') if r['lines'] else []
    kept, cut = cap(lines)
    end = r.get('end')
    return {'id': r['id'], 'at': round(r['at']), 'seconds': round(end - r['at'], 1) if end else None, 'ok': r['ok'],
            'why': reason(lines) if r['ok'] is False else None, 'lines': kept, 'cut': cut}


def observe(cache: Obj, name: str, run: Obj, log: str | None = None) -> None:
    """A run on a scheduler that keeps no history: new when its mark (run counter or start time) moved. run: {'mark',
    'at', 'ok', 'why'}; the marks are kept in the collector's cache."""
    book = cast(Obj, cache.setdefault('runs_read', {}))
    old = cast(Obj, book.get(name) or {})
    if run['mark'] is None or run['at'] is None or old.get('mark') == run['mark']:
        return
    try:
        size = os.path.getsize(log) if log else 0
    except OSError:
        log, size = None, 0
    book[name] = {'mark': run['mark'], 'size': size}
    had = int(old.get('size') or 0)
    start = max(0, size - LOG_TAIL)
    if old and start < had <= size:
        start = had  # only what this run (or the few since the last scan) added
    got = finish({'id': f"r{round(run['at'])}", 'at': run['at'], 'end': None, 'ok': run['ok'], 'lines': read(log, start)})
    if not run['ok']:
        got['why'] = got['why'] or (hide(str(run['why'])) if run['why'] else None)
    add(cast(Obj, cache.setdefault('runs_out', {})), name, [got])


def read(path: str | None, start: int) -> list[str]:
    if not path:
        return []
    try:
        with open(path, 'rb') as f:
            f.seek(start)
            return f.read(LOG_TAIL).decode('utf-8', 'replace').splitlines()
    except OSError:
        return []


def gather(cache: Obj, jobs: list[Obj], now: float) -> None:
    """Read the journal of the few Linux jobs that most need it and put their new runs in cache['runs_out']."""
    out = cast(Obj, cache.setdefault('runs_out', {}))
    book = cast(Obj, cache.setdefault('runs_read', {}))
    live = {str(j.get('name')) for j in jobs}
    for gone in [k for k in book if k not in live]:
        del book[gone]
    due: list[tuple[int, float, Obj]] = []
    for j in jobs:
        ran = j.get('last_run') or j.get('last_start')
        if not ran or not str(j.get('id')).startswith('systemd:') or str(j.get('name')).endswith('.socket'):
            continue
        had = cast(Obj, book.get(str(j['name'])) or {})
        moved = had.get('sig') != [j.get('last_run'), j.get('last_start'), j.get('state')]
        if moved and (had.get('state') != j.get('state') or now - float(had.get('at') or 0) >= EVERY):
            due.append((0 if j.get('state') == 'failed' else 1 if j.get('own') else 2, float(had.get('at') or 0), j))
    due.sort(key=lambda x: x[:2])
    for _, _, j in due[:PER_SCAN]:
        name = str(j['name'])
        if len(json.dumps(out)) > SEND_MAX:
            break
        had = cast(Obj, book.get(name) or {})
        known = set(cast(list[str], had.get('ids') or []))
        runs = from_journal(journal(name + '.service'))
        add(out, name, [r for r in runs if r['id'] not in known])
        book[name] = {'sig': [j.get('last_run'), j.get('last_start'), j.get('state')], 'state': j.get('state'), 'at': now,
                      'ids': [r['id'] for r in runs if r['ok'] is not None]}


def add(out: Obj, name: str, runs: list[Obj]) -> None:
    """Runs waiting for the hub, a newer copy of the same run in place of the old one."""
    if runs:
        have = {str(r['id']): r for r in cast(list[Obj], out.get(name) or [])} | {str(r['id']): r for r in runs}
        out[name] = list(have.values())[-KEEP:]


def sent(cache_path: str) -> None:
    """The hub took this report's runs: they no longer wait."""
    try:
        # NOSONAR(S8707) on the next line: beside the operator's own --state file
        with open(cache_path, encoding='utf-8') as f:  # NOSONAR
            cache = cast(Obj, json.load(f))
        if not cache.pop('runs_out', None):
            return
        # NOSONAR(S8707) on the next line: beside the operator's own --state file
        with open(cache_path + '.tmp', 'w', encoding='utf-8') as f:  # NOSONAR
            json.dump(cache, f)
        # NOSONAR(S8707) on the next line: beside the operator's own --state file
        os.replace(cache_path + '.tmp', cache_path)  # NOSONAR
    except (OSError, ValueError):
        pass  # they go out once more, and the hub keeps one copy
