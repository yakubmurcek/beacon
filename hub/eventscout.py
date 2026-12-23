# pyright: strict
"""The networking scout at http://beacon/events: what each weekly run really did and which events it found.

The scout is a weekly job on the home server (outside this repo): two model runs look for in-person events apart from
each other, a third merges and scores them, and plain code checks the links, remembers last run's events and picks the
best new ones for the phone. When it is done it posts the run here; the page replays it.

POST /api/eventscout (TASKS_TOKEN): one run, {"at": local ISO time, "events": [...], "trace": {"agents": [...]},
     "found": {"a": 14, "b": 18}, "missing": [], "picks": [...], "sent": [...], "pinged": bool, "failed": reason | null,
     "tries": [{"name": "a", "try": 1, "seconds": 600, "cost": 1.6 | null (list price, $), "result": "ok" | why not}]}.
     The same `at` again replaces that run, so a retry never makes a double.
GET  /api/eventscout[?run=<id>]: {"runs": [numbers per run, newest first], "run": one whole run (the newest that brought
     a list, or the asked one), "job": the job's live state}. It says where he plans to be: his login or the token only.

Runs are JSON files in the hub's data folder (`eventscout/<id>.json`), no table: a run is written once and read whole.
"""
import datetime
import json
import logging
import os
import re
import sqlite3
import zoneinfo
from collections import Counter
from typing import Any, cast

from settings import TIMEZONE

log = logging.getLogger('beacon.eventscout')
Obj = dict[str, Any]

JOB = 'event-scout'          # the job's name as the machines report it (hub/machines.py)
LATE_DAYS = 8                # it runs weekly: a newest run older than this means a missed week
GOOD = 6                     # the scout's own bar for the phone
RUN_ID = re.compile(r'\d{4}-\d\d-\d\dT\d\d-\d\d-\d\d')
WEB = re.compile(r'https?://[^\s/]', re.IGNORECASE)  # http(s) only, so a row's link never runs script
ACCESS = ('open', 'waitlist', 'closed', 'unknown')
LINKS = ('ok', 'blocked', 'dead', 'unknown')
AGENTS = ('a', 'b', 'lead')
KINDS = ('search', 'open', 'read')
DAYS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')


def obj(v: object) -> Obj:
    return cast(Obj, v) if isinstance(v, dict) else {}


def rows(v: object) -> list[Any]:
    return cast(list[Any], v) if isinstance(v, list) else []


def line(v: object, most: int = 300) -> str:
    return ' '.join(str(v if v is not None else '').split())[:most]


def score(v: object) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 1 <= v <= 10:
        raise ValueError(f'score {v!r} is not 1-10')
    return round(v)


def stamp(v: object) -> float:
    """A transcript's UTC time as epoch seconds."""
    return datetime.datetime.fromisoformat(str(v).replace('Z', '+00:00')).timestamp()


def epoch(at: str) -> float:
    """The scout writes its own local time without an offset, whatever clock the hub's box runs on."""
    return datetime.datetime.fromisoformat(at).replace(tzinfo=zoneinfo.ZoneInfo(TIMEZONE)).timestamp()


def event(raw: object, i: int) -> Obj:
    """One event in the shape the page relies on; ValueError when it is no event."""
    e = obj(raw)
    title, url, start = line(e.get('title')), line(e.get('url'), 2000), str(e.get('start') or '')
    if not title or not WEB.match(url):
        raise ValueError(f'event {i} has no title or link')
    datetime.datetime.fromisoformat(start)
    series = e.get('series')
    return {'title': title, 'url': url, 'start': start, 'city': line(e.get('city'), 80) or '?',
            'price': line(e.get('price'), 120),
            'why': line(e.get('why')), 'clients': score(e.get('clients')), 'job': score(e.get('job')),
            'access': e['access'] if e.get('access') in ACCESS else 'unknown', 'note': line(e.get('access_note')),
            'link': e['link'] if e.get('link') in LINKS else 'unknown',
            'found_by': [k for k in ('a', 'b') if k in rows(e.get('found_by'))],
            'remembered': e.get('remembered') is True,
            'series': series if isinstance(series, int) and not isinstance(series, bool) and 0 <= series < i else None}


