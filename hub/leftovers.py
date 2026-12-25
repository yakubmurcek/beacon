# pyright: strict
"""Leftovers (task 2763): one finished output nobody acted on, offered in the chat the owner is already in.

Pages do not bring him back to an old output: 1,910 ending cards drew one tap, while he answers in chat every day. So a
new session's first prompt asks the hub for ONE leftover (`tasks hook-prompt`), Claude does his request first and then
offers it in one line; he says do it, hand it to an agent, or drop it (`tasks leftover N …`).

- Pool, two piles taken in turn: finished pitches never sent (outreach leads `drafted`, not on hold, no job
  applications), longest wait first; and the endings of sessions he drove himself (hub/week.py `driven`) that name a next
  step, projects in `last` (his own tools) after the rest, needs/stuck before done,
  newest first. Work that is closed, moving today or due later is left out.
- At most `daily` offers a day (twice that with the ones Claude gives back). One he does not answer comes back after
  AGAIN, twice at most; one he dropped never does, a pitch he said yes to does if it is still unsent after a week.
- A trial that ends by itself: under WEEK_MIN answers in its first week, or past `trial_days` (0 = no end).

No table of its own: offers and answers are rows of kind `leftover` in card_checks (hub/cardrules.py), `why` holding the
output's key. No model call. Settings `leftovers`; off unless `on` is true.
"""
import json
import logging
import re
import threading
import time
from datetime import datetime
from typing import Any, cast

import settings
import week

log = logging.getLogger('beacon.leftovers')

KIND = 'leftover'
ANSWERS = ('do', 'agent', 'drop')  # his
FREED = ('gone', 'later')  # Claude's: already settled, or no room in this reply; the day's slot comes back
DAY = 86400
MIN_AGE, MAX_AGE = 20 * 3600, 21 * DAY
AGAIN, OFFERS = 2 * DAY, 2
WEEK_MIN = 3
FRESH = 1800  # which sessions are his is read again behind the hook once older
# how long an answer keeps it away: a pitch he said yes to that is still unsent a week later comes back; drop, gone: for good
AWAY = {'later': 4 * 3600, 'do': 7 * DAY, 'agent': 7 * DAY}
HOLD = re.compile(r"\bon hold\b|\bdo(?: not|n['\u2019]t) send\b", re.I)
NOTHING = re.compile(r'nothing (?:for you|left|to do)|no action', re.I)
JOBS = 'job-search'

Item = dict[str, Any]


def pitches(leads: list[Item], now: float) -> list[Item]:
    """Finished pitches that never went out, the longest wait first."""
    out: list[Item] = []
    for x in leads:
        nxt = str(x.get('next') or '')
        if x.get('status') != 'drafted' or x.get('project') == JOBS or x.get('ad') == 'closed' or not nxt or HOLD.search(nxt):
            continue
        try:
            at = datetime.fromisoformat(str(x.get('touched') or '')[:10]).timestamp()
        except ValueError:
            continue
        agent = cast(Item, x.get('agent') or {})  # an agent has it in hand, or has just finished with it
        if now - at < DAY or (agent and (agent.get('status') != 'done' or agent.get('fresh'))):
            continue
        home = str(x.get('home') or x.get('project') or '')
        out.append({'key': f"lead:{home}/{x['name']}", 'pile': 'pitch', 'title': f"Pitch for {x['name']}",
                    'line': 'Written, never sent', 'next': nxt, 'at': at, 'project': home, 'session': None, 'tasks': []})
    return sorted(out, key=lambda i: i['at'])


def busy(tasks: list[Item], now: float, today: str) -> bool:
    """The output's work is over, moving right now, or planned for a later day."""
    if tasks and all(t['status'] in ('done', 'dropped') for t in tasks):
        return True
    live = [t for t in tasks if t['status'] in ('todo', 'doing')]
    return (any(t['status'] == 'doing' and now - float(t['updated_at']) < DAY for t in live)
            or any(str(t['due'] or '')[:10] > today for t in live))


