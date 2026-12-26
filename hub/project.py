# pyright: strict
"""One project's own page at http://beacon/project?k=<key>: what it earns, what shipped, its AI use, his time, a diary.

Tapping a project on Team, Week or a task opens it (task 2567: the cards showed projects but led nowhere). Nothing is
stored here; each part is read where it already lives, over the last DAYS local days, and a part no source covers is
None and says so, never a 0:

  who      the Team card (hub/studio.py): name, picture, the words it is doing now. `hq` is every folder in settings
           `projects.hq.folders`, added up; any other key is one folder.
  money    the Team results' own parts (hub/outcomes.py) of the platform that names this project: the Roblox game
           (the collector's `now.name`, else settings `rank.game_name`) or the one app in the App Store report. Two apps
           in one report are one total, so neither gets it. Bank income and invoices have no project: never split.
  shipped  App Store versions, Roblox updates and site deploys (the same rows as Team's Shipped card) whose name is the
           project's. A project none of them ever named has no source: None. Finished tasks are counted apart.
  ai       this hub's usage store, filtered to the folders as on /usage: work value at API list price (not money
           spent), agent hours, messages, models.
  time     his own hours (hub/hours.py).
  diary    the last DIARY days: how each session he drove ended (hub/week.py), tasks closed, what went live.

  GET /api/project         every project, for the picker
  GET /api/project?k=<key> one project; his login or the token only (it shows what the agents wrote back, like /week)
"""
import datetime
import re
import sqlite3
import time
import unicodedata
from typing import Any, cast

import aijobs
import outcomes
import settings
import store as store_mod
import studio as studio_mod
import week
from swr import SWR

Obj = dict[str, Any]

DAYS = 30
DIARY = 14
BASE_FRESH, BASE_STALE = 120, 900  # the corpus read is seconds long and the same for every project: shared
OUT = cast(Any, outcomes)  # hub/outcomes.py, store.py, aijobs.py and studio.py are older than the strict types
PLATFORMS = {'roblox': ('roblox_visits', 'roblox_new', 'roblox_payers', 'robux_kc'),
             'appstore': ('appstore_seen', 'appstore_new', 'appstore_paid', 'appstore_kc')}
SITES = ('vercel', 'cloudflare')


def obj(value: object) -> Obj:
    """A part of the collector's report as a dict; {} when it is not there."""
    return cast(Obj, value) if isinstance(value, dict) else {}


# ------------------------------------------------------------ pure rules (tests/test_project.py)

def norm(text: object) -> str:
    """A name with only its letters and digits: "Snow Game" and `snow-game` are one name."""
    return re.sub(r'[^a-z0-9]', '', unicodedata.normalize('NFKD', str(text or '')).lower())


def span(today: str, days: int) -> list[str]:
    last = datetime.date.fromisoformat(today)
    return [(last - datetime.timedelta(days=days - 1 - i)).isoformat() for i in range(days)]


def owner_of(site: str, names: dict[str, str]) -> str | None:
    """The project a site belongs to: its whole name, else its longest start that is a project's name
    (`habit-app-legal` is the habit app's; `snow-game-stats` is its own project when one has that name)."""
    parts = str(site).split('-')
    for n in range(len(parts), 0, -1):
        got = names.get(norm('-'.join(parts[:n])))
        if got:
            return got
    return None


def series_of(series: dict[str, dict[str, float]], key: str, dates: list[str], through: str | None) -> list[float | None]:
    """A platform's value per day; None = a day it has not reported (or never counted)."""
    share = float(OUT.ROBUX_SHARE) if key == 'robux_kc' else 1
    return [None if (through and d > through) or key not in series.get(d, {}) else round(series[d][key] * share, 1)
            for d in dates]


