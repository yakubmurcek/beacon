"""Notices: the one way anything reaches the owner's phone, and the rules that keep the quiet ones to a handful a day.

Every sender (the `notify` command on each box, `telegram-alarm` its old name, the hub's own machine and talk alarms, the
Outreach move that finished) posts a notice here. The notice always lands in the inbox on http://beacon/inbox;
whether it also buzzes the phone is decided here, never by the sender:

  urgent  his hands are needed now (a box offline, a login dead, keys to enter). Pushed at once with sound, like Apple's
          time-sensitive level, with no daily limit (a cap of 4 held back an offline box and the result he was
          waiting for, 2026-12-11): never twice in URGENT_GAP (a burst goes as one), and URGENT_GUARD is only a brake
          for a sender stuck in a loop. At night it waits for the morning, unless its key starts with NIGHT_KEY:
          16 of 58 pushes in one week rang between 23:00 and 7:00 and none was his to act on in bed (2026-12-01).
  normal  something finished or worth knowing. Never pushed alone: held, then sent as one quiet digest at most
          every DIGEST_GAP, only in waking hours, after a burst has had BATCH seconds to gather.
          A failure an agent can fix itself (an outdated copy, a stale collector, a job that keeps failing, red
          CI, a full disk: AGENT_FIXES in hub/inbox.py) is never urgent, whatever its sender said: it goes as normal.
  inbox   kept for the record only (a self-fixed failure, a 🟢 "fixed" line). Never pushed.

The same trouble pings once a day, however many senders report it. One that ended (🟢) and is back is a new alarm, but it
rings at most once in REPING, and only if it is still there when that time is up: a box that comes and goes every 20 min
would ring 20 times and spend every other alarm's place. It rings sooner only when it turns urgent. A NIGHT_KEY alarm
(money or data being lost) does not wait by day: back after its 🟢, or naming twice the money, it rings at once, at most
every URGENT_GAP; at night it keeps the once-a-day and REPING limits. What counts as
the same trouble, the plain words of a push and what the page shows are in hub/inbox.py.

On top of that: one budget a day (DAY_CAP) for the quiet pushes (digests and what his own tap started), urgent ones
never count against it nor wait for it; a repeat of the same key within its `every`, or of
the same words within REPEAT, only counts on the first notice; a 🟢 resolved notice withdraws the unpushed ones
of its trouble, and a keyed 🔴 failure waits SETTLE before a digest may carry it, so one that fixes itself
never reaches the phone. Whatever a cap holds back waits in the inbox and rides the next digest.

The channel is Web Push to Beacon's home-screen app (hub/webpush.py), and nothing else (Telegram retired 2026-12-13).
A push that fails leaves its notices held in the inbox; the minute loop tries them again, waiting RETRY after the
first failure and twice as long after each next one (RETRY_MAX at most). With Telegram gone a dead channel would be
silent, so health() names it and the machines page shows it on the hub's own card (hub/machines.py PHONE).

GET  /api/notify            the inbox: threads (what the page shows, hub/inbox.py), unread (what needs him + today's news),
                            the raw notices, pushes, a 7-day send log, the rules
POST /api/notify            {level, title, body, link, source, key, every}  -> the notice and what happened to it
POST /api/notify/read       {ids: [...]} or {all: true}; {ids: [...], back: true} takes a Done back
"""
import json
import logging
import re
import threading
import time
from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

import inbox
from inbox import agent_fixes
from settings import TIMEZONE

log = logging.getLogger('beacon.notify')

