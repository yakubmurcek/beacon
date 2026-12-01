# pyright: strict
"""The desk (task 2205): the button box on his desk reads one queue of what waits on his hands, and every one of its
features is a switch he flips on http://beacon/machines#/desk.

- Features: the 21 ideas of the desk brainstorm (task 2203), each its own switch, grouped in three bundles. Until he
  flips one, a feature follows its bundle's default (hands on, talk and focus off; his call 2026-12-01: build all,
  decide later). The box polls `GET /api/desk` and acts on `on` alone; `version` changes on every flip.
- Hands queue: everything that waits on him, oldest first: open decision cards (session endings that need him, his
  agents' asks, question dialogs turned into cards) and live sessions on any machine that wait for his reply with no
  card of their own. A card he put off with Later stays out; a session silent for longer than a stale card is gone.
- Answers: a "done" / "yes" / an option from the desk answers that card, or files an answered card on that session,
  through the same path as a tap on the page, so answer-dispatcher carries it into the session. Every one is stored
  with answered_via 'desk' and counted per day. The box writes with the agents' token, so a desk answer is never his
  approval at the gate (questions.APPROVAL_VIA leaves 'desk' out).
"""
import datetime
import re
import time
import zoneinfo
from typing import Any

import settings

BUNDLES = (  # (key, emoji, title, on until he flips)
    ('hands', '🖐️', 'Hands on the desk', True),
    ('talk', '🎙️', 'Talk to the team', False),
    ('focus', '🎯', 'Focus cockpit', False),
)
# (key, bundle, emoji, title, what it does): the brainstorm's 21 ideas. Its bundles listed 19; the button's grammar
# goes with the hands (it is the tap and hold), the people bell with focus (the one sound allowed through a block).
FEATURES = (
    ('one_queue', 'hands', '🧾', 'One queue for every machine', 'Everything waiting on your hands, oldest first'),
    ('hands_led', 'hands', '💡', 'LED: someone needs your hands', 'A slow pulse while something waits over 5 min'),
    ('one_step', 'hands', '👉', 'Tap: one next step', 'A tap speaks the oldest step in 3 s'),
    ('tap_continue', 'hands', '🖐️', 'Second tap: done, carry on', 'A second tap sends "done" to that session'),
    ('done_announcer', 'hands', '✅', 'Done announcer', 'Says when a session you wrote to finishes'),
    ('wake_pc', 'hands', '⚡', 'Wake the PC by tap', 'Wakes the sleeping PC when an agent waits for it'),
    ('night_guard', 'hands', '🌌', 'Night guard', 'Nothing buzzes 23:00 to 7:30; it waits for the morning'),
    ('button_grammar', 'hands', '⏱️', 'Button grammar by time', 'Tap, hold and the time of day pick what it does'),
    ('voice_card', 'talk', '🗳️', 'Answer a card by voice', 'Reads one card, hears your answer, reads it back'),
    ('steer_agent', 'talk', '🧭', 'Steer a running agent', 'Say a message to one session, read back first'),
    ('dictate', 'talk', '📝', 'Dictate to a task or the brain', 'Hold and speak: a task or a note'),
    ('playtest_narrator', 'talk', '🎮', 'Playtest narrator', 'Talk while you play; it lands in the session'),
    ('evening_handoff', 'talk', '🌙', 'Evening handoff', 'After 22:00: what still runs and what goes on overnight'),
    ('focus_block', 'focus', '🎯', 'Focus block 45 min', 'Hold: quiet desk, a summary push, agents collect questions'),
    ('morning_start', 'focus', '☀️', 'Morning start', 'First tap of the day: the night and what waits'),
    ('quota_guard', 'focus', '⛽', 'Quota guard', 'Speaks up when the Claude limit burns fast'),
    ('wall_strip', 'focus', '📺', '"Waiting on you" on the wall', 'The three oldest waits and their age on the TV'),
    ('proof_wall', 'focus', '🖼️', 'Proof on the wall', 'A finished change shows its screenshot for 10 s'),
    ('desk_or_phone', 'focus', '🪑', 'Desk or phone', 'At the desk the box speaks; away, the phone pings'),
    ('ozpin_story', 'focus', '🎭', 'Ozpin tells the day', 'An evening story of what reached people today'),
    ('human_bell', 'focus', '🔔', 'A person wrote', 'Its own sound when a client, lead or player writes'),
)
BUNDLE_ON = {b[0]: b[3] for b in BUNDLES}
DEFAULTS = {f[0]: BUNDLE_ON[f[1]] for f in FEATURES}
STALE_SEC = 7 * 86400  # a waiting session silent longer than a stale card (questions.STALE_DAYS) is not waiting on him
SAY_MAX = 200
MARK = re.compile('^[\u2705\u26a0\u2753\ufe0f\\s]+')  # ✅ / ⚠️ / ❓ and the spaces after
YES = {'yes', 'done', 'ok', 'ano', 'hotovo', 'jo'}  # a bare yes or done takes the card's own pick