def agent(raw: object) -> Obj | None:
    """One model run's trace, or None when it is not one of the three or has no times."""
    a = obj(raw)
    try:
        start, end = stamp(a.get('start')), stamp(a.get('end'))
        steps = [[stamp(s.get('t')), s['kind'], line(s.get('what'), 160)]
                 for s in map(obj, rows(a.get('steps'))) if s.get('kind') in KINDS]
    except ValueError:
        return None
    if a.get('name') not in AGENTS or end < start:
        return None
    model = line(a.get('model'), 60)
    return {'name': a['name'], 'model': '' if model.startswith('<') else model, 'start': start, 'end': end, 'steps': steps,
            'sites': [line(s, 120) for s in rows(a.get('sites'))], 'tokens': int(a.get('tokens_out') or 0)}


def attempt(raw: object) -> Obj | None:
    """One try of one model run: how long, what it cost at list price (None: it was stopped and did not say), how it ended."""
    t = obj(raw)
    cost = t.get('cost')
    if t.get('name') not in AGENTS:
        return None
    return {'name': t['name'], 'try': int(t.get('try') or 1), 'seconds': int(t.get('seconds') or 0),
            'cost': float(cost) if isinstance(cost, (int, float)) else None, 'result': line(t.get('result'), 80)}


def normal(body: object) -> Obj:
    b = obj(body)
    at = str(b.get('at') or '')
    if not RUN_ID.fullmatch(at.replace(':', '-')) or not isinstance(b.get('events'), list):
        raise ValueError('expected {"at": "YYYY-MM-DDTHH:MM:SS", "events": [...]}')
    found = obj(b.get('found'))
    return {'id': at.replace(':', '-'), 'at': epoch(at), 'failed': line(b.get('failed')) or None,
            'events': [event(e, i) for i, e in enumerate(rows(b['events']))],
            'found': {k: int(found[k]) for k in ('a', 'b') if isinstance(found.get(k), int)},
            'missing': [k for k in ('a', 'b') if k in rows(b.get('missing'))],
            'trial': b.get('pinged') is False,
            'picks': [str(p) for p in rows(b.get('picks'))], 'sent': [str(p) for p in rows(b.get('sent'))],
            'tries': [t for t in map(attempt, rows(b.get('tries'))) if t],
            'agents': [a for a in map(agent, rows(obj(b.get('trace')).get('agents'))) if a]}


def numbers(run: Obj) -> Obj:
    """The run in numbers: the one place they are counted, for the page, its history and Labs."""
    events: list[Obj] = run['events']
    new = [e for e in events if not e['remembered']]
    by = Counter('both' if len(e['found_by']) == 2 else ''.join(e['found_by']) for e in new)
    scouts = [a for a in run['agents'] if a['name'] != 'lead']
    span = max((a['end'] for a in run['agents']), default=0) - min((a['start'] for a in run['agents']), default=0)
    links = Counter(e['link'] for e in events)
    return {'id': run['id'], 'at': run['at'], 'failed': run['failed'], 'trial': run['trial'], 'missing': run['missing'],
            'events': len(events), 'new': len(new), 'remembered': len(events) - len(new),
            'found': sum(run['found'].values()) or sum(len(e['found_by']) for e in new), 'found_by': run['found'],
            'only_a': by['a'], 'only_b': by['b'], 'both': by['both'], 'links': {k: links[k] for k in LINKS},
            'shut': sum(e['access'] in ('closed', 'waitlist') for e in events),
            'picked': len(run['picks']), 'sent': len(run['sent']),
            'sites': len({s for a in scouts for s in a['sites']}), 'steps': sum(len(a['steps']) for a in scouts),
            'seconds': round(span), 'tokens': sum(a['tokens'] for a in run['agents']),
            'cost': round(sum(t['cost'] or 0 for t in run['tries']), 2) or None}


def shown(run: Obj) -> Obj:
    """The run for the page: its numbers, each event with its marks, and the trace in seconds from the start."""
    picks, sent = set(run['picks']), set(run['sent'])
    keyed = [(e, f"{e['url']}|{e['start']}") for e in run['events']]
    events = [{**e, 'picked': key in picks, 'sent': key in sent} for e, key in keyed]
    zero = min((a['start'] for a in run['agents']), default=run['at'])
    end = max([a['end'] for a in run['agents']], default=zero)
    lanes = [{**a, 'start': round(a['start'] - zero, 1), 'end': round(a['end'] - zero, 1),
              'steps': [[round(t - zero, 1), kind, what] for t, kind, what in a['steps']]} for a in run['agents']]
    return {**numbers(run), 'events_list': events, 'agents': lanes, 'tries': run['tries'],
            'code': [round(end - zero, 1), round(max(end, run['at']) - zero, 1)]}  # from the last model run to the finished list