class Project:
    def __init__(self, store: Any, studio: Any, week_page: week.Week, hours: Any, results: Any) -> None:
        self.store, self.studio, self.week, self.hours, self.results = store, studio, week_page, hours, results
        self.kept: Any = cast(Any, SWR)(limit=2)

    # ------------------------------------------------------------ who

    def folders(self, key: str) -> list[str]:
        """The store's project names that make up this page."""
        if key == 'hq':
            return list(cast(list[str], obj(settings.CONFIG['projects'].get('hq')).get('folders') or []))
        return [key]

    def known(self, key: str) -> bool:
        """A project with a page: named in the settings, or with a task or his time; never a throwaway folder."""
        if key == 'hq' or key in self.studio.projects:
            return True
        if not key or cast(Any, studio_mod).LOOSE.search(key):
            return False
        return key in settings.PROJECT_NAMES or self.has_task(key) or any(
            key in d['projects'] for d in self.base()['hours']['days'])

    def has_task(self, key: str) -> bool:
        with self.store.connect() as con:
            try:
                return bool(con.execute('SELECT 1 FROM tasks WHERE project = ? LIMIT 1', (key,)).fetchone())
            except sqlite3.OperationalError:  # no tasks table
                return False

    def card(self, key: str) -> Obj:
        team = self.studio.view()
        for p in [*team['projects'], *team['resting']]:
            if p['key'] == key:
                return p
        p = self.studio.card_of(key)
        return {'key': key, 'name': p['name'], 'what': p.get('what') or '', 'stage': p.get('stage'),
                'icon': cast(Any, studio_mod).icon_of(key)}

    def names(self, key: str) -> dict[str, str]:
        """{name without spaces and dashes: project key} of every named project, plus this one."""
        out: dict[str, str] = {}
        named = {**{k: k for k in settings.PROJECT_NAMES}, **{k: k for k in self.studio.projects if k != 'hq'}, key: key}
        for k in named:
            words = [k, settings.PROJECT_NAMES.get(k), obj(settings.CONFIG['projects'].get(k)).get('name')]
            out.update({norm(w): k for w in words if len(norm(w)) >= 3})
        return out

    # ------------------------------------------------------------ what every project's page shares

    def base(self) -> Obj:
        got: Obj = self.kept.get('base', self.read_base, fresh=BASE_FRESH, stale=BASE_STALE)
        return got

    def read_base(self) -> Obj:
        """His hours, how his sessions ended and the closed tasks, over every project."""
        today = str(self.store.today())
        dates = span(today, DIARY)
        start, end = self.store.day_bounds(dates[0])[0], self.store.day_bounds(today)[1]
        threads = week.read_corpus(self.week.db, start, end, week.markers())
        ss = [t for t in threads or [] if week.driven(t)]
        self.week.place(ss, self.week.links([t['id'] for t in ss]), self.week.task_sets(start, end)['by_id'], (start, end))
        return {'today': today, 'corpus': threads is not None, 'sessions': ss, 'hours': self.hours.view(DAYS),
                'closed': self.closed(self.store.day_bounds(span(today, DAYS)[0])[0])}

    def closed(self, since: float) -> list[Obj]:
        with self.store.connect() as con:
            try:
                rows = con.execute("SELECT id, project, title, closed_at FROM tasks WHERE status = 'done' AND closed_at >= ?",
                                   (since,)).fetchall()
            except sqlite3.OperationalError:  # no tasks table
                return []
        return [dict(r) for r in rows]

    def warm(self) -> None:
        """The slow reads after a start: the shared base, and the tools card's dozen folders in the store's own cache."""
        self.ai(self.folders('hq'), span(self.base()['today'], DAYS))

    # ------------------------------------------------------------ the parts

    def ai(self, folders: list[str], dates: list[str]) -> Obj:
        """Work value, agent hours, messages and models, the numbers /usage shows for the same folders and days."""
        tot: Obj = {'cost': 0.0, 'active_min': 0, 'prompts': 0, 'sessions': 0, 'calls': 0, 'unpriced_calls': 0}
        days: dict[str, Obj] = {d: {'cost': 0.0, 'active_min': 0} for d in dates}
        models: dict[str, Obj] = {}
        lib = cast(Any, store_mod)
        through = self.usage_through()
        for folder in folders:
            aggs = self.store.day_aggs(dates, (None, None, folder))
            for d, a in aggs.items():
                days[d]['cost'] += a['total']['cost']
                days[d]['active_min'] += a['total']['active_min']
            got = lib.finalize(lib.merge(aggs[d] for d in dates))
            for f in tot:
                tot[f] += got['totals'][f]
            for m in got['by_model']:
                x = models.setdefault(m['name'], {'name': cast(Any, aijobs).model_name(m['name']), 'family': m['family'],
                                                  'cost': 0.0, 'calls': 0, 'unpriced_calls': 0})
                for f in ('cost', 'calls', 'unpriced_calls'):
                    x[f] += m[f]
        rows = sorted((m for m in models.values() if m['calls']), key=lambda m: (-m['cost'], -m['calls']))
        for m in rows:  # a model with no list price has no value to show, which is not $0
            m['cost'] = None if m['unpriced_calls'] == m['calls'] else round(m['cost'], 2)
        priced = tot['calls'] == 0 or tot['unpriced_calls'] < tot['calls']
        for d in dates:  # after the collectors' last report a day is unknown, not idle
            days[d] = {'cost': None, 'active_min': None} if d > through else {**days[d], 'cost': round(days[d]['cost'], 2)}
        return {**tot, 'cost': round(tot['cost'], 2) if priced else None, 'models': rows, 'through': through, 'by_day': days}

    def usage_through(self) -> str:
        """The last local day any collector reported a session on; '' on a fresh hub."""
        with self.store.connect() as con:
            newest = con.execute('SELECT MAX(ts) FROM events').fetchone()[0]
        return str(self.store.local_date(newest)) if newest else ''

    def platforms(self, key: str, sources: Obj) -> list[tuple[str, list[str]]]:
        """(platform, the names it reports) for each platform whose report names this project."""
        game = obj(obj(sources.get('roblox')).get('now')).get('name') or settings.CONFIG['rank'].get('game_name')
        apps = list(cast(list[str], obj(sources.get('appstore')).get('apps') or []))
        names = self.names(key)
        mine = set(self.folders(key))
        return [(p, reported) for p, reported in (('roblox', [str(game)] if game else []), ('appstore', apps))
                if any(names.get(norm(n)) in mine for n in reported)]

    def money(self, key: str, data: tuple[Any, ...], dates: list[str]) -> Obj:
        """The platform's own numbers over the page's days, each with its source and age (hub/outcomes.py Period)."""
        series, releases, sources, _, robux_ever = data
        period = self.period(series, releases, sources, robux_ever, dates)
        specs = {s[2]: s for s in OUT.PARTS}
        parts: list[Obj] = []
        for platform, reported in self.platforms(key, sources):
            for k in PLATFORMS[platform]:
                p: Obj = period.part(specs[k])
                src = obj(sources.get(specs[k][3]))
                through = obj(src.get('through_by')).get(k) or src.get('through')
                p = {**p, 'key': k, 'card': specs[k][0], 'days': series_of(series, k, dates, through),
                     'label': str(p['label']).replace('his half', 'your half')}  # the page talks to him
                if len(reported) > 1:  # one total for several apps: nobody's number
                    p = {**p, 'value': None, 'ok': False, 'state': 'shared', 'days': [],
                         'age': 'one total for ' + ', '.join(reported)}
                parts.append(p)
        kc = [p for p in parts if p['card'] == 'money']
        known = [p for p in kc if p['ok']]
        return {'wired': bool(kc), 'parts': parts, 'kc': sum(p['value'] for p in known) if known else None,
                'counted': any(p.get('counted', True) for p in known)}

    @staticmethod
    def period(series: Obj, releases: list[Obj], sources: Obj, robux_ever: float, dates: list[str]) -> Any:
        first, last = (datetime.date.fromisoformat(d) for d in (dates[0], dates[-1]))
        ever = OUT.cashable_robux(series, sources, robux_ever)
        return OUT.Period((series, releases, sources, ever), 'days', first, last, time.time())

    def shipped(self, key: str, data: tuple[Any, ...], dates: list[str]) -> Obj:
        """What went live in the page's days, newest first; `known` False when no source ever named this project."""
        series, releases, sources, _, robux_ever = data
        names, mine = self.names(key), set(self.folders(key))
        period = self.period(series, releases, sources, robux_ever, dates)
        sites = {n: ds for n, ds in period.sites().items() if owner_of(n, names) in mine}
        items: list[Obj] = [{'day': d, 'kind': 'web', 'what': OUT.site_name(n)} for n, ds in sites.items() for d in ds]
        past = any(r['kind'] == 'web' and owner_of(r['what'], names) in mine for r in releases)
        for r in releases:
            if r['kind'] in ('appstore', 'roblox') and self.names_it(r['what'], names, mine):
                items.append({'day': r['day'], 'kind': r['kind'], 'what': r['what']})
        now = sorted((x for x in items if dates[0] <= x['day'] <= dates[-1]), key=lambda x: (x['day'], x['what']), reverse=True)
        platforms = [p for p, _ in self.platforms(key, sources)]
        known = bool(items or past or platforms)
        reads = platforms if platforms and not (sites or past) else [*platforms, *SITES]
        down = [OUT.SOURCES[s][0] for s in reads if not obj(sources.get(s)).get('ok')]
        return {'known': known, 'items': now, 'down': down}

    @staticmethod
    def names_it(what: str, names: dict[str, str], mine: set[str]) -> bool:
        """A release line starts with the app's or game's name ("Snow Game update on Roblox"): the longest name wins."""
        line = norm(what)
        best = max((n for n in names if line.startswith(n)), key=len, default='')
        return names.get(best) in mine

    def diary(self, folders: list[str], base: Obj, shipped: list[Obj]) -> list[Obj]:
        """One entry per local day with something in it, newest first."""
        dates = set(span(base['today'], DIARY))
        ss = [t for t in base['sessions'] if t['project'] in folders and t['at']]
        said = {i for t in ss if t['state'] == 'done' for i in t['tasks']}  # a session's ✅ line already says it
        rows: list[tuple[str, Obj]] = [
            (self.store.local_date(t['at']), {'kind': 'session', 'id': t['id'], 'text': t['line'] or 'No last words kept',
                                              'state': t['state'], 'task': (t['tasks'] or [None])[0], 'at': t['at']}) for t in ss]
        rows += [(self.store.local_date(t['closed_at']), {'kind': 'task', 'id': t['id'], 'text': t['title'], 'state': 'done',
                                                          'task': t['id'], 'at': t['closed_at']})
                 for t in base['closed'] if t['project'] in folders and t['id'] not in said]
        rows += [(x['day'], {'kind': 'shipped', 'text': x['what'], 'state': 'live', 'at': None}) for x in shipped]
        out: dict[str, list[Obj]] = {}
        for day, row in rows:
            if day in dates:
                out.setdefault(day, []).append(row)
        order = {'live': 0, 'done': 1, 'needs': 2, 'stuck': 2, 'none': 3}
        return [{'date': d, 'lines': sorted(v, key=lambda x: (order.get(x['state'], 3), -(x['at'] or 0)))}
                for d, v in sorted(out.items(), reverse=True)]

    # ------------------------------------------------------------ the views

    def view(self, key: str) -> Obj:
        base = self.base()
        dates = span(base['today'], DAYS)
        folders, card = self.folders(key), self.card(key)
        data = self.results.load(400)
        ai = self.ai(folders, dates)
        ok = bool(base['hours']['corpus']['ok'])
        mine = {d['date']: sum(m for p, m in d['projects'].items() if p in folders) for d in base['hours']['days']}
        days = [{'date': d, **ai['by_day'][d], 'mine': mine.get(d, 0) if ok else None} for d in dates]
        shipped = self.shipped(key, data, dates)
        return {'at': time.time(), 'key': key, 'folders': folders if key == 'hq' else [],
                **{f: card.get(f) for f in ('name', 'what', 'icon', 'kind', 'stage', 'state', 'doing')},
                'from': dates[0], 'to': dates[-1], 'days': days,
                'ai': {k: v for k, v in ai.items() if k != 'by_day'},
                'time': {'ok': ok, 'minutes': sum(mine.values()) if ok else None},
                'money': self.money(key, data, dates), 'shipped': shipped,
                'tasks_done': sum(1 for t in base['closed'] if t['project'] in folders),
                'diary': {'ok': bool(base['corpus']), 'span': DIARY, 'days': self.diary(folders, base, shipped['items'])}}

    def labs(self, top: int = 7) -> Obj:
        """The Labs source: his hours per project over the page's days, the rest as one row."""
        rows = [{'label': r['name'], 'value': round(r['mine'] / 60, 1)} for r in self.index()['projects'] if r['mine']]
        rest = round(sum(r['value'] for r in rows[top:]), 1)
        return {'kind': 'breakdown', 'unit': 'h', 'items': rows[:top] + ([{'label': 'Other', 'value': rest}] if rest else []),
                'span': f'last {DAYS} days'}

    def index(self) -> Obj:
        """Every project with a card on Team or in the settings, the ones he spent time on first."""
        team = self.studio.view()
        cards: dict[str, Obj] = {k: self.card(k) for k in self.studio.projects}
        cards.update({p['key']: p for p in [*team['projects'], *team['resting']]})
        hours = self.base()['hours']
        ok = bool(hours['corpus']['ok'])
        rows: list[Obj] = []
        for key, c in cards.items():
            minutes = sum(m for d in hours['days'] for p, m in d['projects'].items() if p in self.folders(key))
            rows.append({'key': key, **{f: c.get(f) for f in ('name', 'what', 'icon', 'kind', 'state')},
                         'mine': minutes if ok else None})
        return {'projects': sorted(rows, key=lambda r: (-(r['mine'] or 0), str(r['name']).lower())), 'days': DAYS}
