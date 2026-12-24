# pyright: strict
"""Today at http://beacon/today: did the day go to his pillars? One tap per pillar, the hours filled in by themselves.

The few things he wants every day to serve are settings `today.pillars`:
[{key, name, icon, color, why, cap?, counter?}].
Each number has one home and this page only joins them:

  hours   his own time per hour, from the sessions he drove (hub/hours.py by_hour). A project counts for the pillar
          settings `today.projects` names, else for `today.default`. An hour he tags himself is that pillar's, whole.
  sales   the outward acts (messages, talks, replies) in the Lighthouse scoreboard, read and written through its API.
          A pillar with `counter: "sales"` is done on a day with one act or more. Not a second counter.
  marks   his taps, his hour tags and his one line about the day: the only thing stored here (day_marks).

A pillar is done on a day by his tap, by an hour he tagged, or by the counter. A pillar with `cap` is a ceiling, not a
goal: it shows its share of the logged hours of the last 7 days and has no tap.

  GET  /api/today?date=YYYY-MM-DD                 the day and the 7 days that end with it (his login or the token)
  POST /api/today/mark   {date, pillar, on}       a pillar done or not
  POST /api/today/hour   {date, hour, pillar}     whose hour it was; pillar '' takes the tag off
  POST /api/today/note   {date, text}             his line about the day; '' removes it
  POST /api/today/sales  {kind, note, id} | {undo}  one outward act now, or one taken back; the page makes the id, and
                                                  the scoreboard counts an id once, so a tap can be sent again safely
"""
import datetime
import http.client
import json
import logging
import re
import time
import urllib.parse
import uuid
from collections.abc import Callable
from typing import Any, cast

import apps
import settings
from swr import SWR

log = logging.getLogger('beacon.today')

Obj = dict[str, Any]

SCHEMA = '''
CREATE TABLE IF NOT EXISTS day_marks (
  day TEXT NOT NULL,       -- YYYY-MM-DD, the deployment's own calendar
  hour INTEGER NOT NULL,   -- 0-23 for an hour he tagged, -1 for the whole day
  pillar TEXT NOT NULL,    -- a pillar's key; '' = his line about the day
  note TEXT NOT NULL DEFAULT '',
  at REAL NOT NULL,
  PRIMARY KEY (day, hour, pillar)
);
'''
WHOLE_DAY = -1
SPAN = 7             # the days the strip shows, the chosen one last
NOTE_MAX = 500
WHO_MAX = 140        # the scoreboard's own limit
KINDS = ('sent', 'call', 'reply')
BOARD = '/lighthouse/api/scoreboard'
BOARD_SEC = 6
BOARD_REST = 50      # seconds a silent scoreboard is not asked again: his other taps must not wait for it
ID = re.compile(r'[0-9a-f-]{36}')


def as_dict(v: object) -> Obj:
    return cast('Obj', v) if isinstance(v, dict) else {}


def as_list(v: object) -> list[Any]:
    return cast('list[Any]', v) if isinstance(v, list) else []


def config() -> Obj:
    return as_dict(settings.CONFIG.get('today'))


def pillars() -> list[Obj]:
    return [p for p in map(as_dict, as_list(config().get('pillars'))) if p.get('key') and p.get('name')]


def pillar_of(project: str) -> str:
    """The pillar a project's hours count for."""
    c = config()
    return str(as_dict(c.get('projects')).get(project) or c.get('default') or '')


def parse_day(text: object, today: str) -> str:
    """A calendar day up to today, else ValueError."""
    d = datetime.date.fromisoformat(str(text or today)).isoformat()
    if d > today:
        raise ValueError('date: that day has not come yet')
    return d


def span(day: str) -> list[str]:
    last = datetime.date.fromisoformat(day)
    return [(last - datetime.timedelta(days=SPAN - 1 - i)).isoformat() for i in range(SPAN)]


# ------------------------------------------------------------ the scoreboard, where the outward acts live

def board(method: str, query: str = '', body: Obj | None = None) -> Obj:
    """One call to the scoreboard's API; OSError or ValueError when it is away or refuses."""
    base = urllib.parse.urlsplit(str(cast('Any', apps).url('lighthouse')))
    conn = http.client.HTTPConnection(base.hostname or '', base.port or 80, timeout=BOARD_SEC)
    try:
        # it takes writes from its own page only; the hub has already checked that the caller is him
        conn.request(method, BOARD + query, body=json.dumps(body) if body is not None else None,
                     headers={'Host': base.netloc, 'X-Hub-Host': base.netloc, 'Origin': f'{base.scheme}://{base.netloc}',
                              'Content-Type': 'application/json', 'Accept': 'application/json'})
        res = conn.getresponse()
        got = as_dict(json.loads(res.read()))
    except http.client.HTTPException as e:
        raise OSError(str(e)) from e
    finally:
        conn.close()
    if res.status != 200:
        raise ValueError(str(got.get('error') or f'the sales counter answered {res.status}'))
    return got


