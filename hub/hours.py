# pyright: strict
"""His own hours per project per day: the time HE spent prompting, reading and thinking, never the agents' run time.

Read from ai-corpus (settings.corpus_db(), read-only), only in sessions he drove (hub/week.py driven(): 2+ typed
messages, no automation opener). Each message he typed is a span of his time:

  - from the agent's reply just before it in that session (he read it, thought, typed) up to the message,
  - when that gap is longer than `hours.cap_min` (he was away) or there is no reply before it (a session's first
    message), only the last `hours.first_min` minutes before it (he wrote it).

Spans of every session on every machine are merged into wall-clock time, so two sessions he juggled in the same
ten minutes count ten minutes once; a slice shared by several projects is split evenly between them, so the
projects of a day add up to the day. A message that starts with NOT_HIS, a marker in settings `hours.not_his` or
one of the Week page's automation markers is a script or a resume notice, not him. Messages he types while the
agent is still working (Claude Code's queued prompts) are not in ai-corpus yet, so the hours run a little low.
Time away from the keyboard (a walk to think) is not seen. Projects are the Week page's mapping (task, else usage, else folder).

  python3 hub/hours.py [days]   the table on the hub's box (USAGE_DB, the corpus from settings); the Shipped page
                                 reads Hours(...).view() (task 2557); the Today page reads by_hour() (hub/today.py).
"""
import datetime
import json
import logging
import os
import pathlib
import re
import sqlite3
from typing import Any, cast

import settings
import week

log = logging.getLogger('beacon.hours')

DAYS_MAX = 31


CAP_MIN = 15      # a longer gap after a reply: he was away
FIRST_MIN = 2     # what a message after a break (or a session's first) counts: he wrote it
# Messages Claude Code, the desktop app or a script types into a session he drove: resume notices after an error or a
# cut-off reply, the brief a session hands the side session it starts, and the app's event notices.
NOT_HIS = ('Your response above was cut off', 'Continue from where you left off',
           'Something went wrong while you were working', 'Background (from the session that started this one)')
EVENT = re.compile(r'<[a-z-]+-event[ >]')  # <side-sessions-event>, <ci-monitor-event> …


def rules() -> dict[str, Any]:
    """The rule, from settings `hours` when the deployment tunes it (cap_min, first_min, not_his), else the defaults."""
    section = cast(dict[str, Any], settings.CONFIG.get('hours') or {})
    return {'cap_min': float(section.get('cap_min') or CAP_MIN), 'first_min': float(section.get('first_min') or FIRST_MIN),
            'not_his': NOT_HIS + tuple(str(m) for m in cast(list[Any], section.get('not_his') or [])) + week.markers()}


# ------------------------------------------------------------ pure rules (tests/test_hours.py)

def spans(items: list[tuple[float, str, str]], cap: float, first: float, not_his: tuple[str, ...]) -> list[tuple[float, float]]:
    """His spans in one session: items are (epoch, 'user'|'assistant', text) in time order; cap and first in seconds."""
    out: list[tuple[float, float]] = []
    reply: float | None = None
    for ts, sender, text in items:
        if sender == 'assistant':
            reply = ts
            continue
        said = week.clean(text)
        if not week.is_typed(text) or said.startswith(not_his) or EVENT.match(said):
            continue
        gap = ts - reply if reply is not None else None
        out.append((ts - gap, ts) if gap is not None and gap <= cap else (ts - first, ts))
    return out


def split(spans_by_project: dict[str, list[tuple[float, float]]]) -> list[tuple[float, float, dict[str, float]]]:
    """Wall-clock slices [a, b) of all spans, each with the share every project active in it gets (shares add to 1)."""
    edges: list[tuple[float, int, str]] = []
    for proj, ss in spans_by_project.items():
        for a, b in ss:
            if b > a:
                edges += [(a, 1, proj), (b, -1, proj)]
    edges.sort(key=lambda e: (e[0], e[1]))
    active: dict[str, int] = {}
    out: list[tuple[float, float, dict[str, float]]] = []
    prev: float | None = None
    for at, step, proj in edges:
        live = [p for p, n in active.items() if n > 0]
        if prev is not None and at > prev and live:
            out.append((prev, at, {p: 1 / len(live) for p in live}))
        active[proj] = active.get(proj, 0) + step
        prev = at
    return out