class EventScout:
    def __init__(self, folder: str, machines: Any = None) -> None:
        self.folder, self.machines = folder, machines
        self.read: dict[str, tuple[int, Obj]] = {}  # file name -> (its change time, the run)

    def save(self, body: object) -> Obj:
        run = normal(body)
        os.makedirs(self.folder, exist_ok=True)
        path = os.path.join(self.folder, run['id'] + '.json')
        tmp = f'{path}.{os.getpid()}.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(body, f, ensure_ascii=False)
        os.replace(tmp, path)
        return {'ok': True, 'run': run['id'], 'events': len(run['events'])}

    def runs(self) -> list[Obj]:
        """Every kept run, newest first; a broken file is skipped and logged, never the page's end."""
        out: list[Obj] = []
        try:
            names = sorted(os.listdir(self.folder), reverse=True)
        except OSError:
            return out
        for name in names:
            path = os.path.join(self.folder, name)
            if not RUN_ID.fullmatch(name.removesuffix('.json')) or not name.endswith('.json'):
                continue
            try:
                changed = os.stat(path).st_mtime_ns
                hit = self.read.get(name)
                if not hit or hit[0] != changed:
                    with open(path, encoding='utf-8') as f:
                        hit = self.read[name] = (changed, normal(json.load(f)))
                out.append(hit[1])
            except (OSError, ValueError, TypeError) as e:
                log.warning('run %s: %s', name, e)
        return out

    def job(self) -> Obj | None:
        """The weekly job as its machine reports it: healthy or not, the last and the next run."""
        try:
            boxes = rows(obj(self.machines.view()).get('machines')) if self.machines else []
        except (OSError, ValueError, TypeError, LookupError, sqlite3.Error) as e:  # the page stands without its health line
            log.warning('job: %s', e)
            return None
        for m in map(obj, boxes):
            for j in map(obj, rows(m.get('jobs'))):
                if j.get('name') == JOB:
                    return {'machine': m.get('machine'), 'status': j.get('status'),
                            'last_run': j.get('last_run'), 'next_run': j.get('next_run')}
        return None

    def view(self, run_id: str | None = None) -> Obj:
        runs = self.runs()
        if run_id:
            run = next((r for r in runs if r['id'] == run_id), None)
            if not run:
                raise ValueError('no such run')
        else:  # a failed run says so on top; the list under it is the last one that worked
            run = next((r for r in runs if not r['failed']), runs[0] if runs else None)
        return {'runs': [numbers(r) for r in runs], 'run': shown(run) if run else None, 'job': self.job(), 'late_days': LATE_DAYS}

    def items(self, today: datetime.date | None = None) -> Obj:
        """The Labs list: the last list's events from today on, best score first, a club's further days left out."""
        run = next((r for r in self.runs() if not r['failed']), None)
        day = (today or datetime.datetime.now(zoneinfo.ZoneInfo(TIMEZONE)).date()).isoformat()
        kept: list[Obj] = run['events'] if run else []
        events = [e for e in kept if e['start'][:10] >= day and e['series'] is None]
        events.sort(key=lambda e: (-max(e['clients'], e['job']), -e['clients'], e['start']))
        items: list[Obj] = []
        for e in events:
            start, best = datetime.datetime.fromisoformat(e['start']), max(e['clients'], e['job'])
            clock = f' {start:%H:%M}' if start.hour or start.minute else ''
            when = f'{DAYS[start.weekday()]} {start.day}.{start.month}.{clock}'
            door = {'closed': ' · write to the organizer first', 'waitlist': ' · full, waitlist'}.get(e['access'], '')
            items.append({'title': e['title'], 'tone': 'good' if best >= GOOD else '',
                          'sub': f"{best}/10 {'clients' if e['clients'] >= e['job'] else 'job'} · {when} "
                                 f"{e['city']}{door}" + (f" · {e['why']}" if e['why'] else '')})
        return {'kind': 'items', 'items': items, 'count': len(items), 'worth': sum(x['tone'] == 'good' for x in items),
                'at': run['at'] if run else None}
