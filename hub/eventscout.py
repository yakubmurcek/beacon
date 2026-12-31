# pyright: strict
"""Events worth going to, at http://beacon/events: the networking scout's newest list, his marks on it, and each weekly run.

The scout is a weekly job on the home server (outside this repo): plain code reads the known event sites, two model runs
look beyond them apart from each other, a third merges and scores everything, and plain code checks the links, remembers
last run's events and picks the best new ones for the phone. When it is done it posts the run here.

POST /api/eventscout (TASKS_TOKEN): one run, {"at": local ISO time, "events": [...], "trace": {"agents": [...]},
     "found": {"a": 14, "b": 18, "c": 90 (by code, on the known sites)}, "missing": [],
     "sources": [{"name", "events", "problem": "" | why it could not be read}] (the known sites),
     "dropped": [{"title", "url", "why"}] (collected, then left out), "unjudged": [same] (the merge never answered for them),
     "picks": [...], "sent": [...], "pinged": bool, "failed": reason | null,
     "tries": [{"name": "a", "try": 1, "seconds": 600, "cost": 1.6 | null (list price, $), "result": "ok" | why not}]}.
     The same `at` again replaces that run, so a retry never makes a double.
GET  /api/eventscout[?run=<id>]: {"list": {"at", "events": [...]} (the newest list's events still ahead, with his marks),
     "runs": [numbers per run, newest first], "run": one whole run (the newest that brought a list, or the asked one),
     "job": the job's live state, "marks_ok": bool}. It says where he plans to be: his login or the token only.
POST /api/eventscout/mark (his login only): {"url", "start", "mark": "going" | "hidden" | "signed" | how it
     was once it is over: "good" | "poor" | "missed", "on": bool} -> the list, as in GET.
     Going is one date; hidden ("Not for me") is the event and every date of its club, on later lists too: each date the
     list held is kept, since a club may give every date its own link.

Runs are JSON files in the hub's data folder (`eventscout/<id>.json`), no table: a run is written once and read whole.
GET  /api/eventscout/event.ics?url=&start= : one event as a calendar file with alerts.
His marks are `eventscout/marks.json`: {each mark: {"<url>|<start>": the event as it was
when he marked it}}.
"""
import datetime
import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import zoneinfo
from collections import Counter
from collections.abc import Callable
from typing import Any, cast

from settings import CONFIG, TIMEZONE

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
FOUND = ('a', 'b', 'c')     # who found an event: the two scouts, and code on the known sites
KINDS = ('search', 'open', 'read')
RESULTS = ('good', 'poor', 'missed')  # how an event he went to was: worth it, not worth it, he was not there
MARKS = ('going', 'hidden', 'signed', *RESULTS)
ASK_DAYS = 14                # how long the page asks how it was
NEW_AFTER = 3 * 86400        # a list this much older is "last week's"; a second run of the same days is not
EVENT = ('title', 'url', 'start', 'city', 'price', 'why', 'clients', 'job', 'access', 'note', 'link',
         'found_by', 'signup')  # what is kept with a mark
TRACKING = re.compile(r'(?:utm_\w+|fbclid|gclid|ref)=')
SHARED = re.compile(r'(lu\.ma|luma\.com|((m|cs-cz)\.)?facebook\.com|(.+\.)?eventbrite\..+)$')  # links name no organiser
# hours one way from home to a town, for the Events page
TRIPS: dict[str, float] = {k.lower(): float(v) for k, v in cast(Obj, CONFIG).get('events', {}).get('trips', {}).items()}
HOURS = 2                    # no event says when it ends: the calendar entry takes this long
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


def signup(r: Obj) -> Obj:
    """What it takes to get in, as far as the scout could tell: None is "not known", never "no"."""
    url, deadline = line(r.get('url'), 2000), str(r.get('deadline') or '')
    try:
        deadline = datetime.date.fromisoformat(deadline).isoformat()
    except ValueError:
        deadline = ''
    needed = r.get('required')
    return {'required': needed if isinstance(needed, bool) else None, 'limited': r.get('limited') is True,
            'url': url if WEB.match(url) else '', 'deadline': deadline or None}