Row = dict[str, Any]
MACHINES: dict[str, Any] = settings.MACHINES

SCHEMA = '''
CREATE TABLE IF NOT EXISTS desk_features (
    key TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS desk_focus (  -- one row: the focus block now or last (task 2212)
    id INTEGER PRIMARY KEY CHECK (id = 1),
    started_at REAL NOT NULL,
    until REAL NOT NULL,
    project TEXT
);
'''
FOCUS_MIN = 45  # a hold on the box starts this long a block
FOCUS_MAX = 240


def clip(v: object, n: int = SAY_MAX) -> str:
    t = ' '.join(str(v or '').split())
    return t if len(t) <= n else t[:n - 1].rstrip() + '…'


def texts(q: Row, field: str, key: str) -> list[str]:
    """One string per entry of a card's list field: its options' labels, its steps' texts."""
    got: list[Row] = q.get(field) or []
    return [str(x[key]) for x in got]


def unmark(line: object) -> str:
    """A reply's first line without its ✅ / ⚠️ / ❓ mark."""
    return MARK.sub('', str(line or '')).strip()


class Desk:
    def __init__(self, store: Any, questions: Any = None, endings: Any = None):
        self.store: Any = store
        self.questions: Any = questions
        self.endings: Any = endings
        with store.connect() as con:
            con.executescript(SCHEMA)

    # ------------------------------------------------------------ switches

    def features(self) -> list[Row]:
        """Every feature with its switch: what he flipped, else its bundle's default."""
        with self.store.connect() as con:
            rows: dict[str, Any] = {r['key']: r for r in con.execute('SELECT * FROM desk_features')}
        out: list[Row] = []
        for key, bundle, emoji, title, what in FEATURES:
            r = rows.get(key)
            out.append({'key': key, 'bundle': bundle, 'emoji': emoji, 'title': title, 'what': what,
                        'default': DEFAULTS[key], 'on': bool(r['enabled']) if r else DEFAULTS[key],
                        'changed_at': r['updated_at'] if r else None})
        return out

    def enabled(self, key: str) -> bool:
        """Is one feature switched on: what a hub feature asks before it acts (Handler.desk.enabled('quota_guard'))."""
        if key not in DEFAULTS:
            raise ValueError('key: no such desk feature')
        with self.store.connect() as con:
            r: Any = con.execute('SELECT enabled FROM desk_features WHERE key = ?', (key,)).fetchone()
        return bool(r['enabled']) if r else DEFAULTS[key]

    def view(self, days: int = 7) -> Row:
        feats = self.features()
        out: Row = {'bundles': [{'key': k, 'emoji': e, 'title': t, 'default': on} for k, e, t, on in BUNDLES],
                'features': feats,
                'version': max([f['changed_at'] or 0 for f in feats] + [0]),
                'answers': self.answers(days)}
        if self.enabled('focus_block'):  # switched off: the view as it was before focus blocks
            out['focus'] = self.focus()
        return out

    def flip(self, key: str, on: object) -> Row:
        if key not in DEFAULTS:
            raise ValueError('key: no such desk feature')
        if not isinstance(on, bool):
            raise ValueError('on: expected true or false')
        with self.store.connect() as con:
            con.execute('INSERT INTO desk_features (key, enabled, updated_at) VALUES (?, ?, ?) ON CONFLICT(key) '
                        'DO UPDATE SET enabled = excluded.enabled, updated_at = excluded.updated_at',
                        (key, int(on), time.time()))
            if key == 'focus_block' and not on:  # off ends a running block: back on never revives it
                con.execute('UPDATE desk_focus SET until = MIN(until, ?) WHERE id = 1', (time.time(),))
        return next(f for f in self.features() if f['key'] == key)

    # ------------------------------------------------------------ the focus block (task 2212)

    def focus(self, now: float | None = None) -> Row | None:
        """The focus block running now: {started_at, until, project, left_s}, else None. Off switch = never one."""
        now = time.time() if now is None else now
        if not self.enabled('focus_block'):
            return None
        with self.store.connect() as con:
            r: Any = con.execute('SELECT * FROM desk_focus WHERE id = 1').fetchone()
        if not r or r['until'] <= now:
            return None
        return {'started_at': r['started_at'], 'until': r['until'], 'project': r['project'],
                'left_s': round(r['until'] - now)}

    def focus_until(self) -> float:
        """When the running block ends, else 0: what the notices ask before an urgent one buzzes the phone."""
        f = self.focus()
        return f['until'] if f else 0.0

    def start_focus(self, minutes: object = None, project: object = None, now: float | None = None) -> Row:
        """A hold on the box: a block of `minutes` (45 by default), on one project or none. A second start
        replaces the first."""
        now = time.time() if now is None else now
        if not self.enabled('focus_block'):
            raise PermissionError('focus_block is switched off')
        mins = FOCUS_MIN if minutes is None else minutes
        if isinstance(mins, bool) or not isinstance(mins, (int, float)) or not 1 <= mins <= FOCUS_MAX:
            raise ValueError(f'minutes: expected 1 to {FOCUS_MAX}')
        proj = str(project or '').strip() or None  # kept as given: the queue matches cards' projects exactly
        if proj and len(proj) > 200:
            raise ValueError('project: too long')
        with self.store.connect() as con:
            con.execute('INSERT INTO desk_focus (id, started_at, until, project) VALUES (1, ?, ?, ?) '
                        'ON CONFLICT(id) DO UPDATE SET started_at = excluded.started_at, until = excluded.until, '
                        'project = excluded.project', (now, now + mins * 60, proj))
        return {'started_at': now, 'until': now + mins * 60, 'project': proj, 'left_s': round(mins * 60)}

    def end_focus(self, now: float | None = None) -> Row | None:
        """Ends the running block early; returns the block it ended, or None when none ran."""
        now = time.time() if now is None else now
        running = self.focus(now)
        if running:
            with self.store.connect() as con:
                con.execute('UPDATE desk_focus SET until = ? WHERE id = 1', (now,))
        return running

    # ------------------------------------------------------------ the hands queue

    def queue(self, now: float | None = None) -> list[Row]:
        """What waits on his hands on every machine, oldest first."""
        now = time.time() if now is None else now
        cards: list[Row] = self.questions.list('open') if self.questions is not None else []
        sessions: set[str] = {q['session_id'] for q in cards if q.get('session_id')}  # a card put off still holds its session
        if self.questions is not None:  # answered, not yet carried into its session: no longer waiting on him
            sessions |= {q['session_id'] for q in self.questions.list('answered', since=now - STALE_SEC, pending=True)
                         if q.get('session_id')}
        awake: set[int] = {q['id'] for q in self.questions.awake()} if self.questions is not None else set()
        items: list[Row] = []
        for q in cards:
            if q['id'] not in awake:
                continue
            opts, steps = texts(q, 'options', 'label'), texts(q, 'steps', 'text')
            items.append({'id': f"q:{q['id']}", 'kind': 'card', 'title': clip(q['question'], 160),
                          'say': clip(q['question'] + (f" First: {steps[0]}" if steps else '')),
                          'options': opts, 'default': q.get('default_answer') or (opts[0] if opts else None),
                          'steps': steps, 'machine': None, 'project': q.get('project'),
                          'since': q['created_at'], 'age_s': round(max(0, now - q['created_at']))})
        machines: list[Row] = self.store.live_now()['machines']
        for m in machines:
            box: Row = MACHINES.get(m['machine']) or {}
            if box.get('manual'):
                continue  # he explores there by hand: outside the loop, and nothing from the desk reaches it
            sess: list[Row] = m['sessions']
            for x in sess:
                last: float = x.get('last') or 0
                if x.get('state') != 'waiting' or x.get('id') in sessions or not last or now - last > STALE_SEC:
                    continue
                sessions.add(x['id'])
                name: str = x.get('title') or x.get('project') or 'A session'
                doing = unmark(x.get('doing'))
                items.append({'id': f"s:{x['id']}", 'kind': 'session', 'title': clip(name, 160),
                              'say': clip(f'{name}: {doing}' if doing else f'{name} waits for you.'),
                              'options': [], 'default': None, 'steps': [], 'machine': m['machine'],
                              'project': x.get('project'), 'since': last, 'age_s': round(max(0, now - last))})
        items.sort(key=lambda i: i['since'])
        block = self.focus(now)
        if block and block['project']:  # a block on one project: the desk hears only that project's steps
            items = [i for i in items if i['project'] == block['project']]
        elif block:  # a block on nothing in particular: the desk stays quiet
            items = []
        return items

    def session_row(self, sid: str) -> Row | None:
        machines: list[Row] = self.store.live_now()['machines']
        for m in machines:
            sess: list[Row] = m['sessions']
            for x in sess:
                if x.get('id') == sid:
                    return dict(x, machine=m['machine'])
        return None

    def answer(self, item: object, words: object) -> Row | None:
        """His "done", "yes" or an option, from the desk: answers the card, or files an answered one on the session."""
        said = clip(words, 2000)
        if not said:
            raise ValueError('answer: required')
        ref = str(item or '')
        if ref.startswith('q:') and ref[2:].isdigit():
            q: Row | None = self.questions.get(int(ref[2:]))
            if not q:
                return None
            opts = texts(q, 'options', 'label')
            if said.lower().strip(' .!') in YES and (q.get('default_answer') or opts):
                said = q.get('default_answer') or opts[0]
            return self.questions.answer(q['id'], {'answer': said}, via='desk', hands=False)
        if ref.startswith('s:') and len(ref) > 2:
            sid = ref[2:]
            x = self.session_row(sid)
            if not x:
                return None
            name: str = x.get('title') or x.get('project') or 'Session'
            ctx = ["He answered from the button on his desk while the session waited for him."]
            if x.get('doing'):
                ctx.append(f"The session's last reply said: {unmark(x['doing'])}")
            ctx.append(f'Session {sid}: its full reply is in its own log.')
            # Filed open, then answered, the way a tap on a session's card is (endings.act): a card born answered
            # counts as already carried into its session, and answer-dispatcher would never deliver it.
            card: Row = self.questions.create({
                'question': clip(f"{name}: {unmark(x.get('doing')) or 'waits for you'}", 280),
                'options': [said], 'default': said, 'kind': 'ending', 'session_id': sid,
                'project': x.get('project'), 'context': '\n\n'.join(ctx),
                'source': f'desk:{sid}:{x.get("last") or 0:.3f}',
            }, 'desk')
            if card['status'] != 'open':
                return card  # a double tap: answered once
            return self.questions.answer(card['id'], {'answer': said}, via='desk', hands=False)
        raise ValueError('id: expected q:<card> or s:<session>')

    def answers(self, days: int = 7, now: float | None = None) -> Row:
        """Desk answers per day, the last `days` days (week-1 metric: 0 -> 15 a week)."""
        tz = zoneinfo.ZoneInfo(settings.TIMEZONE)
        today = datetime.datetime.fromtimestamp(time.time() if now is None else now, tz).date()
        first = today - datetime.timedelta(days=days - 1)
        start = datetime.datetime.combine(first, datetime.time(), tz).timestamp()
        counts: dict[str, int] = {}
        with self.store.connect() as con:
            for r in con.execute("SELECT answered_at FROM questions WHERE answered_via = 'desk' AND answered_at >= ?",
                                 (start,)):
                d = datetime.datetime.fromtimestamp(r['answered_at'], tz).date().isoformat()
                counts[d] = counts.get(d, 0) + 1
        out: list[Row] = []
        for i in range(days):
            day = (first + datetime.timedelta(days=i)).isoformat()
            out.append({'date': day, 'n': counts.get(day, 0)})
        return {'days': out, 'total': sum(counts.get(d['date'], 0) for d in out)}