def per_day(slices: list[tuple[float, float, dict[str, float]]], dates: list[str], tz: Any) -> list[dict[str, Any]]:
    """Minutes per local day and per project; a slice across midnight is cut there."""
    days: dict[str, dict[str, float]] = {d: {} for d in dates}
    for lo, b, shares in slices:
        a = lo
        while a < b:
            local = datetime.datetime.fromtimestamp(a, tz)
            nxt = datetime.datetime.combine(local.date() + datetime.timedelta(days=1), datetime.time(), tzinfo=tz).timestamp()
            end = min(b, nxt)
            day = days.get(local.date().isoformat())
            if day is not None:
                for p, share in shares.items():
                    day[p] = day.get(p, 0) + (end - a) / 60 * share
            a = end
    out: list[dict[str, Any]] = []
    for d, ps in days.items():  # whole minutes per project; the day is their sum, so the page always adds up
        shown = {p: round(m) for p, m in sorted(ps.items(), key=lambda kv: -kv[1]) if round(m) > 0}
        out.append({'date': d, 'minutes': sum(shown.values()), 'projects': shown})
    return out


def per_hour(slices: list[tuple[float, float, dict[str, float]]], tz: Any) -> dict[str, dict[int, dict[str, float]]]:
    """Minutes per local day, hour and project; a slice across the full hour is cut there."""
    out: dict[str, dict[int, dict[str, float]]] = {}
    for lo, hi, shares in slices:
        a = lo
        while a < hi:
            local = datetime.datetime.fromtimestamp(a, tz)
            end = min(hi, a + 3600 - (local.minute * 60 + local.second + local.microsecond / 1e6))
            cell = out.setdefault(local.date().isoformat(), {}).setdefault(local.hour, {})
            for p, share in shares.items():
                cell[p] = cell.get(p, 0) + (end - a) / 60 * share
            a = end
    return out


# ------------------------------------------------------------ the corpus

ITEMS = ("SELECT thread_id, ts, sender, CASE WHEN kind = 'session' THEN substr(text, 1, 400) ELSE text END FROM items "
         "WHERE source = ? AND ts >= ? AND ts < ? AND thread_id IN (SELECT value FROM json_each(?)) AND ("
         "(kind = 'session' AND sender IN ('user', 'assistant')) OR "
         "(kind = 'session-harness' AND sender = 'user' AND text LIKE '<system-reminder>%')) ORDER BY ts")