def event(raw: object, i: int) -> Obj:
    """One event in the shape the page relies on; ValueError when it is no event."""
    e = obj(raw)
    title, url, start = line(e.get('title')), line(e.get('url'), 2000), str(e.get('start') or '')
    if not title or not WEB.match(url):
        raise ValueError(f'event {i} has no title or link')
    datetime.datetime.fromisoformat(start)
    series, needs = e.get('series'), obj(e.get('registration') or e.get('signup'))  # the job's word, or a kept mark's
    access = e['access'] if e.get('access') in ACCESS else 'unknown'
    if needs.get('closed') is True and access != 'waitlist':  # the form takes no one any more: only the organizer can
        access = 'closed'
    return {'title': title, 'url': url, 'start': start, 'city': line(e.get('city'), 80) or '?',
            'price': line(e.get('price'), 120),
            'why': line(e.get('why')), 'clients': score(e.get('clients')), 'job': score(e.get('job')),
            'access': access, 'note': line(e.get('access_note')),
            'link': e['link'] if e.get('link') in LINKS else 'unknown',
            'found_by': [k for k in FOUND if k in rows(e.get('found_by'))],
            'remembered': e.get('remembered') is True,
            'signup': signup(needs),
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


def site(raw: object) -> Obj | None:
    """One known site as code read it: how many events of these weeks it gave, or why it could not be read."""
    s = obj(raw)
    name, n = line(s.get('name'), 60), s.get('events')
    return {'name': name, 'events': n if isinstance(n, int) else 0, 'problem': line(s.get('problem'), 120)} if name else None


def left_out(raw: object) -> Obj | None:
    """An event that was collected and is not on the list, with the reason."""
    e = obj(raw)
    title, url = line(e.get('title')), line(e.get('url'), 2000)
    return {'title': title, 'url': url if WEB.match(url) else '', 'why': line(e.get('why'), 160)} if title else None


def normal(body: object) -> Obj:
    b = obj(body)
    at = str(b.get('at') or '')
    if not RUN_ID.fullmatch(at.replace(':', '-')) or not isinstance(b.get('events'), list):
        raise ValueError('expected {"at": "YYYY-MM-DDTHH:MM:SS", "events": [...]}')
    found = obj(b.get('found'))
    return {'id': at.replace(':', '-'), 'at': epoch(at), 'failed': line(b.get('failed')) or None,
            'events': [event(e, i) for i, e in enumerate(rows(b['events']))],
            'found': {k: int(found[k]) for k in FOUND if isinstance(found.get(k), int)},
            'sources': [s for s in map(site, rows(b.get('sources'))) if s],
            'dropped': [e for e in map(left_out, rows(b.get('dropped'))) if e],
            'unjudged': [e for e in map(left_out, rows(b.get('unjudged'))) if e],
            'missing': [k for k in ('a', 'b') if k in rows(b.get('missing'))],
            'trial': b.get('pinged') is False,
            'picks': [str(p) for p in rows(b.get('picks'))], 'sent': [str(p) for p in rows(b.get('sent'))],
            'tries': [t for t in map(attempt, rows(b.get('tries'))) if t],
            'agents': [a for a in map(agent, rows(obj(b.get('trace')).get('agents'))) if a]}


def key_of(e: Obj) -> str:
    return f"{e['url']}|{e['start']}"


def page_of(url: str) -> str:
    """A link without what changes from week to week: the scheme, www, tracking and the last slash."""
    page, _, query = url.partition('#')[0].partition('?')
    kept = '&'.join(q for q in query.split('&') if q and not TRACKING.match(q))
    return re.sub(r'^https?://(www\.)?', '', page, flags=re.IGNORECASE).rstrip('/').lower() + (f'?{kept}' if kept else '')


def words(title: str) -> set[str]:
    return set(re.findall(r'\w+', title.lower()))


def same_club(a: Obj, b: Obj) -> bool:
    """Dates of one event or club: the same page and most of the title, or the same day, city and title under another
    link. The scout joins a club's dates the same way; one page alone may list many different events."""
    x, y = words(a['title']), words(b['title'])
    if page_of(a['url']) == page_of(b['url']):
        return len(x & y) >= 0.6 * max(1, min(len(x), len(y)))
    return x == y and a['start'][:10] == b['start'][:10] and a['city'].lower() == b['city'].lower()


def organiser(url: str) -> str:
    """Whose site a link is on. On a platform many share: the group in the link, or nothing when it names none."""
    host, _, path = page_of(url).partition('/')
    if host == 'meetup.com':
        return f"{host}/{path.split('/')[0]}"
    return '' if SHARED.match(host) else host


def same_series(a: Obj, b: Obj) -> bool:
    """same_club, or a further date of it under its own link: the same organiser, city and title."""
    return same_club(a, b) or (words(a['title']) == words(b['title']) and a['city'].lower() == b['city'].lower()
                               and organiser(a['url']) == organiser(b['url']) != '')


def name_of(e: Obj) -> tuple[frozenset[str], str]:
    return frozenset(words(e['title'])), e['city'].lower()


class Seen:
    """Every event of earlier lists, to say what is new on this one: same_club() without comparing all with all."""

    def __init__(self, events: list[Obj]) -> None:
        self.pages: dict[str, list[Obj]] = {}
        self.days: dict[tuple[str, str], list[Obj]] = {}
        self.names = {name_of(e) for e in events}
        for e in events:
            self.pages.setdefault(page_of(e['url']), []).append(e)
            self.days.setdefault((e['start'][:10], e['city'].lower()), []).append(e)

    def has(self, e: Obj) -> bool:
        if name_of(e) in self.names:  # a site that gives every date its own link
            return True
        near = self.pages.get(page_of(e['url']), []) + self.days.get((e['start'][:10], e['city'].lower()), [])
        return any(same_club(o, e) for o in near)


def trip(city: str) -> float | None:
    """Hours one way to a town (settings `events.trips`), None when nobody said: "Town 7" and "Town (quarter)" are the town."""
    name = city.strip().lower()
    return next((h for town, h in TRIPS.items() if re.match(re.escape(town) + r'(?!\w)', name)), None)


def ahead(e: Obj, now: str) -> bool:
    """Not over: it has not begun yet, or its hour is unknown and its day is not over. One he is going to stays all day."""
    if e['going'] or len(e['start']) < 16 or e['start'][11:16] == '00:00':
        return e['start'][:10] >= now[:10]
    return e['start'][:16] >= now[:16]


def calendar_file(e: Obj) -> bytes:
    """One event as a calendar file (RFC 5545) with two alerts: a day before, and when it is time to leave. Without a
    known hour it is a whole day with one alert, the morning before."""
    def text(v: str) -> str:
        return re.sub(r'([\\;,])', r'\\\1', v).replace('\n', '\\n')

    start = datetime.datetime.fromisoformat(e['start'])
    if len(e['start']) < 16 or e['start'][11:16] == '00:00':
        day = start.date()
        times = [f'DTSTART;VALUE=DATE:{day:%Y%m%d}', f'DTEND;VALUE=DATE:{day + datetime.timedelta(days=1):%Y%m%d}']
        alerts = ['-PT15H']
    else:
        begins = start.replace(tzinfo=start.tzinfo or zoneinfo.ZoneInfo(TIMEZONE)).astimezone(datetime.UTC)
        times = [f'DTSTART:{begins:%Y%m%dT%H%M%SZ}', f'DTEND:{begins + datetime.timedelta(hours=HOURS):%Y%m%dT%H%M%SZ}']
        alerts = ['-P1D', f"-PT{round((max(1, trip(e['city']) or 0) + 1) * 60)}M"]  # the way there and an hour to get ready
    about = '\n'.join(x for x in (e['url'], e['price'], e['note'], 'End time not known.') if x)
    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Beacon//Events//EN', 'BEGIN:VEVENT',
             f'UID:{hashlib.sha256(key_of(e).encode()).hexdigest()[:32]}@beacon',
             f'DTSTAMP:{datetime.datetime.now(datetime.UTC):%Y%m%dT%H%M%SZ}', *times, f"SUMMARY:{text(e['title'])}",
             *([] if e['city'] == '?' else [f"LOCATION:{text(e['city'])}"]), f'DESCRIPTION:{text(about)}']
    for a in alerts:
        lines += ['BEGIN:VALARM', 'ACTION:DISPLAY', f"DESCRIPTION:{text(e['title'])}", f'TRIGGER:{a}', 'END:VALARM']
    return ''.join(fold(x) + '\r\n' for x in [*lines, 'END:VEVENT', 'END:VCALENDAR']).encode()