class Leftovers:
    def __init__(self, store: Any, outreach: Any = None, endings: Any = None,
                 conf: Item | None = None, corpus_db: str | None = None) -> None:
        self.store, self.outreach, self.endings = store, outreach, endings
        self.conf: Item = conf if conf is not None else cast(Item, settings.CONFIG.get('leftovers') or {})
        self.db: str = corpus_db or cast(str, settings.corpus_db())
        self.his: set[str] = set()
        self.read_at = 0.0
        self.busy = False
        self.lock = threading.Lock()  # one offer at a time: two chats never get the same one, nor a 4th in a day

    # ---- the pool

    def ended(self, now: float) -> list[Item]:
        """The endings of sessions he drove that name a next step. A chat that carried an offer is left out: its last
        line is that offer, so it would come back as its own leftover."""
        today = str(self.store.today())
        out: list[Item] = []
        with self.store.connect() as con:
            rows: list[Any] = con.execute(
                'SELECT * FROM endings e WHERE updated_at BETWEEN ? AND ? AND cleared_at IS NULL AND next IS NOT NULL '
                'AND NOT EXISTS (SELECT 1 FROM card_checks c WHERE c.kind = ? AND c.session_id = e.session_id) '
                "AND NOT EXISTS (SELECT 1 FROM questions q WHERE q.session_id = e.session_id AND q.status = 'answered' "
                "AND q.answered_at >= e.updated_at) ORDER BY (state = 'done'), updated_at DESC",
                (now - MAX_AGE, now - MIN_AGE, KIND)).fetchall()
            for r in rows:
                if str(r['session_id']).split(':')[-1] not in self.his or r['acted'] or NOTHING.search(str(r['next'])):
                    continue
                # a card's holder task closes with its card, so it says nothing about the work
                tasks = [dict(t) for t in con.execute(
                    'SELECT t.id, t.status, t.due, t.updated_at FROM task_sessions l JOIN tasks t ON t.id = l.task_id '
                    "WHERE l.session_id = ? AND t.tags NOT LIKE '%\"decision\"%'", (r['session_id'],))]
                if busy(tasks, now, today):
                    continue
                out.append({'key': f"ending:{r['id']}:{int(r['updated_at'])}", 'pile': 'session',
                            'title': r['title'] or r['project'] or 'A session', 'line': r['line'], 'next': r['next'],
                            'at': r['updated_at'], 'project': r['project'], 'session': r['session_id'],
                            'tasks': [t['id'] for t in tasks if t['status'] in ('todo', 'doing')]})
        inward = cast(list[str], self.conf.get('last') or [])  # his own tools: after everything a user or client sees
        return sorted(out, key=lambda i: i['project'] in inward)  # stable: the order above holds inside each half

    def pool(self, now: float) -> list[Item]:
        """Read live, so nothing sent, closed, answered or cleared a minute ago is offered."""
        leads: list[Item] = self.outreach.page()['leads'] if self.outreach is not None else []
        return pitches(leads, now) + self.ended(now)

    def read_his(self) -> None:
        """Which sessions he drove himself: 3 weeks of transcripts take ~2 s, so never while a prompt waits."""
        try:
            now = time.time()
            threads = week.read_corpus(self.db, now - MAX_AGE, now, week.markers()) or []
            self.his = {str(t['id']) for t in threads if week.driven(t)}
            self.read_at = now
        except Exception:  # an unreadable source offers no sessions; it never holds a prompt
            log.exception('leftovers: the transcripts could not be read')
            self.read_at = time.time() - FRESH + 60
        finally:
            self.busy = False

    def kick(self) -> None:
        with self.lock:
            if self.busy or time.time() - self.read_at < FRESH:
                return
            self.busy = True
        threading.Thread(target=self.read_his, daemon=True).start()

    # ---- the log

    def rows(self) -> list[Item]:
        with self.store.connect() as con:
            return [dict(r) for r in con.execute('SELECT * FROM card_checks WHERE kind = ? ORDER BY id', (KIND,))]

    def state(self, rows: list[Item], now: float) -> str:
        """on | off, and why it is off."""
        if self.conf.get('on') is not True:
            return 'off: settings'
        offers = [r['ts'] for r in rows if r['verdict'] == 'offered']
        days = int(self.conf.get('trial_days', 14))
        if not offers or not days:
            return 'on'
        if now - offers[0] > days * DAY:
            return 'off: the trial is over'
        first_week = sum(r['verdict'] in ANSWERS and r['ts'] - offers[0] <= 7 * DAY for r in rows)
        if now - offers[0] > 7 * DAY and first_week < WEEK_MIN:
            return f'off: {first_week} answers in the first week'
        return 'on'

    def today(self, rows: list[Item]) -> tuple[int, int]:
        """Today's offers: (those that count, all of them, the ones Claude gave back too)."""
        day = str(self.store.today())
        freed = {r['qid'] for r in rows if r['verdict'] in FREED}
        ids = [r['id'] for r in rows if r['verdict'] == 'offered'
               and datetime.fromtimestamp(r['ts'], self.store.tz).date().isoformat() == day]
        return sum(i not in freed for i in ids), len(ids)

    # ---- offer and answer

    def offer(self, session: str) -> Item | None:
        """The one leftover for this new session, logged as offered; None when there is nothing to offer now."""
        self.kick()
        with self.lock:
            now, rows = time.time(), self.rows()
            daily = int(self.conf.get('daily', 3))
            used, shown = self.today(rows)
            if self.state(rows, now) != 'on' or used >= daily or shown >= 2 * daily:
                return None
            offered: dict[str, list[float]] = {}
            answered = {r['qid'] for r in rows}
            for r in rows:
                if r['verdict'] == 'offered' and r['id'] not in answered:
                    offered.setdefault(r['why'], []).append(r['ts'])
            closed = {r['why'] for r in rows if r['verdict'] != 'offered'
                      and (r['verdict'] not in AWAY or now - r['ts'] < AWAY[r['verdict']])}
            free = [i for i in self.pool(now) if i['key'] not in closed and i['session'] != session
                    and len(offered.get(i['key'], [])) < OFFERS and now - max(offered.get(i['key'], [0.0])) > AGAIN]
            if not free:
                return None
            last = next((r['why'] for r in reversed(rows) if r['verdict'] == 'offered'), '')
            pile = 'session' if last.startswith('lead:') else 'pitch'  # taken in turn
            item = next((i for i in free if i['pile'] == pile), free[0])
            with self.store.connect() as con:
                n = con.execute('INSERT INTO card_checks (ts, session_id, kind, verdict, why, question) '
                                'VALUES (?, ?, ?, ?, ?, ?)',
                                (now, session, KIND, 'offered', item['key'],
                                 f"{item['title']}: {item['line']}"[:300])).lastrowid
        return {**item, 'id': n, 'days': int((now - item['at']) // DAY)}

    def answer(self, oid: int, verdict: str, words: str, session: str | None) -> Item | None:
        """His answer (do / agent / drop), or Claude's gone / later. None: no such offer."""
        if verdict not in ANSWERS + FREED:
            raise ValueError('answer: expected one of ' + ', '.join(ANSWERS + FREED))
        with self.lock, self.store.connect() as con:
            row = con.execute("SELECT * FROM card_checks WHERE id = ? AND kind = ? AND verdict = 'offered'",
                              (oid, KIND)).fetchone()
            if row is None:
                return None
            if con.execute('SELECT 1 FROM card_checks WHERE kind = ? AND qid = ?', (KIND, oid)).fetchone():
                raise ValueError('answer: this one is already answered')
            con.execute('INSERT INTO card_checks (ts, qid, session_id, kind, verdict, rules, why, question) '
                        'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                        (time.time(), oid, session, KIND, verdict, json.dumps([words[:500]] if words else []),
                         row['why'], row['question']))
        key = str(row['why'])
        if verdict != 'later' and key.startswith('ending:') and self.endings is not None:
            _, eid, at = key.split(':')
            e = self.endings.get(int(eid))
            if e and int(e['updated_at']) == int(at):  # not replied since: its card goes too, or a tap would run the work twice
                self.endings.clear(int(eid))
                with self.store.connect() as con:
                    card = con.execute("SELECT id FROM questions WHERE source = ? AND status = 'open'",
                                       (self.endings.source_of(e),)).fetchone()
                if card:
                    self.endings.questions.withdraw(card['id'], f'settled in a chat: {verdict}')
        return {'id': oid, 'answer': verdict, 'key': key, 'title': row['question']}

    def post(self, what: str, body: Item) -> Item | None:
        """/api/leftovers/next: the one for a new session. /api/leftovers/<n>: what he said to it."""
        sid = str(body.get('session_id') or '')[:200]
        if what == 'next':
            return {'item': self.offer(sid)}
        return self.answer(int(what), str(body.get('answer')), str(body.get('words') or ''), sid) if what.isdecimal() else None

    def view(self) -> Item:
        """How the trial goes, for whoever checks it."""
        self.kick()
        rows, now = self.rows(), time.time()
        count = {v: sum(r['verdict'] == v for r in rows) for v in ('offered', *ANSWERS, *FREED)}
        return {'state': self.state(rows, now), 'counts': count, 'answered': sum(count[v] for v in ANSWERS),
                'used_today': self.today(rows)[0], 'pool': self.pool(now), 'log': rows[-100:]}
