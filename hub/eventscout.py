# pyright: strict
"""The weekly scored event list, for Labs (`events_week`) and GET /api/eventscout.

The event scout (a weekly timer on the home server, task 1714) asks a model for in-person events in the next
six weeks, each scored 1-10 for finding clients and for finding a job. Only the top three new ones reach his
phone; the whole list lands here so he can see every event, not only the three (task 2102).

POST /api/eventscout (TASKS_TOKEN): {"at": ISO time | epoch, "events": [...]}, stored as is (the last one wins).
GET  /api/eventscout: {"at": epoch | null, "events": [...]}; each event has title, url, start (local ISO time),
     city, why, clients (1-10), job (1-10) and maybe found_by.
"""
import datetime
import json
import math
import re
import time
import zoneinfo
from typing import Any, cast

from settings import TIMEZONE

SCHEMA = 'CREATE TABLE IF NOT EXISTS eventscout_snapshot (id INTEGER PRIMARY KEY CHECK (id = 1), at REAL, data TEXT)'
MIN_SCORE = 6   # the scout's own bar for his phone; rows at or above it are drawn green
SHOWN = 40      # six weeks of events is about 30-50; more is a broken run, not a busier month
DAYS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')
URL = re.compile(r'https?://', re.IGNORECASE)  # the scout's own check: http(s) only, so a row never runs script


def when(at: object) -> float:
    """The post's time as epoch seconds: the scout sends local ISO time, a test may send a number."""
    if isinstance(at, (int, float)) and not isinstance(at, bool):
        return float(at)
    if isinstance(at, str) and at:
        return datetime.datetime.fromisoformat(at).timestamp()
    return time.time()


def num(v: object) -> int:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else 0


class EventScout:
    def __init__(self, store: Any) -> None:
        self.store = store
        with store.connect() as con:
            con.execute(SCHEMA)

    def save(self, body: object) -> dict[str, Any]:
        snap = cast(dict[str, Any], body) if isinstance(body, dict) else None
        if snap is None or not isinstance(snap.get('events'), list):
            raise ValueError('expected {"events": [...]}')
        events: list[Any] = snap['events']
        if not all(isinstance(e, dict) for e in events):
            raise ValueError('every event must be an object')
        at = when(snap.get('at'))
        with self.store.connect() as con:
            con.execute('INSERT OR REPLACE INTO eventscout_snapshot(id, at, data) VALUES (1, ?, ?)',
                        (at, json.dumps({**snap, 'at': at}, ensure_ascii=False)))
        return {'ok': True, 'events': len(events)}

    def view(self) -> dict[str, Any]:
        with self.store.connect() as con:
            r = con.execute('SELECT data FROM eventscout_snapshot WHERE id = 1').fetchone()
        return json.loads(r['data']) if r else {'at': None, 'events': []}

    def items(self, today: datetime.date | None = None) -> dict[str, Any]:
        """The Labs list: events from today on, best score first (clients before job on a tie), then the sooner."""
        v = self.view()
        # the scout writes local times without an offset; the hub's clock may be UTC
        day = (today or datetime.datetime.now(zoneinfo.ZoneInfo(TIMEZONE)).date()).isoformat()
        posted: list[dict[str, Any]] = v.get('events') or []
        events = [e for e in posted if str(e.get('start') or '')[:10] >= day]
        events.sort(key=lambda e: (-max(num(e.get('clients')), num(e.get('job'))), -num(e.get('clients')),
                                   str(e.get('start') or '')))
        items: list[dict[str, str]] = []
        for e in events[:SHOWN]:
            clients, job = num(e.get('clients')), num(e.get('job'))
            best = max(clients, job)
            lane = 'clients' if clients >= job else 'job'
            try:
                start = datetime.datetime.fromisoformat(str(e.get('start')))
                date = f'{DAYS[start.weekday()]} {start.day}.{start.month}.' + (
                    f' {start:%H:%M}' if start.hour or start.minute else '')
            except ValueError:
                date = '?'
            why = ' '.join(str(e.get('why') or '').split())
            item = {'title': str(e.get('title') or '?'),
                    'sub': f"{best}/10 {lane} · {date} {e.get('city') or '?'}" + (f' · {why}' if why else ''),
                    'tone': 'good' if best >= MIN_SCORE else ''}
            url = str(e.get('url') or '')
            if URL.match(url):
                item['url'] = url
            items.append(item)
        # limit: the list card shows them all unless the model asks for fewer (it defaults to 6 rows)
        return {'kind': 'items', 'items': items, 'count': len(items), 'limit': SHOWN,
                'worth': sum(x['tone'] == 'good' for x in items), 'at': v.get('at')}
