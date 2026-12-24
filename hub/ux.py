# pyright: strict
"""How the owner uses Beacon itself (task 2496, docs/design/2026-12-usage-sensing.md): the collector's store.

Every hub page loads web/ux.js (through web/hub.js). It names what he taps and what is on his screen after the
parts listed once in web/ux-map.json, and posts batches here. Only his own device counts: the hub keeps a batch
only when the caller is his tailnet login (an agent's token, a tagged server, anyone else: dropped with 204, so a
headless check never fills his numbers). Raw events are kept as they came, forever (his rule: raw inputs are the
asset); every number on the Usage map page is counted from them on read.

POST /api/ux   {"v": 1, "device": "phone"|"desktop", "build": "...", "vw": 390, "vh": 844, "events": [...]}
               each event {"t": epoch ms, "k": kind, "page": "/tasks", "part": "tasks.add" | null, "ms": n, ...}
GET  /api/ux?days=14&device=phone   the counted view: health, pages, parts (each with last_tap and last_seen, all
                                    time), taps on no named part, nav paths
POST /api/ux/agent {"urls": ["http://beacon/team"], "machine": "box1"}   an agent is about to open a Beacon page in his
               own Chrome (`tasks hook-gate`, client/tasks): that tab carries his login and no webdriver flag, so its
               events reach the store; a tab whose first view opens that page within AGENT_BEFORE..AGENT_AFTER of
               the note is the agent's and is left out of every count (kept raw, flagged by this table)
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
from typing import Any, cast

from settings import local

KINDS = {
    'view',   # a page opened: hash, from (the page before), theme
    'leave',  # a stretch of a view ended (hidden or left): ms of this stretch, total of the view, depth, gone
    'gone',   # a view already hidden was then left: total
    'seen',   # a part was on his screen in a stretch: ms, share and top at first sight; again = not its first stretch
    'tap',    # a tap or click: part (or null) and what (the element in words)
    'hover',  # desktop: the pointer rested on a part over 600 ms: ms
    'rage',   # 3+ taps on one spot within a second
    'dead',   # a tap that changed nothing within a second (no navigation, no page change, no request)
    'search',  # ⌘K: q, and opened (false = he searched and opened nothing)
}
DEVICES = ('phone', 'desktop')
BATCH_MAX = 500          # events in one post; the page sends every 15 s, so this is minutes of hard tapping
BODY_MAX = 256 * 1024
TEXT_MAX = 160
EXTRA_MAX = 600           # the JSON of an event's own fields
QUICK_BACK_MS = 5000      # left within 5 s of opening: he went the wrong way
DAY_SEC = 86400
AGENT_BEFORE, AGENT_AFTER = 10, 90  # s: a tab's view counts as the agent's when it opens this close to its note

SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS ux_events (
        id INTEGER PRIMARY KEY,
        at REAL NOT NULL,          -- when it happened, the page's clock (epoch s)
        got REAL NOT NULL,         -- when the hub stored it
        device TEXT NOT NULL,
        page TEXT NOT NULL,
        part TEXT,
        kind TEXT NOT NULL,
        ms INTEGER,
        data TEXT,                 -- the event's own fields as JSON
        build TEXT,
        vw INTEGER, vh INTEGER,
        uid TEXT                   -- the page's own id for the event: a batch sent twice (the page closed before
                                   -- the answer came) is stored once
    )''',
    'CREATE INDEX IF NOT EXISTS ux_events_at ON ux_events(at)',
    'CREATE UNIQUE INDEX IF NOT EXISTS ux_events_uid ON ux_events(uid)',
    'CREATE INDEX IF NOT EXISTS ux_events_got ON ux_events(got)',
    'CREATE INDEX IF NOT EXISTS ux_events_part ON ux_events(part, kind, at)',  # each part's last use, at once
    '''CREATE TABLE IF NOT EXISTS ux_agent_opens (
        id INTEGER PRIMARY KEY,
        at REAL NOT NULL,          -- when the hub heard the agent's browser was told to open it (hub clock, epoch s)
        page TEXT NOT NULL,        -- the page's path, as web/ux.js names it without the hash ("/machines")
        machine TEXT               -- where the session that drove the browser runs
    )''',
    'CREATE INDEX IF NOT EXISTS ux_agent_opens_at ON ux_agent_opens(at)',
    '''CREATE TABLE IF NOT EXISTS ux_agent_tabs (
        tab TEXT PRIMARY KEY,      -- a tab an agent drove (web/ux.js's tab id): its events are kept, never counted
        at REAL NOT NULL,          -- its first view (page clock, epoch s)
        page TEXT NOT NULL         -- the page it opened on
    )''',
    # a tab's earlier views, found at once when a new view arrives
    "CREATE INDEX IF NOT EXISTS ux_events_tab ON ux_events(json_extract(data, '$.tab'), at) WHERE kind = 'view'",
)
# A tab is the agent's when its first view opened the page an agent was sent to, close to the note. Flagged once,
# when the view or the note arrives (whichever comes second), so a read only looks the tab up in ux_agent_tabs.
# Only a tab's first view: his own tab that reloads or moves to the same page meanwhile stays his.
FLAG_TABS = '''INSERT OR IGNORE INTO ux_agent_tabs (tab, at, page)
    SELECT json_extract(e.data, '$.tab'), e.at, e.page FROM ux_events e JOIN ux_agent_opens o
      ON e.at BETWEEN o.at - ? AND o.at + ?
     AND (e.page = o.page OR substr(e.page, 1, length(o.page) + 1) = o.page || '#')
    WHERE e.kind = 'view' AND e.got BETWEEN ? AND ? AND o.at BETWEEN ? AND ?
      AND json_extract(e.data, '$.tab') IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM ux_events f WHERE f.kind = 'view'
                      AND json_extract(f.data, '$.tab') = json_extract(e.data, '$.tab') AND f.at < e.at)'''
FLAG_LATE = 3600  # s: a batch reaches the hub this long after its view at most (a phone back online)
# events of the tabs an agent drove are kept but never counted: every read below leaves those tabs out (written out
# in each query, since a query built from parts is what SQL injection looks like to the lint)


Event = dict[str, Any]


def _text(v: object, limit: int = TEXT_MAX) -> str | None:
    if v is None:
        return None
    s = ' '.join(str(v).split())[:limit]
    return s or None


def _int(v: object, lo: int = 0, hi: int = 10 ** 9) -> int | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return max(lo, min(hi, int(v)))


def map_path() -> str:
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'ux-map.json')


def load_map(path: str | None = None) -> dict[str, Any]:
    """The feature map: {"pages": {id: {"label", "href"}}, "parts": [{"id", "page", "label", "kind", "selector"}]}."""
    try:
        with open(path or map_path(), encoding='utf-8') as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {'pages': {}, 'parts': []}
    return cast('dict[str, Any]', got) if isinstance(got, dict) else {'pages': {}, 'parts': []}


def clean(body: object, now: float) -> tuple[list[tuple[Any, ...]], str | None]:
    """The rows to store from one posted batch, or ([], why) when the batch is not one."""
    if not isinstance(body, dict):
        return [], 'expected a JSON object'
    b = cast('dict[str, Any]', body)
    device = b.get('device')
    if device not in DEVICES:
        return [], 'device: phone or desktop'
    events = b.get('events')
    if not isinstance(events, list):
        return [], 'events: expected a list'
    evs = cast('list[Any]', events)
    if len(evs) > BATCH_MAX:
        return [], f'events: at most {BATCH_MAX} in one batch'
    build, vw, vh = _text(b.get('build'), 40), _int(b.get('vw'), 0, 20000), _int(b.get('vh'), 0, 20000)
    rows: list[tuple[Any, ...]] = []
    for raw in evs:
        if not isinstance(raw, dict):
            continue
        e = cast('dict[str, Any]', raw)
        kind, page, t = e.get('k'), _text(e.get('page'), 120), e.get('t')
        if kind not in KINDS or not page or not page.startswith('/'):
            continue
        if isinstance(t, bool) or not isinstance(t, (int, float)):
            continue
        at = t / 1000
        if not now - 30 * DAY_SEC < at < now + 600:  # a page clock far off, or a replayed old buffer: not his day
            continue
        extra = {k: v for k, v in e.items() if k not in ('k', 'page', 'part', 't', 'ms', 'i')
                 and isinstance(v, (str, int, float, bool)) and len(k) <= 20}
        extra = {k: (_text(v) if isinstance(v, str) else v) for k, v in extra.items()}
        data = json.dumps(extra, ensure_ascii=False, separators=(',', ':')) if extra else None
        if data and len(data) > EXTRA_MAX:
            data = None
        rows.append((at, now, device, page, _text(e.get('part'), 80), kind, _int(e.get('ms'), 0, DAY_SEC * 1000),
                     data, build, vw, vh, _text(e.get('i'), 40)))
    return rows, None


HOME = '/tasks'  # the bare hub name opens on the tasks, and web/ux.js names that view after the tab its header marks


def page_path(url: str, moved: dict[str, str] | None = None) -> str:
    """A page's path as web/ux.js names it without its hash: "http://beacon/machines/#x" -> "/machines"; the bare
    name is the tasks, and an old path the hub redirects (`moved`: hub/server.py MOVED) is the page it lands on."""
    url = url.strip()
    path = urllib.parse.urlsplit(url if url.startswith('/') or '//' in url else 'http://' + url).path
    page = '/' + re.sub(r'/+$', '', path).lstrip('/') if path.strip('/') else '/'
    page = (moved or {}).get(page, page)
    return HOME if page == '/' else page


def _top(counts: dict[Any, int], n: int) -> list[tuple[Any, int]]:
    return sorted(counts.items(), key=lambda x: -x[1])[:n]


class Tally:
    """Counts raw events into pages, parts, taps on no named part, paths between pages and searches that missed."""

    def __init__(self) -> None:
        self.pages: dict[str, dict[str, Any]] = {}
        self.parts: dict[str, dict[str, Any]] = {}
        self.unnamed: dict[tuple[str, str], int] = {}
        self.paths: dict[tuple[str, str], int] = {}
        self.misses: dict[str, int] = {}

    def page(self, p: str) -> dict[str, Any]:
        return self.pages.setdefault(p, {'page': p, 'views': 0, 'ms': 0, 'taps': 0, 'quick_backs': 0, 'rage': 0,
                                         'dead': 0, 'depth': [], 'days': set()})

    @staticmethod
    def blank(pid: str, p: str) -> dict[str, Any]:
        return {'id': pid, 'page': p, 'seen': 0, 'seen_ms': 0, 'taps': 0, 'hover_ms': 0, 'hovers': 0,
                'rage': 0, 'dead': 0, 'share': []}

    def part(self, pid: str, p: str) -> dict[str, Any]:
        return self.parts.setdefault(pid, self.blank(pid, p))

    def add(self, kind: str, page: str, part: str | None, at: float, ms: int, data: dict[str, Any]) -> None:
        pg = self.page(page)
        if kind == 'view':
            pg['views'] += 1
            pg['days'].add(local(at).date().isoformat())
            src = data.get('from')
            if isinstance(src, str) and src != page:
                self.paths[(src, page)] = self.paths.get((src, page), 0) + 1
        elif kind in ('leave', 'gone'):
            self.leave(pg, kind, ms, data)
        elif kind == 'search':
            if not data.get('opened') and data.get('q'):
                q = str(data['q']).lower()
                self.misses[q] = self.misses.get(q, 0) + 1
        elif kind == 'tap':
            self.tap(pg, page, part, data)
        elif part:
            self.on_part(pg, kind, self.part(part, page), ms, data)
        elif kind in ('rage', 'dead'):  # a page's struggles count with or without a named part
            pg[kind] += 1

    @staticmethod
    def leave(pg: dict[str, Any], kind: str, ms: int, data: dict[str, Any]) -> None:
        if kind == 'leave':
            pg['ms'] += ms
            if isinstance(data.get('depth'), (int, float)):
                pg['depth'].append(data['depth'])
        total = data.get('total')
        total = total if isinstance(total, (int, float)) else ms
        if (kind == 'gone' or data.get('gone')) and total < QUICK_BACK_MS:  # the whole view was short: wrong turn
            pg['quick_backs'] += 1

    def tap(self, pg: dict[str, Any], page: str, part: str | None, data: dict[str, Any]) -> None:
        pg['taps'] += 1
        if part:
            self.part(part, page)['taps'] += 1
        else:
            what = str(data.get('what') or '?')
            self.unnamed[(page, what)] = self.unnamed.get((page, what), 0) + 1

    @staticmethod
    def on_part(pg: dict[str, Any], kind: str, pt: dict[str, Any], ms: int, data: dict[str, Any]) -> None:
        if kind == 'seen':
            pt['seen'] += 0 if data.get('again') else 1  # once per view, however often he came back to it
            pt['seen_ms'] += ms
            if isinstance(data.get('share'), (int, float)):
                pt['share'].append(data['share'])
        elif kind == 'hover':
            pt['hovers'] += 1
            pt['hover_ms'] += ms
        elif kind in ('rage', 'dead'):
            pt[kind] += 1
            pg[kind] += 1

    @staticmethod
    def finish(got: dict[str, Any], p: dict[str, Any]) -> dict[str, Any]:
        share = cast('list[float]', got['share'])
        return {'id': p.get('id'), 'page': p.get('page') or got['page'], 'label': p.get('label'),
                'kind': p.get('kind'), 'seen': got['seen'], 'seen_s': round(got['seen_ms'] / 1000),
                'taps': got['taps'], 'hovers': got['hovers'], 'hover_s': round(got['hover_ms'] / 1000),
                'rage': got['rage'], 'dead': got['dead'],
                'share': round(sum(share) / len(share), 2) if share else None}

    def result(self, fmap: dict[str, Any], last: dict[str, dict[str, float | None]] | None = None) -> dict[str, Any]:
        listed = cast('list[object]', fmap.get('parts') or [])
        known = {p['id']: p for p in (cast('dict[str, Any]', x) for x in listed if isinstance(x, dict))}
        parts = dict(self.parts)
        # every mapped part, used or not ("never on screen" is a finding too), then any named part the map lacks
        out = [self.finish(parts.pop(pid, None) or self.blank(pid, ''), p) for pid, p in known.items()]
        out += [self.finish(got, {'id': got['id'], 'label': got['id']}) for got in parts.values()]
        for p in out:  # when he last tapped it or had it on screen, ever (not only in this range)
            p.update((last or {}).get(str(p['id']), {'last_tap': None, 'last_seen': None}))
        pages: list[dict[str, Any]] = [{**{k: v for k, v in pg.items() if k not in ('depth', 'days')},
                  'depth': round(sum(pg['depth']) / len(pg['depth'])) if pg['depth'] else None,
                  'active_days': len(pg['days'])} for pg in self.pages.values()]
        return {
            'pages': sorted(pages, key=lambda x: -x['views']), 'parts': out,
            'unnamed_taps': [{'page': p, 'what': w, 'n': n} for (p, w), n in _top(self.unnamed, 40)],
            'paths': [{'from': a, 'to': b, 'n': n} for (a, b), n in _top(self.paths, 30)],
            'search_misses': [{'q': q, 'n': n} for q, n in _top(self.misses, 20)],
        }


class Ux:
    def __init__(self, store: Any, map_file: str | None = None, clock: Any = time.time,
                 moved: dict[str, str] | None = None):
        self.store, self.map_file, self.clock = store, map_file, clock
        self.moved = moved or {}  # old paths the hub redirects: {"/questions": "/decisions"}
        with store.connect() as con:
            for sql in SCHEMA:
                con.execute(sql)

    def save(self, body: object) -> dict[str, Any]:
        rows, why = clean(body, self.clock())
        if why:
            raise ValueError(why)
        if rows:
            with self.store.connect() as con:
                before = con.total_changes
                con.executemany('INSERT OR IGNORE INTO ux_events (at, got, device, page, part, kind, ms, data, build, '
                                'vw, vh, uid) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)', rows)
                stored = con.total_changes - before
                now = rows[0][1]  # this batch's arrival (got), the same for every row
                con.execute(FLAG_TABS, (AGENT_BEFORE, AGENT_AFTER, now, now,
                                        now - FLAG_LATE - AGENT_AFTER, now + AGENT_BEFORE))
        else:
            stored = 0
        return {'ok': True, 'stored': stored, 'repeated': len(rows) - stored}

    # ------------------------------------------------------------ the agents' own visits

    def agent_open(self, body: object) -> dict[str, Any]:
        """Notes that an agent is about to open Beacon pages in his Chrome (see the module's doc): {"urls": [...]}
        (or one "url")."""
        b = cast('dict[str, Any]', body) if isinstance(body, dict) else {}
        raw = b['urls'] if 'urls' in b else [b.get('url')]
        urls = [u for u in cast('list[object]', raw) if isinstance(u, str) and u.strip()] if isinstance(raw, list) else []
        if not 0 < len(urls) == len(cast('list[object]', raw)) or len(urls) > 20:
            raise ValueError('urls: expected 1 to 20 strings')
        pages = [page_path(u, self.moved) for u in urls]
        now, machine = self.clock(), _text(b.get('machine'), 40)
        with self.store.connect() as con:
            con.executemany('INSERT INTO ux_agent_opens (at, page, machine) VALUES (?, ?, ?)',
                            [(now, p, machine) for p in pages])
            # the tab's view already arrived (a batch sent before the note landed)
            con.execute(FLAG_TABS, (AGENT_BEFORE, AGENT_AFTER, now - AGENT_BEFORE, now + FLAG_LATE, now, now))
        return {'ok': True, 'pages': pages}

    @staticmethod
    def agent_tabs(con: Any, since: float) -> list[str]:
        """The tabs an agent drove whose first view came after `since` (see FLAG_TABS)."""
        return [r['tab'] for r in con.execute('SELECT tab FROM ux_agent_tabs WHERE at > ? ORDER BY tab', (since,))]

    # ------------------------------------------------------------ the counted view

    def health(self) -> dict[str, Any]:
        """Is collecting alive: his events in the last day per device, and how many views agents made meanwhile."""
        now = self.clock()
        with self.store.connect() as con:
            last = con.execute("SELECT max(got) AS got, min(at) AS first FROM ux_events "
                               "WHERE coalesce(json_extract(data, '$.tab'), '') NOT IN (SELECT tab FROM ux_agent_tabs)",
                               ).fetchone()
            day = con.execute("SELECT device, count(*) AS n FROM ux_events WHERE got > ? "
                              "AND coalesce(json_extract(data, '$.tab'), '') NOT IN (SELECT tab FROM ux_agent_tabs) "
                              'GROUP BY device', (now - DAY_SEC,)).fetchall()
            left = con.execute("SELECT count(*) AS n FROM ux_events WHERE kind = 'view' AND got > ? "
                               "AND coalesce(json_extract(data, '$.tab'), '') IN (SELECT tab FROM ux_agent_tabs)",
                               (now - DAY_SEC,)).fetchone()['n']
        per = {r['device']: r['n'] for r in day}
        return {'last_at': last['got'], 'since': last['first'], 'events_24h': sum(per.values()),
                'devices_24h': per, 'agent_views_24h': left, 'state': 'off' if not last['got'] else
                ('ok' if now - last['got'] < DAY_SEC else 'quiet')}

    def view(self, days: int = 14, device: str | None = None) -> dict[str, Any]:
        days = max(1, min(int(days), 365))
        since = self.clock() - days * DAY_SEC
        sql = ("SELECT at, device, page, part, kind, ms, data FROM ux_events WHERE at > ? "
               "AND coalesce(json_extract(data, '$.tab'), '') NOT IN (SELECT tab FROM ux_agent_tabs)")
        with self.store.connect() as con:
            if device in DEVICES:
                rows = con.execute(sql + ' AND device = ? ORDER BY at', (since, device)).fetchall()
            else:
                rows = con.execute(sql + ' ORDER BY at', (since,)).fetchall()
            last = self.last_used(con)
        tally = Tally()
        for r in rows:
            tally.add(r['kind'], r['page'], r['part'], r['at'], r['ms'] or 0, json.loads(r['data']) if r['data'] else {})
        fmap = load_map(self.map_file)
        return {'days': days, 'device': device if device in DEVICES else 'all', 'health': self.health(),
                'map_pages': fmap.get('pages') or {}, **tally.result(fmap, last)}

    @staticmethod
    def last_used(con: Any) -> dict[str, dict[str, float | None]]:
        """Each part's last tap and last time on his screen, over all time: {part: {"last_tap", "last_seen"}}.
        Read by the Usage map and the feature map (task 2497), which shows "last used" per feature."""
        rows = con.execute("SELECT part, max(CASE WHEN kind = 'tap' THEN at END) AS tap, "
                           "max(CASE WHEN kind = 'seen' THEN at END) AS seen FROM ux_events "
                           "WHERE part IS NOT NULL "
                           "AND coalesce(json_extract(data, '$.tab'), '') NOT IN (SELECT tab FROM ux_agent_tabs) "
                           "GROUP BY part").fetchall()
        return {r['part']: {'last_tap': r['tap'], 'last_seen': r['seen']} for r in rows}

    def last(self) -> dict[str, dict[str, float | None]]:
        with self.store.connect() as con:
            return self.last_used(con)

    # ------------------------------------------------------------ Labs

    def labs_parts(self, days: int = 14) -> dict[str, Any]:
        """Labs: every part of every page with how much he used it, least used first."""
        v = self.view(days)
        items = [{'icon': '🫥' if not p['seen'] else ('👆' if p['taps'] else '👀'),
                  'title': f"{p['label']} ({p['page']})",
                  'sub': f"on screen {p['seen']} times · tapped {p['taps']} times"
                         + (f" · {p['rage']} angry taps" if p['rage'] else ''),
                  'tone': 'warn' if p['seen'] >= 20 and not p['taps'] else 'good'}
                 for p in sorted(v['parts'], key=lambda p: (p['taps'], p['seen']))]
        return {'kind': 'items', 'count': len(items), 'items': items}