def fold(text: str) -> str:
    """A calendar line may take 75 bytes; the rest goes on, after a space, on the next one."""
    out, size = '', 0
    for ch in text:
        n = len(ch.encode())
        if size + n > 74:
            out, size = out + '\r\n ', 1
        out, size = out + ch, size + n
    return out


def best(e: Obj) -> int:
    return max(e['clients'], e['job'])


def numbers(run: Obj) -> Obj:
    """The run in numbers: the one place they are counted, for the page, its history and Labs."""
    events: list[Obj] = run['events']
    new = [e for e in events if not e['remembered']]
    # an event of a known site counts there, also when a scout met it again: the scouts' own numbers are what they add
    by = Counter('c' if 'c' in e['found_by'] else 'both' if len(e['found_by']) == 2 else ''.join(e['found_by']) for e in new)
    scouts = [a for a in run['agents'] if a['name'] != 'lead']
    span = max((a['end'] for a in run['agents']), default=0) - min((a['start'] for a in run['agents']), default=0)
    links = Counter(e['link'] for e in events)
    return {'id': run['id'], 'at': run['at'], 'failed': run['failed'], 'trial': run['trial'], 'missing': run['missing'],
            'events': len(events), 'new': len(new), 'remembered': len(events) - len(new),
            'found': sum(run['found'].values()) or sum(len(e['found_by']) for e in new), 'found_by': run['found'],
            'known': by['c'], 'only_a': by['a'], 'only_b': by['b'], 'both': by['both'], 'links': {k: links[k] for k in LINKS},
            'shut': sum(e['access'] in ('closed', 'waitlist') for e in events),
            'picked': len(run['picks']), 'sent': len(run['sent']),
            'sites': len({s for a in scouts for s in a['sites']}), 'steps': sum(len(a['steps']) for a in scouts),
            'seconds': round(span), 'tokens': sum(a['tokens'] for a in run['agents']),
            'cost': round(sum(t['cost'] or 0 for t in run['tries']), 2) or None}