LEVELS = ('urgent', 'normal', 'inbox')
DAY_CAP = 8            # quiet pushes a day (digests, his own taps): "not a notification every 5 minutes"
URGENT_GUARD = 20      # urgent pushes a day: no limit he should ever meet, only a brake for a looping sender
URGENT_GAP = 15 * 60   # two urgent pushes at least this far apart (a burst waits and goes as one)
REPING = 4 * 3600      # a trouble that ended and is back rings again this long after its last ping, if still there
DIGEST_GAP = 3 * 3600  # normal notices reach the phone at most this often
BATCH = 10 * 60        # a digest waits this long after the first held notice, so a burst lands as one push
WAKE = (8, 22)         # local hours a push may go out
NIGHT_KEY = 'wake:'    # an urgent notice whose key starts so rings at night too: something is being lost right now
REPEAT = 6 * 3600      # the same topic again within this is a repeat, not a new notice
SETTLE = 3600          # a keyed 🔴 failure waits this long for its 🟢 before a digest may carry it
TOPIC_WORDS = 5        # a title's first words are its topic ("🔴 Claude login needs a" refresh on <any box list>)
KEEP_DAYS = 60
RETRY = 60             # after a failed push the next try waits this long, doubling with each failure in a row ...
RETRY_MAX = 30 * 60    # ... up to this: a dead channel writes a failed push twice an hour, not every minute
FAILS_DOWN = 3         # failed pushes in a row that make the channel a problem on /machines
STUCK = 3600           # an urgent notice held this long with nothing reaching the phone is a problem too
DIGEST_LINES = 5

SCHEMA = """
CREATE TABLE IF NOT EXISTS notices (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at REAL NOT NULL,
  level TEXT NOT NULL,              -- urgent | normal | inbox
  title TEXT NOT NULL,              -- line 1: emoji + plain headline
  body TEXT NOT NULL DEFAULT '',
  link TEXT NOT NULL DEFAULT '',    -- where a tap goes (a Beacon path or a full URL)
  source TEXT NOT NULL DEFAULT '',  -- who sent it ("🖥️ devbox", "Outreach")
  key TEXT NOT NULL DEFAULT '',
  topic TEXT NOT NULL DEFAULT '',
  repeats INTEGER NOT NULL DEFAULT 0,
  alone INTEGER NOT NULL DEFAULT 0, -- his own tap's result: goes out by itself, not in a digest
  state TEXT NOT NULL,              -- held | pushed | kept (inbox only) | resolved | dropped
  push_id INTEGER,
  read_at REAL
);
CREATE INDEX IF NOT EXISTS notices_state ON notices(state, created_at);
CREATE INDEX IF NOT EXISTS notices_key ON notices(key, created_at);
CREATE INDEX IF NOT EXISTS notices_topic ON notices(topic, created_at);
CREATE TABLE IF NOT EXISTS pushes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at REAL NOT NULL,
  level TEXT NOT NULL,              -- urgent | digest
  title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '',
  link TEXT NOT NULL DEFAULT '',
  count INTEGER NOT NULL,
  channel TEXT NOT NULL,
  ok INTEGER NOT NULL,
  error TEXT
);
CREATE INDEX IF NOT EXISTS pushes_at ON pushes(at);
"""

RESOLVED_MARKS = ('🟢', '✅')


def clean(text, limit, lines=False):
    """Markdown bold off (a phone shows it raw); one line unless `lines`."""
    text = str(text or '').replace('**', '').replace('__', '')
    return (text.strip() if lines else ' '.join(text.split()))[:limit]