def read_items(db: str, ids: list[str], lo: float, hi: float) -> dict[str, list[tuple[float, str, str]]]:
    out: dict[str, list[tuple[float, str, str]]] = {i: [] for i in ids}
    con = sqlite3.connect(pathlib.Path(db).resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
    try:
        for tid, ts, sender, text in con.execute(ITEMS, (week.SOURCE, week.iso_utc(lo), week.iso_utc(hi),
                                                         json.dumps(ids))):
            out[tid].append((week.epoch(ts), sender, text or ''))
    finally:
        con.close()
    return out


class Hours:
    def __init__(self, store: Any, tasks: Any = None, labs: Any = None, corpus_db: str | None = None) -> None:
        self.store, self.tasks, self.labs = store, tasks, labs
        self.db: str = corpus_db or cast(str, settings.corpus_db())

    def view(self, days: int = 7, threads: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """His hours over the last `days` days; `threads`: these days' sessions, when the caller already read them."""
        days = max(1, min(DAYS_MAX, days))
        today = self.store.today()
        first = (datetime.date.fromisoformat(today) - datetime.timedelta(days=days - 1)).isoformat()
        start = datetime.datetime.combine(datetime.date.fromisoformat(first), datetime.time(), tzinfo=self.store.tz).timestamp()
        end = datetime.datetime.combine(datetime.date.fromisoformat(today) + datetime.timedelta(days=1), datetime.time(),
                                        tzinfo=self.store.tz).timestamp()
        dates = [(datetime.date.fromisoformat(first) + datetime.timedelta(days=i)).isoformat() for i in range(days)]
        r = rules()
        out: dict[str, Any] = {'from': first, 'to': today, 'rule': {k: r[k] for k in ('cap_min', 'first_min')},
                               'corpus': {'ok': False}, 'days': [{'date': d, 'minutes': 0, 'projects': {}} for d in dates],
                               'projects': [], 'minutes': 0}
        slices = self.slices(start, end, threads)
        if slices is None:
            return out
        out['days'] = per_day(slices, dates, self.store.tz)
        totals: dict[str, int] = {}
        for d in out['days']:
            for p, m in d['projects'].items():
                totals[p] = totals.get(p, 0) + m
        out['projects'] = [{'key': p, 'name': self.name(p), 'minutes': m}
                           for p, m in sorted(totals.items(), key=lambda kv: -kv[1])]
        out['minutes'] = sum(d['minutes'] for d in out['days'])
        out['corpus'] = {'ok': True}
        return out

    def slices(self, start: float, end: float,
               threads: list[dict[str, Any]] | None = None) -> list[tuple[float, float, dict[str, float]]] | None:
        """His time in [start, end) as wall-clock slices with each project's share; None when the corpus is away."""
        r = rules()
        if threads is None and os.path.exists(self.db):
            threads = week.read_corpus(self.db, start, end, week.markers())
        if threads is None:
            return None
        ss = [t for t in threads if week.driven(t)]
        try:
            items = read_items(self.db, [t['id'] for t in ss], start - r['cap_min'] * 60, end)
        except sqlite3.Error:
            log.exception('hours: the corpus could not be read: %s', self.db)
            return None
        self.place(ss, (start, end))
        by_project: dict[str, list[tuple[float, float]]] = {}
        for t in ss:
            by_project.setdefault(t['project'], []).extend(
                spans(items.get(t['id'], []), r['cap_min'] * 60, r['first_min'] * 60, r['not_his']))
        return split(by_project)

    def by_hour(self, first: str, last: str) -> dict[str, Any]:
        """{'ok', 'days': {date: {hour: {project: minutes}}}} for the days first..last (the Today page)."""
        after = (datetime.date.fromisoformat(last) + datetime.timedelta(days=1)).isoformat()
        lo, hi = (datetime.datetime.fromisoformat(d).replace(tzinfo=self.store.tz).timestamp() for d in (first, after))
        # a day more on both sides: a message after midnight reaches back over it, and a session with one message on each
        # side is still his, so a day shows the same hours whichever day the page is on
        slices = self.slices(lo - 86400, hi + 86400)
        days = per_hour(slices or [], self.store.tz)
        return {'ok': slices is not None, 'days': {d: v for d, v in days.items() if first <= d <= last}}

    def place(self, ss: list[dict[str, Any]], span: tuple[float, float]) -> None:
        """Each session's project, the Week page's way (its task's, else usage's, else its folder's)."""
        w = week.Week(self.store, self.tasks, corpus_db=self.db)
        links = w.links([t['id'] for t in ss])
        by_id = cast(dict[int, dict[str, Any]], w.task_sets(*span)['by_id'])
        known = w.store_projects([t['id'] for t in ss], *span)
        for t in ss:
            empty: dict[str, Any] = {}
            task = next((by_id[i] for i in links.get(t['id'], []) if i in by_id), empty)
            t['project'] = task.get('project') or known.get(t['id']) or \
                self.store.canonical_project(week.project_of(t['cwd'])) or '(no project)'

    def name(self, key: str) -> str:
        return cast(str, self.labs.pname(key)) if self.labs else settings.PROJECT_NAMES.get(key, key)


def main(argv: list[str]) -> None:
    import store as store_mod
    import tasks as tasks_mod
    s = store_mod.Store(os.environ.get('USAGE_DB') or os.path.join(week.ROOT, 'data', 'usage.db'))
    v = Hours(s, tasks_mod.Tasks(s)).view(int(argv[1]) if len(argv) > 1 else 7)
    if not v['corpus']['ok']:
        raise SystemExit(f'no corpus at {settings.corpus_db()}')
    for d in v['days']:
        parts = ', '.join(f'{p} {m / 60:.1f}' for p, m in d['projects'].items())
        print(f"{d['date']}  {d['minutes'] / 60:4.1f} h  {parts}")
    print(f"total {v['minutes'] / 60:.1f} h:", ', '.join(f"{p['name']} {p['minutes'] / 60:.1f}" for p in v['projects']))


if __name__ == '__main__':
    import sys
    main(sys.argv)
