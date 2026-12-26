# pyright: strict
"""The Week page at http://beacon/week: what got done, what is still open and what waits on him, on every machine.

Built from the sessions themselves, not only from tasks: an agent that never filed a task still did the work.

  - sessions: ai-corpus on this box (settings.corpus_db(), read-only). A session he drove has at least 2 typed
    messages in the week and does not open with an automation marker (settings `week.automation_markers`); the rest
    are agent runs, counted apart. Its last reply's first line is already a plain outcome sentence that starts with
    ✅ done / ⚠️ not yet / ❓ needs you, and that is its state. No model call.
  - projects: the session's task's project, else the store's own project for that session (the collectors map
    folders the same way for usage), else the collector's project_of(cwd).
  - tasks: closed in the week, open, waiting on him, due; joined to sessions through task_sessions.
  - numbers: agent hours and work value per day (store), new users and money (AI Rank), machines (hub/machines.py).

  GET /api/week?back=0|1   this week (the last 7 days) or the week before; his login or the token only (it shows
                           what the agents wrote back, like the build log).
"""
import contextlib
import datetime
import importlib.machinery
import importlib.util
import json
import logging
import os
import pathlib
import re
import sqlite3
from typing import Any, cast

import settings
import store

log = logging.getLogger('beacon.week')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAYS = 7
SOURCE = 'claude-sessions'
SHOWN = 2          # done and open lines a project card shows before "More"
MORE_MAX = 12      # lines under "More" per side
NEEDS_MAX = 5      # rows per side of "Then these"
DUE_AHEAD = 7      # days past the week's end a due date still counts as coming up
LINE_MAX = 220
PREFIX = 'Claude Code:'

# The outcome mark that opens a last reply (docs/reference.md "Endings"); ⚠ with or without its emoji variation selector.
MARKS = (('done', ('✅', '🟢')), ('needs', ('❓', '❗')), ('stuck', ('⚠', '❌', '🔴', '🛑')))
MD_LINK = re.compile(r'\[([^\]]+)\]\([^)]*\)')
MD_NOISE = re.compile(r'\*\*|__|`|^#+\s*|^>\s*')


def _collector() -> Any:
    """collector/collect.py as a module: its project_of(cwd) and what counts as typed are the ones usage uses."""
    path = os.path.join(ROOT, 'collector', 'collect.py')
    loader = importlib.machinery.SourceFileLoader('beacon_collect', path)
    spec = importlib.util.spec_from_loader('beacon_collect', loader)
    if spec is None:
        raise ImportError(path)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


COLLECT = _collector()


def markers() -> tuple[str, ...]:
    section = cast(dict[str, Any], settings.CONFIG.get('week') or {})
    return tuple(str(m) for m in cast(list[Any], section.get('automation_markers') or []))


# ------------------------------------------------------------ pure rules (tests/test_week.py)

def window(today: str, back: int, tz: Any) -> tuple[float, float, list[str]]:
    """[start, end) of the week `back` weeks ago, ending with today's local day, and its dates."""
    last = datetime.date.fromisoformat(today) - datetime.timedelta(days=DAYS * back)
    dates = [(last - datetime.timedelta(days=DAYS - 1 - i)).isoformat() for i in range(DAYS)]
    first = datetime.date.fromisoformat(dates[0])
    start = datetime.datetime(first.year, first.month, first.day, tzinfo=tz)
    end = datetime.datetime.combine(last + datetime.timedelta(days=1), datetime.time(), tzinfo=tz)
    return start.timestamp(), end.timestamp(), dates


def iso_utc(ts: float) -> str:
    return datetime.datetime.fromtimestamp(ts, datetime.UTC).strftime('%Y-%m-%dT%H:%M:%S')


def epoch(iso: str) -> float:
    return datetime.datetime.fromisoformat(iso.replace('Z', '+00:00')).timestamp()


def clean(text: str) -> str:
    """What a message says once the harness's reminder blocks in front of it are gone."""
    return cast(str, COLLECT.LEADING_REMINDERS_RE.sub('', (text or '').strip()))


def is_automation(first: str, marks: tuple[str, ...]) -> bool:
    """A session opened by a script, a channel or a scheduled job, not by him."""
    return clean(first).startswith(marks) if marks else False