class Notify:
    def __init__(self, store, send=None, tz=TIMEZONE, base='', channel_name=None, off=None):
        self.store = store
        self.channel_name = channel_name or (lambda: 'none')  # what the inbox says pushes go through
        self.send = send  # f(kind, title, body, link) -> (ok, channel, error); None: nothing leaves the hub
        self.tz = ZoneInfo(tz)
        self.base = base.rstrip('/')  # http://<hub>: a push's link must work from the phone
        self.lock = threading.Lock()  # a notice's dedupe and insert; never held while a push is sent
        self.sending = threading.Lock()  # one flush at a time (the minute loop and an urgent post's thread)
        self.inline = False  # tests: an urgent post flushes before it returns
        self.off = off or (lambda: '')  # why the channel can't push at all ('' = it can): no key, no phone
        # what else the hub knows (open alarms, tasks, job names); the live hub sets it
        self.known: Callable[[], inbox.Known] = inbox.Known
        self.down = False  # the last push failed: logged once when it goes down and once when it is back
        with store.connect() as con:
            con.executescript(SCHEMA)
            if 'alone' not in {r[1] for r in con.execute('PRAGMA table_info(notices)')}:
                con.execute('ALTER TABLE notices ADD COLUMN alone INTEGER NOT NULL DEFAULT 0')

    # ------------------------------------------------------------ in

    def post(self, n, now=None):
        """File one notice; urgent ones are pushed before this returns (when the caps allow)."""
        if not isinstance(n, dict):
            raise ValueError('body: expected a JSON object')
        now = now or time.time()
        text = str(n.get('text') or '')
        title = n.get('title') or text.split('\n', 1)[0]
        body = n.get('body') if n.get('title') else (text.split('\n', 1)[1] if '\n' in text else '')
        title, body = inbox.headline(clean(title, 160), clean(body, 2000, lines=True))
        if not title:
            raise ValueError('title: required')
        level = n.get('level') or 'normal'
        if level not in LEVELS:
            raise ValueError(f'level: one of {", ".join(LEVELS)}')
        key = clean(n.get('key'), 120)
        every = n.get('every')
        every = int(every) if str(every or '').isdigit() else 0
        resolved = bool(n.get('resolved')) or title.startswith(RESOLVED_MARKS[0])
        if level == 'urgent' and agent_fixes(key, title):
            level = 'normal'  # an agent's job: it waits for a digest and its fix may withdraw it
        if resolved:
            level = 'inbox'  # a self-fixed failure never pings
        row = {'created_at': now, 'level': level, 'title': title, 'body': body, 'link': clean(n.get('link'), 500),
               'source': clean(n.get('source'), 80), 'key': key, 'topic': topic(title, agent_fixes(key, title)),
               'alone': int(bool(n.get('alone'))),
               'state': 'kept' if level == 'inbox' else 'held'}
        with self.lock, self.store.connect() as con:
            if resolved:  # its alarm, still waiting for a digest or the morning, is old news now
                self.withdraw(row, con)
            same = None
            if key and every:
                same = con.execute('SELECT id, level FROM notices WHERE key = ? AND created_at > ? ORDER BY id DESC LIMIT 1',
                                   (key, now - every)).fetchone()
            if not same and not resolved:
                same = con.execute('SELECT id, level FROM notices WHERE topic = ? AND created_at > ? ORDER BY id DESC LIMIT 1',
                                   (row['topic'], now - REPEAT)).fetchone()
            if same:
                since = [dict(r) for r in con.execute('SELECT * FROM notices WHERE id >= ? ORDER BY id', (same['id'],))]
                if (level == 'urgent' and same['level'] != 'urgent') or inbox.turned(since, row) or self.grew(row, con):
                    same = None  # it turned urgent, came back after its 🟢, or costs twice as much: news, not a repeat
            if same:
                con.execute('UPDATE notices SET repeats = repeats + 1 WHERE id = ?', (same['id'],))
                return dict(self.get(same['id'], con), repeat=True)
            if level != 'inbox' and not row['alone'] and self.told(row, con) and not self.grew(row, con):
                # the phone heard of this trouble today: kept, so the page knows it goes on, and no second ping
                row['state'] = 'kept'
            cur = con.execute('INSERT INTO notices (created_at, level, title, body, link, source, key, topic, alone, state) '
                              'VALUES (:created_at, :level, :title, :body, :link, :source, :key, :topic, :alone, :state)',
                              row)
            nid = cur.lastrowid
        if row['state'] == 'held' and (level == 'urgent' or row['alone']):  # behind the request: a slow push never holds it up
            if self.inline:
                self.flush(now)
            else:
                threading.Thread(target=self.flush, daemon=True, name='notify-now').start()
        with self.store.connect() as con:
            return self.get(nid, con)

    def told(self, row, con):
        """The same trouble pinged, or is about to, in the last day (by its key, its first words, or another sender's name
        for it). What broke again after its 🟢 and a trouble that turns urgent still go out."""
        day = [dict(r) for r in con.execute('SELECT * FROM notices WHERE created_at > ? ORDER BY id',
                                            (row['created_at'] - 86400,))]
        return inbox.told_today(day, row)

    @staticmethod
    def grew(row, con):
        """A loss still going on (NIGHT_KEY) that got much bigger than what the last day's notices said."""
        if row['level'] != 'urgent' or not row['key'].startswith(NIGHT_KEY):
            return False
        day = con.execute('SELECT * FROM notices WHERE created_at > ? AND created_at <= ? AND id != ? ORDER BY id',
                          (row['created_at'] - 86400, row['created_at'], row.get('id', 0)))
        return inbox.worse([dict(r) for r in day], row)

    @staticmethod
    def withdraw(row, con):
        """A 🟢 takes back every unpushed notice of its trouble, whoever sent it."""
        held = [dict(r) for r in con.execute("SELECT * FROM notices WHERE state = 'held' ORDER BY id")]
        pairs = inbox.named([*held, row])
        ids = [x['id'] for name, x in pairs[:-1] if name == pairs[-1][0]]
        con.execute("UPDATE notices SET state = 'resolved' WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(ids),))

    def get(self, nid, con):
        r = con.execute('SELECT * FROM notices WHERE id = ?', (nid,)).fetchone()
        return dict(r) if r else None

    def done(self, body):
        """The page's Done, and its Undo: {ids} or {all}, with `back` to take it back."""
        return self.read(body.get('ids'), bool(body.get('all')), back=bool(body.get('back')))

    def read(self, ids=None, everything=False, now=None, back=False):
        """Done with these notices (or all); `back`: his Undo."""
        now = now or time.time()
        with self.store.connect() as con:
            if back:
                ids = [int(i) for i in (ids or []) if str(i).isdigit()][:500]
                cur = con.execute('UPDATE notices SET read_at = NULL WHERE id IN (SELECT value FROM json_each(?))',
                                  (json.dumps(ids),))
                return {'read': -cur.rowcount}
            if everything:
                cur = con.execute('UPDATE notices SET read_at = ? WHERE read_at IS NULL', (now,))
            else:
                ids = [int(i) for i in (ids or []) if str(i).isdigit()][:500]
                cur = con.execute('UPDATE notices SET read_at = ? WHERE read_at IS NULL AND id IN '
                                  '(SELECT value FROM json_each(?))', (now, json.dumps(ids)))
            return {'read': cur.rowcount}

    # ------------------------------------------------------------ out

    def day_start(self, now):
        d = datetime.fromtimestamp(now, self.tz)
        return d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

    def awake(self, now):
        return WAKE[0] <= datetime.fromtimestamp(now, self.tz).hour < WAKE[1]

    def flush(self, now=None):
        """One pass of the rules: push what may go now. The live hub runs it every minute; an urgent post runs it at once."""
        with self.sending:
            now = now or time.time()
            if self.backing_off(now):
                return None
            kind, items = self.due(now)
            return self.push(kind, items, now) if items else None

    def due(self, now):
        """(kind, notices) the rules let out now, or (None, [])."""
        with self.store.connect() as con:
            held = [dict(r) for r in con.execute("SELECT * FROM notices WHERE state = 'held' ORDER BY id").fetchall()]
            pushes = [dict(r) for r in con.execute(
                'SELECT at, level FROM pushes WHERE ok = 1 AND at >= ? ORDER BY at', (self.day_start(now),))]
            quiet = self.cooling(held, now, con)
            lost = [x for x in held if x['level'] == 'urgent' and x['key'].startswith(NIGHT_KEY)]
            if self.awake(now):  # a loss that is back or grew rings now; at night only what he has not heard of
                quiet -= {x['id'] for x in lost}
            else:
                quiet |= {x['id'] for x in lost if self.grew(x, con)}
        held = [x for x in held if x['id'] not in quiet]
        if not held:
            return None, []
        sent = [p['at'] for p in pushes if p['level'] == 'urgent']
        urgent = [x for x in held if x['level'] == 'urgent']
        if not self.awake(now):
            urgent = [x for x in urgent if x['key'].startswith(NIGHT_KEY)]
        if urgent and len(sent) < URGENT_GUARD and now - max(sent, default=0) >= URGENT_GAP:
            return 'urgent', urgent  # past the quiet budget: urgent breaks through (his ask)
        if len(pushes) - len(sent) >= DAY_CAP or not self.awake(now):
            return None, []
        if len(sent) < URGENT_GUARD:  # an urgent notice waiting out URGENT_GAP goes with sound, never in a quiet push
            held = [x for x in held if x['level'] != 'urgent']
        alone = [x for x in held if x['alone']]
        if alone:  # what his own tap started: by itself and quiet, no digest wait
            return 'alone', alone[:1]
        ready = [x for x in held if not settling(x, now)]
        last = max((p['at'] for p in pushes if p['level'] != 'urgent'), default=0)  # an urgent push never delays a digest
        if not ready or now - last < DIGEST_GAP or now - ready[0]['created_at'] < BATCH:
            return None, []
        return 'digest', ready

    @staticmethod
    def cooling(held, now, con):
        """The held notices whose trouble rang less than REPING ago."""
        told = [dict(r) for r in con.execute('SELECT n.* FROM notices n JOIN pushes p ON p.id = n.push_id '
                                             'WHERE p.ok = 1 AND p.at > ? ORDER BY n.id', (now - REPING,))]
        return inbox.cooling(told, held) if told else set()

    def push(self, kind, items, now):
        jobs = self.known().jobs
        if len(items) == 1:
            x = items[0]
            title, body, link = inbox.plain(x, jobs), inbox.push_body(x['body']), x['link'] or f'/inbox#/n/{x["id"]}'
        else:
            title = f'🔴 {len(items)} things need you' if kind == 'urgent' else digest_title(items)
            items = sorted(items, key=inbox.needs_him)  # what needs him is never the part cut off
            lines = [inbox.plain(x, jobs) for x in items[-DIGEST_LINES:]]
            more = len(items) - len(lines)
            body = '\n'.join(lines) + (f'\n… and {more} more in the inbox' if more else '')
            link = '/inbox'
        if link.startswith('/'):
            link = self.base + link
        ok, channel, error = (False, 'none', 'no channel') if not self.send else self.call(kind, title, body, link)
        with self.store.connect() as con:
            cur = con.execute('INSERT INTO pushes (at, level, title, body, link, count, channel, ok, error) '
                              'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                              (now, kind, title, body, link, len(items), channel, int(ok), error))
            if ok:
                ids = [x['id'] for x in items]
                con.execute("UPDATE notices SET state = 'pushed', push_id = ? WHERE id IN (SELECT value FROM json_each(?))",
                            (cur.lastrowid, json.dumps(ids)))
            con.execute('DELETE FROM notices WHERE created_at < ?', (now - KEEP_DAYS * 86400,))
            con.execute('DELETE FROM pushes WHERE at < ?', (now - KEEP_DAYS * 86400,))
        if ok == self.down:  # a change: down after a good run, or back after failures
            self.down = not ok
            if ok:
                log.warning('phone pushes work again (%s)', channel)
            else:
                log.warning('phone pushes fail (%s): %s; held notices wait in the inbox and are tried again', channel, error)
        return {'kind': kind, 'count': len(items), 'ok': ok, 'channel': channel, 'error': error}

    def failing(self, con):
        """(failed pushes since the last good one, the first of them, the last of them, the last good one's time)."""
        good = con.execute('SELECT MAX(at) FROM pushes WHERE ok = 1').fetchone()[0] or 0
        n, first, last = con.execute('SELECT COUNT(*), MIN(at), MAX(at) FROM pushes WHERE ok = 0 AND at > ?',
                                     (good,)).fetchone()
        return n, first, last, good

    def backing_off(self, now):
        """True while the channel failed lately: the next try waits RETRY, doubling per failure, RETRY_MAX at most."""
        with self.store.connect() as con:
            n, _, last, _ = self.failing(con)
        return bool(n) and now - last < min(RETRY * 2 ** min(n - 1, 16), RETRY_MAX)

    def health(self, now=None):
        """Why the phone gets nothing, in words for the machines page, or None while it works (or the hub never
        pushes: a test or dev hub)."""
        if not self.send:
            return None
        now = now or time.time()
        off = self.off()
        if off:
            return f'phone pings are off: {off}'
        with self.store.connect() as con:
            n, first, _, good = self.failing(con)
            held = [dict(r) for r in con.execute("SELECT * FROM notices WHERE state = 'held' AND level = 'urgent' "
                                                 'AND created_at > ?', (good,))]
            calm = self.cooling(held, now - STUCK, con)  # one that may ring again only since then is not late yet
            late = [x['created_at'] for x in held if x['id'] not in calm]
        morning = self.day_start(now) + WAKE[0] * 3600  # what waited out the night is late only from then on
        if n >= FAILS_DOWN:
            return f'phone pings fail: {n} tries in a row, nothing reached the phone for {max(1, round((now - first) / 3600))} h'
        if late and self.awake(now) and now - max(min(late), morning) >= STUCK:
            return (f'urgent notices wait in the inbox ({len(late)}): none reached the phone for '
                    f'{round((now - min(late)) / 3600)} h')
        return None

    def call(self, kind, title, body, link):
        try:
            return self.send(kind, title, body, link)
        except Exception as e:  # a channel down must never take the hub with it; tried again next pass
            log.exception('sending a %s notice failed', kind)
            return False, 'error', str(e)[:200]

    def watch(self, every=60):
        def loop():
            while True:
                time.sleep(every)
                try:
                    self.flush()
                except Exception:
                    log.exception('a notice flush failed')
        threading.Thread(target=loop, daemon=True, name='notify').start()

    # ------------------------------------------------------------ the inbox page

    def view(self, now=None, limit=50):
        now, known = now or time.time(), self.known()
        with self.store.connect() as con:
            notices = [dict(r) for r in con.execute('SELECT * FROM notices ORDER BY id DESC LIMIT ?', (limit,))]
            recent = [dict(r) for r in con.execute(
                # what is told once and still open (an alarm on the hub's list, a job self-repair gave up on) has no age limit
                "SELECT * FROM notices WHERE created_at > ? OR key LIKE 'repair:%' "
                'OR key IN (SELECT value FROM json_each(?)) ORDER BY id',
                (now - inbox.WINDOW, json.dumps(sorted(known.alarms or ()))))]
            since = self.day_start(now) - 6 * 86400
            pushes = [dict(r) for r in con.execute('SELECT * FROM pushes WHERE at >= ? ORDER BY id DESC', (since,))]
            made = con.execute('SELECT created_at, level FROM notices WHERE created_at >= ?', (since,)).fetchall()
        days = []
        for i in range(6, -1, -1):
            start = self.day_start(now) - i * 86400
            start = self.day_start(start + 3 * 3600)  # a DST day is 23 or 25 hours long
            end = self.day_start(start + 27 * 3600)
            days.append({
                'day': datetime.fromtimestamp(start, self.tz).date().isoformat(),
                'notices': sum(start <= r[0] < end for r in made),
                'pushes': sum(start <= p['at'] < end and p['ok'] for p in pushes),
                'urgent': sum(start <= p['at'] < end and p['ok'] and p['level'] == 'urgent' for p in pushes),
            })
        threads = inbox.threads(recent, known, now)
        return {'now': now, 'unread': sum(t['unread'] for t in threads), 'threads': threads, 'notices': notices,
                'pushes': pushes[:100], 'days': days,
                'channel': self.channel_name() if self.send else 'none',
                'rules': {'day_cap': DAY_CAP, 'reping_h': REPING // 3600, 'digest_gap_h': DIGEST_GAP // 3600,
                          'wake': list(WAKE), 'batch_min': BATCH // 60}}


def digest_title(items):
    """'📬 1 needs you, 4 news': a count of what is inside, so he can leave it."""
    mine = sum(map(inbox.needs_him, items))
    broken = sum(inbox.is_trouble(x) and not inbox.needs_him(x) for x in items)
    counts = [(mine, f'need{"s" * (mine == 1)} you'), (broken, 'broken'), (len(items) - mine - broken, 'news')]
    return '📬 ' + ', '.join(f'{n} {word}' for n, word in counts if n)


def topic(title, fold=False):
    """A title's first words. `fold` (agent work only): numbered copies are one trouble (task-agent-5 and task-agent-9
    failing); never for his hands, where pi-1 and pi-2 offline are two."""
    words = ' '.join(title.lower().split()[:TOPIC_WORDS])
    return re.sub(r'(?<=[a-z])-\d+\b', '', words) if fold else words


def settling(x, now):
    """A keyed 🔴 failure younger than SETTLE: its 🟢 may still come and withdraw it."""
    return bool(x['key']) and x['title'].startswith('🔴') and now - x['created_at'] < SETTLE


def from_alarm(text, key='', quiet=False, source='', urgent=False):
    """A notice from an old-style alarm line (the hub's machine and talk alarms): 🔴 that buzzed = urgent, a quiet
    line (news, not a call to act) and a 🟢 = inbox only, everything else waits for the digest."""
    title = str(text).split('\n', 1)[0]
    level = 'urgent' if urgent or (title.startswith('🔴') and not quiet) else 'inbox' if quiet else 'normal'
    return {'text': text, 'key': key, 'source': source, 'level': level}