# ------------------------------------------------------------ pure rules (tests/test_today.py)

def hour_rows(minutes: dict[int, dict[str, float]], tags: dict[int, str], name: Callable[[str], str]) -> list[Obj]:
    """The hours of a day with something in them: what the sessions show, and his tag over it."""
    out: list[Obj] = []
    for slot in sorted(set(minutes) | set(tags)):
        found = sorted(minutes.get(slot, {}).items(), key=lambda kv: -kv[1])
        projects: list[Obj] = [{'name': name(p), 'minutes': round(m), 'pillar': pillar_of(p)}
                               for p, m in found if round(m) > 0]
        tag = tags.get(slot, '')
        if projects or tag:
            out.append({'hour': slot, 'tag': tag, 'projects': projects, 'minutes': sum(p['minutes'] for p in projects),
                        'pillar': tag or projects[0]['pillar']})
    return out


def pillar_minutes(rows: list[Obj]) -> dict[str, int]:
    """Minutes per pillar: a tagged hour is that pillar's, whole; else each project's own minutes."""
    out: dict[str, int] = {}
    for r in rows:
        parts = [(r['tag'], 60)] if r['tag'] else [(p['pillar'], p['minutes']) for p in r['projects']]
        for key, m in parts:
            out[key] = out.get(key, 0) + m
    return out


def share(minutes: dict[str, int], key: str) -> int | None:
    """A pillar's percent of the logged time; None when nothing is logged."""
    total = sum(minutes.values())
    return round(100 * minutes.get(key, 0) / total) if total else None


def done_by(pillar: Obj, day: Obj) -> str:
    """What makes a pillar done that day: 'tap', 'hour', 'count', or '' when it is not."""
    if pillar.get('cap') is not None:
        return ''
    if pillar['key'] in day['taps']:
        return 'tap'
    if pillar['key'] in day['tags'].values():
        return 'hour'
    return 'count' if pillar.get('counter') == 'sales' and day['acts'] else ''