def is_typed(text: str) -> bool:
    """A user record that is a message, not a harness notice or a slash command's plumbing (the collector's rule)."""
    t = clean(text)
    return bool(t) and not t.startswith((*cast(tuple[str, ...], COLLECT.CLAUDE_NOT_HUMAN), '<command-'))


def first_line(text: str) -> str:
    for raw in (text or '').splitlines():
        line = MD_NOISE.sub('', MD_LINK.sub(r'\1', raw.strip())).strip()
        if line:
            # a long line ends at a word, with a mark that it goes on
            return line if len(line) <= LINE_MAX else line[:LINE_MAX - 1].rsplit(' ', 1)[0] + '…'
    return ''


def outcome(reply: str) -> tuple[str, str]:
    """(state, plain sentence) of a last reply: done, stuck (not yet), needs (him) or none (no outcome line)."""
    line = first_line(reply)
    for state, signs in MARKS:
        for sign in signs:
            if line.startswith(sign):
                return state, line[len(sign):].lstrip('️ ').strip() or line
    return 'none', line


def next_step(reply: str, tail: str) -> str | None:
    """The reply's last line: its suggested next step (docs/reference.md "Endings"), when the reply has more than one line."""
    lines = [x for x in (first_line(raw) for raw in (tail or '').splitlines()) if x]
    if not lines or lines[-1] == first_line(reply):
        return None
    return lines[-1]


def project_of(cwd: str) -> str:
    return cast(str, COLLECT.project_of(cwd))


# ------------------------------------------------------------ the corpus