def shown(run: Obj) -> Obj:
    """The run for the page: its numbers, each event with its marks, and the trace in seconds from the start."""
    picks, sent = set(run['picks']), set(run['sent'])
    keyed = [(e, key_of(e)) for e in run['events']]
    events = [{**e, 'picked': key in picks, 'sent': key in sent} for e, key in keyed]
    zero = min((a['start'] for a in run['agents']), default=run['at'])
    end = max([a['end'] for a in run['agents']], default=zero)
    lanes = [{**a, 'start': round(a['start'] - zero, 1), 'end': round(a['end'] - zero, 1),
              'steps': [[round(t - zero, 1), kind, what] for t, kind, what in a['steps']]} for a in run['agents']]
    return {**numbers(run), **{k: run[k] for k in ('sources', 'dropped', 'unjudged', 'tries')},
            'events_list': events, 'agents': lanes,
            'code': [round(end - zero, 1), round(max(end, run['at']) - zero, 1)]}  # from the last model run to the finished list


def whole(path: str, data: object) -> None:
    """Writes a JSON file in one step: a reader sees the old one or the new one, never half."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f'{path}.{os.getpid()}.{threading.get_ident()}.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


class Marks:
    """His Going and Not for me, in one small file. Each keeps the event as it was, to know it again on the next list."""

    def __init__(self, path: str) -> None:
        self.path, self.lock = path, threading.Lock()

    def read(self) -> tuple[dict[str, dict[str, Obj]], bool]:
        """(the marks, could they be read): a broken file is no marks and False, never the page's end."""
        none: dict[str, dict[str, Obj]] = {m: {} for m in MARKS}
        try:
            with open(self.path, encoding='utf-8') as f:
                kept: object = json.load(f)
            if not isinstance(kept, dict):
                raise ValueError('not an object')
            by_mark = obj(cast(object, kept))
            return {m: {k: event({**obj(e), 'access_note': obj(e).get('note')}, 0) for k, e in obj(by_mark.get(m)).items()}
                    for m in MARKS}, True
        except FileNotFoundError:
            return none, True
        except (OSError, ValueError, TypeError) as e:
            log.warning('marks: %s', e)
            return none, False

    def answer(self, result: str, on: bool, key: str) -> None:
        """How an event he went to was: one answer per event, a new one replaces it."""
        with self.lock:
            marks, _ = self.read()
            if key not in marks['going']:
                raise ValueError('no such event in his past')
            for r in RESULTS:
                marks[r].pop(key, None)
            if on:
                marks[result][key] = {k: v for k, v in marks['going'][key].items() if k in EVENT}
            whole(self.path, marks)

    def change(self, mark: str, on: bool, chosen: Obj, club: list[Obj]) -> None:
        """Sets or lifts one mark. Lifting also drops the marks that reached this event from an earlier list."""
        with self.lock:
            marks, readable = self.read()
            if not readable:  # what was in it is kept for a look, not written over
                os.replace(self.path, f'{self.path}.broken-{datetime.datetime.now(zoneinfo.ZoneInfo(TIMEZONE)):%Y%m%d%H%M%S}')
            if mark != 'hidden':  # one date, not the club; not going any more is not signed up any more
                for m in (mark, 'signed'):
                    marks[m] = {k: e for k, e in marks[m].items() if k not in (key_of(chosen), chosen['going_as'])}
            else:
                marks[mark] = {k: e for k, e in marks[mark].items() if not any(same_series(e, c) for c in club)}
            if on:
                for e in club if mark == 'hidden' else [chosen]:
                    # "signed up" hangs on the Going mark, so it is kept under the same key
                    key = chosen['going_as'] if mark == 'signed' else key_of(e)
                    marks[mark][key] = {k: v for k, v in e.items() if k in EVENT}
            whole(self.path, marks)