class Today:
    def __init__(self, store: Any, hours: Any, call: Callable[..., Obj] = board) -> None:
        self.store, self.hours, self.call = store, hours, call
        self.cache = SWR()
        self.rest_until = 0.0
        with store.connect() as con:
            con.executescript(SCHEMA)

    # -------------------------------------------------------- reading

    def marks(self, dates: list[str]) -> dict[str, Obj]:
        """Per day: the pillars he tapped, the hours he tagged, his line."""
        out: dict[str, Obj] = {d: {'taps': set[str](), 'tags': dict[int, str](), 'note': ''} for d in dates}
        with self.store.connect() as con:
            for r in con.execute('SELECT day, hour, pillar, note FROM day_marks WHERE day BETWEEN ? AND ?',
                                 (dates[0], dates[-1])):
                day = out[str(r['day'])]
                if r['hour'] != WHOLE_DAY:
                    day['tags'][int(r['hour'])] = str(r['pillar'])
                elif r['pillar']:
                    day['taps'].add(str(r['pillar']))
                else:
                    day['note'] = str(r['note'])
        return out

    def acts(self, dates: list[str]) -> list[Obj] | None:
        """The outward acts of these days, newest first; None when the scoreboard does not say."""
        if time.monotonic() < self.rest_until:
            return None
        try:
            got = self.call('GET', f'?from={dates[0]}&to={dates[-1]}')
        except (OSError, ValueError) as e:
            log.warning('sales counter: %s', e)
            self.rest_until = time.monotonic() + BOARD_REST
            return None
        if not isinstance(got.get('entries'), list):
            return None
        rows = [as_dict(e) for e in as_list(got['entries'])]
        return [{'id': str(e.get('id')), 'kind': e.get('kind'), 'day': str(e.get('day')), 'at': str(e.get('at')),
                 'note': str(e.get('note') or '')} for e in rows if e.get('kind') in KINDS]

    def view(self, date: str | None = None) -> Obj:
        today = str(self.store.today())
        day = parse_day(date, today)
        dates = span(day)
        # reading the sessions is the slow part: a minute old is fine, his taps are always read fresh
        worked = as_dict(cast('Any', self.cache).get(day, lambda: self.hours.by_hour(dates[0], day), fresh=60, stale=900))
        marks, acts = self.marks(dates), self.acts(dates)
        minutes = cast('dict[str, dict[int, dict[str, float]]]', worked['days'])
        days: list[Obj] = []
        for d in dates:
            m = marks[d]
            rows = hour_rows(minutes.get(d, {}), m['tags'], self.hours.name)
            days.append({**m, 'date': d, 'rows': rows, 'acts': sum(a['day'] == d for a in acts or [])})
        week: dict[str, int] = {}
        for d in days:
            for k, v in pillar_minutes(d['rows']).items():
                week[k] = week.get(k, 0) + v
        shown = days[-1]
        spent = pillar_minutes(shown['rows'])
        return {
            'date': day, 'today': today, 'dates': dates, 'hours_ok': bool(worked['ok']), 'note': shown['note'],
            'hours': shown['rows'], 'minutes': sum(spent.values()),
            'pillars': [{**{k: p.get(k) for k in ('key', 'name', 'icon', 'color', 'why', 'cap', 'counter')},
                         'done': [done_by(p, d) for d in days], 'minutes': spent.get(p['key'], 0),
                         'share': share(week, p['key'])} for p in pillars()],
            'diary': [{'date': d['date'], 'note': d['note']} for d in reversed(days[:-1]) if d['note']],
            'sales': None if acts is None else {
                'day': {k: sum(a['kind'] == k and a['day'] == day for a in acts) for k in KINDS},
                'week': {k: sum(a['kind'] == k for a in acts) for k in KINDS},
                'acts': [a for a in acts if a['day'] == day]},
        }

    def labs(self) -> Obj:
        """The Labs source: a row per pillar, the last 7 days."""
        v = self.view()
        items: list[Obj] = []
        for p in v['pillars']:
            n = sum(bool(x) for x in p['done'])
            if p['cap'] is not None:
                tone = '' if p['share'] is None else 'good' if p['share'] <= p['cap'] else 'warn'
                sub = (f"{p['share']} % of his logged hours, ceiling {p['cap']} %" if p['share'] is not None
                       else 'no hours logged')
            else:
                tone = 'good' if p['done'][-1] else ''
                sub = f"done {n} of the last {SPAN} days, today {'yes' if p['done'][-1] else 'not yet'}"
            items.append({'title': p['name'], 'sub': sub, 'tone': tone, 'href': '/today'})
        return {'kind': 'items', 'count': len(items), 'items': items}

    # -------------------------------------------------------- his taps

    def put(self, day: str, hour: int, pillar: str, note: str = '') -> None:
        with self.store.connect() as con:
            con.execute('INSERT OR REPLACE INTO day_marks (day, hour, pillar, note, at) VALUES (?, ?, ?, ?, ?)',
                        (day, hour, pillar, note, time.time()))

    def drop(self, day: str, hour: int, pillar: str | None = None) -> None:
        with self.store.connect() as con:
            con.execute('DELETE FROM day_marks WHERE day = ? AND hour = ? AND (? IS NULL OR pillar = ?)',
                        (day, hour, pillar, pillar))

    def known(self, key: object, capped: bool = True) -> str:
        """A pillar's key as the settings have it; ValueError for any other word."""
        for p in pillars():
            if p['key'] == key and (capped or p.get('cap') is None):
                return str(p['key'])
        raise ValueError('pillar: not one of the pillars')

    def mark(self, b: Obj) -> None:
        day, key = parse_day(b.get('date'), self.store.today()), self.known(b.get('pillar'), capped=False)
        if not isinstance(b.get('on'), bool):
            raise ValueError('on: true or false')
        if b['on']:
            self.put(day, WHOLE_DAY, key)
        else:
            self.drop(day, WHOLE_DAY, key)

    def hour(self, b: Obj) -> None:
        day, slot = parse_day(b.get('date'), self.store.today()), b.get('hour')
        if type(slot) is not int or slot not in range(24):
            raise ValueError('hour: 0 to 23')
        key = self.known(b['pillar']) if b.get('pillar') else ''
        self.drop(day, slot)  # an hour has one tag
        if key:
            self.put(day, slot, key)

    def note(self, b: Obj) -> None:
        day, text = parse_day(b.get('date'), self.store.today()), str(b.get('text') or '').strip()
        if len(text) > NOTE_MAX:
            raise ValueError(f'text: at most {NOTE_MAX} characters')
        if text:
            self.put(day, WHOLE_DAY, '', text)
        else:
            self.drop(day, WHOLE_DAY, '')

    def sales(self, b: Obj) -> None:
        if b.get('undo'):
            if not ID.fullmatch(str(b['undo'])):
                raise ValueError('undo: not an entry')
            self.call('DELETE', f"?id={b['undo']}")
            return
        if b.get('kind') not in KINDS:
            raise ValueError('kind: ' + ', '.join(KINDS))
        act = str(b.get('id') or uuid.uuid4())
        if not ID.fullmatch(act):
            raise ValueError('id: not an entry')
        self.call('POST', '', {'id': act, 'kind': b['kind'], 'note': str(b.get('note') or '').strip()[:WHO_MAX]})
        self.rest_until = 0.0  # it answers

    def save(self, what: str, body: Obj) -> Obj:
        """One tap, then the day it was made on. LookupError for a tap this page does not have."""
        act = {'mark': self.mark, 'hour': self.hour, 'note': self.note, 'sales': self.sales}.get(what)
        if act is None:
            raise LookupError('not found')
        act(body)
        return self.view(cast('str | None', body.get('date')))