def read_corpus(db: str, start: float, end: float, marks: tuple[str, ...]) -> list[dict[str, Any]] | None:
    """Every session with a message in [start, end): its typed messages, first message, last reply. None: no corpus."""
    if not os.path.exists(db):
        return None
    try:
        con = sqlite3.connect(pathlib.Path(db).resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
        try:
            return _threads(con, iso_utc(start), iso_utc(end), marks)
        finally:
            con.close()
    except sqlite3.Error:  # locked, not a database, no items table: the page shows its "no transcripts" state
        log.exception('week: the corpus could not be read: %s', db)
        return None


# What he typed: kind 'session', plus the records the ingestor files as 'session-harness' because a reminder block
# opens them (the desktop app puts one before his words); is_typed() drops the reminder and judges what is left.
USERS = ("SELECT thread_id, CASE WHEN kind = 'session' THEN substr(text, 1, 400) ELSE text END, meta_json FROM items "
         "WHERE source = ? AND (kind = 'session' OR (kind = 'session-harness' AND text LIKE '<system-reminder>%')) "
         "AND ts >= ? AND ts < ? AND sender = 'user' ORDER BY ts")
LAST_REPLIES = ("SELECT thread_id, ts, text, tail, meta_json FROM (SELECT thread_id, ts, substr(text, 1, 1200) AS text, "
                "substr(text, -600) AS tail, meta_json, "
                "row_number() OVER (PARTITION BY thread_id ORDER BY ts DESC) AS rn FROM items WHERE source = ? "
                "AND kind = 'session' AND ts >= ? AND ts < ? AND sender = 'assistant') WHERE rn = 1")
FIRST = ("SELECT CASE WHEN kind = 'session' THEN substr(text, 1, 400) ELSE text END FROM items WHERE thread_id = ? "
         "AND source = ? AND (kind = 'session' OR (kind = 'session-harness' AND text LIKE '<system-reminder>%')) "
         "AND sender = 'user' ORDER BY ts LIMIT 1")


def _threads(con: sqlite3.Connection, lo: str, hi: str, marks: tuple[str, ...]) -> list[dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for tid, text, meta in con.execute(USERS, (SOURCE, lo, hi)):
        t = out.setdefault(tid, _thread(tid, meta))
        t['typed'] += is_typed(text)
        t['first'] = t['first'] if t['first'] is not None else clean(text)[:400]
    for tid, ts, text, tail, meta in con.execute(LAST_REPLIES, (SOURCE, lo, hi)):
        t = out.setdefault(tid, _thread(tid, meta))
        t['reply'], t['tail'], t['at'] = text, tail, epoch(ts)
    for t in out.values():  # the session's own first message decides automation, even when it began earlier
        if t['typed'] < 2:  # never his (driven), whoever opened it: no lookup for thousands of agent runs
            continue
        row = con.execute(FIRST, (t['id'], SOURCE)).fetchone()
        t['auto'] = is_automation(row[0] if row else (t['first'] or ''), marks)
    return list(out.values())


def _thread(tid: str, meta: str | None) -> dict[str, Any]:
    m: dict[str, Any] = {}
    with contextlib.suppress(ValueError):
        m = json.loads(meta or '{}') or {}
    return {'id': tid, 'machine': str(m.get('host') or '?'), 'cwd': str(m.get('cwd') or ''), 'typed': 0,
            'first': None, 'reply': None, 'tail': None, 'at': None, 'auto': False}


def driven(t: dict[str, Any]) -> bool:
    return t['typed'] >= 2 and not t['auto']


# ------------------------------------------------------------ the week

class Week:
    def __init__(self, store: Any, tasks: Any = None, labs: Any = None, machines: Any = None,
                 corpus_db: str | None = None, questions: Any = None) -> None:
        self.store, self.tasks, self.labs, self.machines = store, tasks, labs, machines
        self.questions = questions
        self.db: str = corpus_db or cast(str, settings.corpus_db())

    def view(self, back: int = 0) -> dict[str, Any]:
        back = 1 if back else 0
        start, end, dates = window(self.store.today(), back, self.store.tz)
        threads = read_corpus(self.db, start, end, markers())
        ss = [t for t in threads or [] if driven(t)]
        links = self.links([t['id'] for t in ss])
        tasks = self.task_sets(start, end)
        self.place(ss, links, tasks['by_id'], (start, end))
        projects = self.projects(ss, tasks)
        needs = self.needs(ss, tasks, dates)
        return {'period': {'back': back, 'from': dates[0], 'to': dates[-1], 'today': self.store.today()},
                'corpus': {'ok': threads is not None},
                'hero': self.hero(ss, threads or [], tasks, dates, back),
                'needs': needs,
                'on_him': self.questions.on_him()['count'] if self.questions else 0,
                'now': self.do_now(needs),
                'machines': self.machine_rows(),
                'projects': projects,
                'gaps': self.gaps(ss, tasks)}

    # -------------------------------------------------------- joins

    def links(self, ids: list[str]) -> dict[str, list[int]]:
        """{session uuid: [task ids]} from task_sessions."""
        out: dict[str, list[int]] = {}
        with self.store.connect() as con:
            try:
                rows = con.execute('SELECT session_id, task_id FROM task_sessions WHERE session_id IN '
                                   '(SELECT value FROM json_each(?)) ORDER BY linked_at', (_hub_ids(ids),)).fetchall()
            except sqlite3.OperationalError:  # no tasks tables
                return out
        for sid, tid in rows:
            out.setdefault(sid[len(PREFIX):], []).append(tid)
        return out

    def store_projects(self, ids: list[str], start: float, end: float) -> dict[str, str]:
        """{session uuid: project} as the usage pages have it (the collectors' folder mapping, canonical names), from
        the week's events (a day of margin): the ts index keeps this fast on a big store."""
        counts: dict[str, dict[str, int]] = {}
        with self.store.connect() as con:
            rows = con.execute('SELECT session, project, count(*) FROM events WHERE ts >= ? AND ts < ? AND session IN '
                               '(SELECT value FROM json_each(?)) AND project IS NOT NULL GROUP BY 1, 2',
                               (start - 86400, end, _hub_ids(ids))).fetchall()
        for sid, proj, n in rows:
            counts.setdefault(sid[len(PREFIX):], {})[proj] = n
        return {sid: cast(str, cast(Any, store).main_project(c)) for sid, c in counts.items()}

    def place(self, ss: list[dict[str, Any]], links: dict[str, list[int]], by_id: dict[int, dict[str, Any]],
              span: tuple[float, float]) -> None:
        """Each session's state, outcome line, next step, tasks and project."""
        known = self.store_projects([t['id'] for t in ss], *span)
        for t in ss:
            t['state'], t['line'] = outcome(t['reply'] or '')
            t['next'] = next_step(t['reply'] or '', t['tail'] or '')
            t['tasks'] = links.get(t['id'], [])
            task = next((by_id[i] for i in t['tasks'] if i in by_id), None)
            t['project'] = (task or {}).get('project') or known.get(t['id']) or \
                self.store.canonical_project(project_of(t['cwd']))

    # -------------------------------------------------------- tasks

    def task_sets(self, start: float, end: float) -> dict[str, Any]:
        if not self.tasks:
            return {'done': [], 'done_prev': 0, 'open': [], 'by_id': {}}
        closed = self.tasks.list('done', limit=2000)
        span = end - start
        done = [t for t in closed if start <= (t.get('closed_at') or 0) < end]
        prev = sum(1 for t in closed if start - span <= (t.get('closed_at') or 0) < start)
        opened = self.tasks.list('open', limit=2000)
        return {'done': done, 'done_prev': prev, 'open': opened, 'by_id': {t['id']: t for t in done + opened}}

    # -------------------------------------------------------- sections

    def hero(self, ss: list[dict[str, Any]], threads: list[dict[str, Any]], tasks: dict[str, Any],
             dates: list[str], back: int) -> dict[str, Any]:
        machines: dict[str, int] = {}
        for t in ss:
            machines[t['machine']] = machines.get(t['machine'], 0) + 1
        return {'tasks_done': len(tasks['done']), 'tasks_done_prev': tasks['done_prev'],
                'sessions': len(ss), 'by_machine': sorted(machines.items(), key=lambda kv: -kv[1]),
                'agent_runs': sum(1 for t in threads if not driven(t)),
                'states': {s: sum(1 for t in ss if t['state'] == s) for s in ('done', 'stuck', 'needs', 'none')},
                'days': self.days(dates),
                'users': self.signal('users_days', back), 'money': self.signal('money_days', back)}

    def days(self, dates: list[str]) -> list[dict[str, Any]]:
        """Agent hours and work value (API list price, not money spent) per day of the week."""
        got: dict[str, dict[str, Any]] = {}
        if self.labs:
            try:
                got = {d['date']: d for d in self.labs.range_days(DAYS * 2).get('days', [])}
            except Exception:  # the usage history is still warming after a restart: the strip shows zeros
                log.exception('week days')
        return [{'date': d, 'hours': round((got.get(d, {}).get('active_min') or 0) / 60, 1),
                 'value': round(got.get(d, {}).get('cost') or 0)} for d in dates]

    def signal(self, name: str, back: int) -> dict[str, Any] | None:
        """New users or money this week and the week before, from AI Rank's days (they arrive about 2 days late)."""
        src = cast(dict[str, Any], (self.labs.source(name, DAYS * 3) if self.labs else None) or {})
        pts = [float(cast(dict[str, Any], p).get('value') or 0) for p in cast(list[Any], src.get('points') or [])]
        if not pts:
            return None
        cut = len(pts) - DAYS * back
        cur, prev = pts[max(0, cut - DAYS):cut], pts[max(0, cut - 2 * DAYS):max(0, cut - DAYS)]
        ranked = cast(dict[str, Any], (self.labs.rank.get() if getattr(self.labs, 'rank', None) else None) or {})
        lag = int(ranked.get('lag') or 0)
        through = (datetime.date.fromisoformat(self.store.today()) - datetime.timedelta(days=lag + DAYS * back)).isoformat()
        return {'total': round(sum(cur), 1), 'prev': round(sum(prev), 1) if len(prev) == DAYS else None, 'through': through}

    def needs(self, ss: list[dict[str, Any]], tasks: dict[str, Any], dates: list[str]) -> dict[str, Any]:
        """Dates on one side; on the other, where sessions stopped for his eyes or hands, and tasks blocked on him."""
        today = self.store.today()
        horizon = (datetime.date.fromisoformat(dates[-1]) + datetime.timedelta(days=DUE_AHEAD)).isoformat()
        due = sorted((t for t in tasks['open'] if t.get('due') and t['due'][:10] <= horizon), key=lambda t: t['due'])
        dated = [{**_task_row(t), 'due': t['due'][:10], 'late': t['due'][:10] < today, 'now': t['due'][:10] <= today}
                 for t in due]
        asked = sorted((t for t in ss if t['state'] == 'needs'), key=lambda t: -(t['at'] or 0))
        seen = {r['id'] for r in dated}
        waiting = [_session_row(t) for t in asked] + \
            [_task_row(t) for t in tasks['open'] if t.get('waiting_on_him') and t['id'] not in seen]
        return {'dates': dated[:NEEDS_MAX], 'dates_more': max(0, len(dated) - NEEDS_MAX),
                'waiting': waiting[:NEEDS_MAX], 'waiting_more': max(0, len(waiting) - NEEDS_MAX)}

    @staticmethod
    def do_now(needs: dict[str, Any]) -> dict[str, Any] | None:
        """The one step: a date that has come (today or before), else the newest session waiting on him, else the next date."""
        late = [r for r in needs['dates'] if r['now']]
        pick = (late or needs['waiting'] or needs['dates'] or [None])[0]
        return pick

    def machine_rows(self) -> list[dict[str, Any]]:
        if not self.machines:
            return []
        icons = {k: v.get('icon') for k, v in settings.MACHINES.items()}
        rows = [{'machine': m['machine'], 'state': m['state'], 'problems': list(m.get('problems') or [])[:3],
                 'role': m.get('role') or '', 'icon': icons.get(m['machine'])}
                for m in self.machines.view()['machines'] if m['state'] not in ('offline', 'asleep') or m.get('always_on')]
        return rows

    def projects(self, ss: list[dict[str, Any]], tasks: dict[str, Any]) -> list[dict[str, Any]]:
        """One card per project worked on this week: done and open lines, tasks finished vs open."""
        keys = {t['project'] for t in ss} | {t['project'] for t in tasks['done']}
        out = [self.project(k, [t for t in ss if t['project'] == k], tasks) for k in keys]
        out.sort(key=lambda p: (-(p['sessions'] + p['done_n']), p['key']))
        return out

    def project(self, key: str, ss: list[dict[str, Any]], tasks: dict[str, Any]) -> dict[str, Any]:
        ss = sorted(ss, key=lambda t: -(t['at'] or 0))
        done_t = [t for t in tasks['done'] if t['project'] == key]
        open_t = sorted((t for t in tasks['open'] if t['project'] == key), key=_open_order)
        finished = {i for t in ss if t['state'] == 'done' for i in t['tasks']}  # a ✅ session line already says it
        done = [_session_row(t) for t in ss if t['state'] == 'done'] + \
            [_task_row(t) for t in done_t if t['id'] not in finished]
        order = {'needs': 0, 'stuck': 1, 'none': 2}
        still = [_session_row(t) for t in sorted(ss, key=lambda t: order.get(t['state'], 3)) if t['state'] in order] + \
            [{**_task_row(t), 'stale': t['status'] == 'doing' and t['id'] in finished} for t in open_t]
        machines = sorted({t['machine'] for t in ss})
        return {'key': key, 'name': self.name(key), 'sessions': len(ss), 'machines': machines,
                'done_n': len(done_t), 'open_n': len(open_t), 'tracked': bool(done_t or open_t),
                'done': done[:SHOWN + MORE_MAX], 'open': still[:SHOWN + MORE_MAX],
                'more': max(0, len(done) - SHOWN) + max(0, len(still) - SHOWN)}

    def name(self, key: str) -> str:
        return cast(str, self.labs.pname(key)) if self.labs else settings.PROJECT_NAMES.get(key, key)

    @staticmethod
    def gaps(ss: list[dict[str, Any]], tasks: dict[str, Any]) -> dict[str, Any]:
        """What Beacon's tasks miss: sessions with no task, per machine, and tasks that still say doing after their
        session finished."""
        untracked: dict[str, int] = {}
        for t in ss:
            if not t['tasks']:
                untracked[t['machine']] = untracked.get(t['machine'], 0) + 1
        finished = {i for t in ss if t['state'] == 'done' for i in t['tasks']}
        stale = sum(1 for t in tasks['open'] if t['status'] == 'doing' and t['id'] in finished)
        return {'untracked': sorted(untracked.items(), key=lambda kv: -kv[1]), 'stale_doing': stale}


def _hub_ids(ids: list[str]) -> str:
    """The hub's ids for these corpus sessions, as one JSON list for json_each (no query built from strings)."""
    return json.dumps([PREFIX + i for i in ids])


def _open_order(t: dict[str, Any]) -> tuple[int, int, str]:
    return (not t.get('waiting_on_him'), t['status'] != 'doing', (t.get('due') or '9999')[:10])


def _task_row(t: dict[str, Any]) -> dict[str, Any]:
    return {'kind': 'task', 'id': t['id'], 'text': t['title'], 'project': t['project'], 'status': t['status'],
            'at': t.get('closed_at') or t.get('updated_at')}


def _session_row(t: dict[str, Any]) -> dict[str, Any]:
    return {'kind': 'session', 'id': t['id'], 'text': t['line'] or '…', 'project': t['project'], 'state': t['state'],
            'machine': t['machine'], 'at': t['at'], 'task': (t['tasks'] or [None])[0], 'next': t.get('next')}