class EventScout:
    def __init__(self, folder: str, machines: Any = None, towns: Callable[[], Obj] = dict) -> None:
        self.folder, self.machines, self.towns = folder, machines, towns  # towns: the map's (hub/trips.py)
        self.marks = Marks(os.path.join(folder, 'marks.json'))
        self.lifted: Obj | None = None  # the last date he un-marked that only his mark kept on the list: Undo brings it back
        self.read: dict[str, tuple[int, Obj]] = {}  # file name -> (its change time, the run)

    def save(self, body: object) -> Obj:
        run = normal(body)
        whole(os.path.join(self.folder, run['id'] + '.json'), body)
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

    @staticmethod
    def earlier(runs: list[Obj], run: Obj) -> list[Obj]:
        """The lists of the weeks before this one."""
        return [r for r in runs if not r['failed'] and float(r['at']) <= float(run['at']) - NEW_AFTER]

    def coming(self, runs: list[Obj], now: str | None = None) -> Obj:
        """The newest list's events still ahead, best first, each with his marks and its `club`: the dates of one club
        share the number. A date he goes to stays even when the newest list no longer has it (`gone`). `new` is a club
        that no list of an earlier week had, `trip` the hours one way, `been` how an earlier date of the club was.
        `after`: what he went to lately and has not said how it was; `went`: how many he has been to."""
        now = now or f'{datetime.datetime.now(zoneinfo.ZoneInfo(TIMEZONE)):%Y-%m-%dT%H:%M}'
        at, every, marks, readable = self.marked(runs)
        events = [e for e in every if ahead(e, now)]
        said = {r: list(marks[r].values()) for r in ('good', 'poor')}
        latest = sorted(((o, r) for r, them in said.items() for o in them), key=lambda x: str(x[0]['start']), reverse=True)
        for e in events:  # his last word counts; a site may give every date its own link
            e['been'] = next((r for o, r in latest if same_club(o, e) or name_of(o) == name_of(e)), None)
        events.sort(key=lambda e: (-best(e), -e['clients'], e['start']))
        since = f'{datetime.date.fromisoformat(now[:10]) - datetime.timedelta(days=ASK_DAYS)}'
        after = [e for k, e in marks['going'].items()
                 if since <= e['start'][:10] < now[:10] and not any(k in marks[r] for r in RESULTS)]
        return {'list': {'at': at, 'events': events}, 'marks_ok': readable,
                'after': sorted(after, key=lambda e: str(e['start'])), 'went': len(said['good']) + len(said['poor'])}

    def marked(self, runs: list[Obj]) -> tuple[float | None, list[Obj], dict[str, dict[str, Obj]], bool]:
        """(when the newest list was made, its events with his marks, also those that are over, the marks, could they be read)."""
        run = next((r for r in runs if not r['failed']), None)
        marks, readable = self.marks.read()
        listed: list[Obj] = run['events'] if run else []
        going, hidden = marks['going'], list(marks['hidden'].values())
        on_list = {key_of(e) for e in listed}
        moved = {k: e for k, e in going.items() if k not in on_list}  # marked under another link or hour
        out: list[Obj] = []
        for i, e in enumerate(listed):
            key = key_of(e)
            mark = key if key in going else next(
                (k for k, m in moved.items() if m['start'][:10] == e['start'][:10] and same_club(m, e)), None)
            moved.pop(mark or '', None)
            out.append({**e, 'club': i if e['series'] is None else e['series'], 'going': mark is not None,
                        'going_as': mark, 'gone': False})
        out += [{**e, 'club': len(listed) + i, 'going': True, 'going_as': k, 'gone': True}
                for i, (k, e) in enumerate(moved.items())]
        shut = {e['club'] for e in out if any(same_series(h, e) for h in hidden)}
        before = self.earlier(runs, run) if run else []
        seen = Seen([e for r in before for e in r['events']])
        known = {e['club'] for e in out if e['gone'] or not before or seen.has(e)}
        return run['at'] if run else None, [{**e, 'hidden': e['club'] in shut, 'signed': e['going_as'] in marks['signed'],
                                             'new': e['club'] not in known, 'trip': trip(e['city'])} for e in out], marks, readable

    def mark(self, body: object, now: str | None = None) -> Obj:
        """His tap on one event of the list; the answer is the list with it."""
        b = obj(body)
        mark, on, key = b.get('mark'), b.get('on'), f"{b.get('url')}|{b.get('start')}"
        if mark not in MARKS or not isinstance(on, bool):
            raise ValueError('expected {"url", "start", "mark": one of ' + ', '.join(MARKS) + ', "on": true or false}')
        runs = self.runs()
        if mark in RESULTS:
            if str(b.get('start'))[:10] >= (now or f'{datetime.datetime.now(zoneinfo.ZoneInfo(TIMEZONE)):%Y-%m-%d}')[:10]:
                raise ValueError('this event is not over yet')
            self.marks.answer(str(mark), on, key)
            return self.coming(runs, now)
        chosen = next((e for e in self.coming(runs, now)['list']['events'] if key_of(e) == key), None)
        if not chosen and mark == 'going' and on and self.lifted and key_of(self.lifted) == key:
            chosen = self.lifted
        if not chosen:
            raise ValueError('this event is not on the list any more')
        if mark == 'signed' and not chosen['going']:
            raise ValueError('mark it Going first')
        self.marks.change(str(mark), on, chosen, [e for e in self.marked(runs)[1] if e['club'] == chosen['club']])
        if chosen['gone'] and mark == 'going':
            self.lifted = None if on else chosen
        return self.coming(runs, now)

    def calendar(self, url: str, start: str) -> bytes | None:
        """The calendar file of one event on the list, None when it is not there."""
        events = self.coming(self.runs())['list']['events']
        e = next((e for e in events if key_of(e) == f'{url}|{start}'), None)
        return calendar_file(e) if e else None

    def view(self, run_id: str | None = None) -> Obj:
        runs = self.runs()
        if run_id:
            run = next((r for r in runs if r['id'] == run_id), None)
            if not run:
                raise ValueError('no such run')
        else:  # a failed run says so on top; the list under it is the last one that worked
            run = next((r for r in runs if not r['failed']), runs[0] if runs else None)
        return {**self.coming(runs), 'runs': [numbers(r) for r in runs], 'run': shown(run) if run else None,
                'job': self.job(), 'late_days': LATE_DAYS, 'map': self.towns()}

    def items(self, today: datetime.date | None = None) -> Obj:
        """The Labs list: what is still ahead and not hidden, best score first, a club's further days left out."""
        got = self.coming(self.runs(), f'{today}T00:00' if today else None)['list']
        events: list[Obj] = []
        for e in got['events']:
            if not e['hidden'] and all(e['club'] != o['club'] for o in events):
                events.append(e)
        items: list[Obj] = []
        for e in events:
            start, top = datetime.datetime.fromisoformat(e['start']), best(e)
            clock = f' {start:%H:%M}' if start.hour or start.minute else ''
            when = f'{DAYS[start.weekday()]} {start.day}.{start.month}.{clock}'
            door = {'closed': ' · write to the organizer first', 'waitlist': ' · full, waitlist'}.get(e['access'], '')
            items.append({'title': e['title'], 'tone': 'good' if top >= GOOD else '',
                          'sub': f"{top}/10 {'clients' if e['clients'] >= e['job'] else 'job'} · {when} "
                                 f"{e['city']}{door}" + (f" · {e['why']}" if e['why'] else '')})
        return {'kind': 'items', 'items': items, 'count': len(items), 'worth': sum(x['tone'] == 'good' for x in items),
                'at': got['at']}
