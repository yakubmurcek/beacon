"""Notices: the one way anything reaches the owner's phone, and the rules that keep the quiet ones to a handful a day.

Every sender (the `notify` / `telegram-alarm` command on each box, the hub's own machine and talk alarms, the
Outreach move that finished) posts a notice here. The notice always lands in the inbox on http://beacon/inbox;
whether it also buzzes the phone is decided here, never by the sender:

  urgent  his hands are needed now (a box offline, a login dead, keys to enter). Pushed at once with sound, like Apple's
          time-sensitive level, day or night, with no daily limit (a cap of 4 held back an offline box and the result
          he was waiting for, 2026-12-11): never twice in URGENT_GAP (a burst goes as one), the same trouble (key or
          topic) buzzes as urgent once a day only, and URGENT_GUARD is only a brake for a sender stuck in a loop.
  normal  something finished or worth knowing. Never pushed alone: held, then sent as one quiet digest at most
          every DIGEST_GAP, only in waking hours, after a burst has had BATCH seconds to gather.
          A failure an agent can fix itself (an outdated copy, a stale collector, a job that keeps failing, red
          CI, a full disk: AGENT_FIXES) is never urgent, whatever its sender said: it goes as normal.
  inbox   kept for the record only (a self-fixed failure, a 🟢 "fixed" line). Never pushed.
  agent   not his at all (task 2436, "make it work for me, not me for it"): Beacon's own tooling failing or nagging
          (SELF_KEYS, SELF_WORDS: an outdated copy, a stopped collector, Beacon's own nightly checks, keys not in the
          vault), and any alarm that kept coming back for REPEAT_DAYS days unfixed. Never pushed, off the inbox list;
          each goes to an agent's fix task instead (`file_task`), which the task agent works. Kept for the record.

On top of that: one budget a day (DAY_CAP) for the quiet pushes (digests and what his own tap started), urgent ones
never count against it nor wait for it; a repeat of the same key within its `every`, or of
the same words within REPEAT, only counts on the first notice; a 🟢 resolved notice withdraws the unpushed ones
with its key, and a keyed 🔴 failure waits SETTLE before a digest may carry it, so one that fixes itself
never reaches the phone. Whatever a cap holds back waits in the inbox and rides the next digest.

The channel is pluggable: Web Push to Beacon's home-screen app (hub/webpush.py), else the legacy Telegram sender.

GET  /api/notify            the inbox: notices, unread count, pushes, a 7-day send log, the rules
POST /api/notify            {level, title, body, link, source, key, every}  -> the notice and what happened to it
POST /api/notify/read       {ids: [...]} or {all: true}
"""
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from settings import TIMEZONE

log = logging.getLogger('beacon.notify')

LEVELS = ('urgent', 'normal', 'inbox', 'agent')
DAY_CAP = 8            # quiet pushes a day (digests, his own taps): "not a notification every 5 minutes"
URGENT_GUARD = 20      # urgent pushes a day: no limit he should ever meet, only a brake for a looping sender
URGENT_GAP = 15 * 60   # two urgent pushes at least this far apart (a burst waits and goes as one)
DIGEST_GAP = 3 * 3600  # normal notices reach the phone at most this often
BATCH = 10 * 60        # a digest waits this long after the first held notice, so a burst lands as one push
WAKE = (8, 22)         # local hours a digest may go out; urgent ignores them
REPEAT = 6 * 3600      # the same topic again within this is a repeat, not a new notice
SETTLE = 3600          # a keyed 🔴 failure waits this long for its 🟢 before a digest may carry it
TOPIC_WORDS = 5        # a title's first words are its topic ("🔴 Claude login needs a" refresh on <any box list>)
KEEP_DAYS = 60
# Failures an agent fixes, not his hands (task 1967: 11-25 to 11-29 every urgent slot went to these, mostly at night).
AGENT_FIXES = ('drift:',    # an outdated checkout, an old tool copy, a collector that stopped (hub/freshness.py)
               'job:',      # a scheduled job that keeps failing or did not run (hub/machines.py)
               'failed-',   # a systemd unit's OnFailure alarm on a box ("failed-<unit>.service")
               'disk-')     # a disk filling up (the box's disk-watch)
AGENT_FIX_ENDS = (':disk',)  # the hub's own full-disk alarm, machine:<box>:disk, for a box with no disk-watch (hub/machines.py)
HANDS_KEYS = (':sources',)  # drift:<hub>:sources is the hub's GitHub login gone: his hands (hub/machines.py _lag)
AGENT_FIX_WORDS = ('fails its checks',)  # red CI on main, sent without a key
DIGEST_LINES = 5
# Beacon's own tooling (task 2436): 254 of 889 notices in 14 days were Beacon reporting on itself. An agent's work, never
# his inbox or phone. The hands keys (HANDS_KEYS) stay his.
SELF_KEYS = ('drift:',)  # outdated checkouts and tool copies, stopped collectors, dead hooks (hub/freshness.py)
SELF_UNITS = ('beacon-',)  # Beacon's own scheduled checks (beacon-layout, beacon-ui-review, beacon-quality-nightly) failing:
                           # a unit's OnFailure alarm (failed-<unit>) or the hub's job watch (job:<box>:<kind>:<unit>)
SELF_WORDS = ('not in the vault yet',)  # the keys sweep: an agent moves them into the vault
# Never quieted for repeating: only his hands fix these, and the day a sign-in runs out is the day it matters most.
HANDS_PREFIXES = ('claude-login:', 'fab-signin')
HANDS_WORDS = ('need you', 'signed out', 'signs out', 'sign in', 'log in', 'login')
TASK_LINE = re.compile(r'\(#\d+\)$')  # a task agent's result line ("… (#2396)"): its task exists, never a second one
REPEAT_SQL = {  # the alarm's earlier notices, by its key or else its topic (never a resolved one)
    'key': "SELECT created_at FROM notices WHERE key = ? AND created_at > ? AND level != 'inbox' "
           "AND title NOT LIKE '🟢%' AND title NOT LIKE '✅%'",
    'topic': "SELECT created_at FROM notices WHERE topic = ? AND created_at > ? AND level != 'inbox' "
             "AND title NOT LIKE '🟢%' AND title NOT LIKE '✅%'"}
REPEAT_DAYS = 3  # seen on this many days with no 🟢 in between: one task, and quiet (an offline box buzzed 7 days)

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
  state TEXT NOT NULL,              -- held | pushed | kept (inbox only) | agent (an agent's fix task) | resolved | dropped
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
    def __init__(self, store, send=None, tz=TIMEZONE, base='', channel_name=None):
        self.store = store
        self.channel_name = channel_name or (lambda: 'none')  # what the inbox says pushes go through
        self.send = send  # f(kind, title, body, link) -> (ok, channel, error); None: nothing leaves the hub
        self.tz = ZoneInfo(tz)
        self.base = base.rstrip('/')  # http://<hub>: a push's link must work from the phone
        self.lock = threading.Lock()  # a notice's dedupe and insert; never held while a push is sent
        self.sending = threading.Lock()  # one flush at a time (the minute loop and an urgent post's thread)
        self.inline = False  # tests: an urgent post flushes before it returns
        # f(why, notice): an agent's fix task for a notice that is not his (task_filer below)
        self.file_task: Callable[[str, dict[str, Any]], object] | None = None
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
        title, body = clean(title, 160), clean(body, 2000, lines=True)
        if not title:
            raise ValueError('title: required')
        level = n.get('level') or 'normal'
        if level not in LEVELS:
            raise ValueError(f'level: one of {", ".join(LEVELS)}')
        key = clean(n.get('key'), 120)
        every = n.get('every')
        every = int(every) if str(every or '').isdigit() else 0
        resolved = bool(n.get('resolved')) or title.startswith(RESOLVED_MARKS[0])
        if resolved:
            level = 'inbox'  # a self-fixed failure never pings
        row = {'created_at': now, 'level': level, 'title': title, 'body': body, 'link': clean(n.get('link'), 500),
               'source': clean(n.get('source'), 80), 'key': key, 'topic': topic(title, agent_fixes(key, title)),
               'alone': int(bool(n.get('alone'))),
               'state': 'kept' if level == 'inbox' else 'held'}
        with self.lock, self.store.connect() as con:
            if resolved and key:  # its alarm, still waiting for a digest, is old news now
                base = key[:-3] if key.endswith(':ok') else key
                con.execute("UPDATE notices SET state = 'resolved' WHERE state = 'held' AND key IN (?, ?)", (base, key))
            same = None
            if key and every:
                same = con.execute('SELECT id FROM notices WHERE key = ? AND created_at > ? ORDER BY id DESC LIMIT 1',
                                   (key, now - every)).fetchone()
            if not same and not resolved:
                same = con.execute('SELECT id FROM notices WHERE topic = ? AND created_at > ? ORDER BY id DESC LIMIT 1',
                                   (row['topic'], now - REPEAT)).fetchone()
            if same:
                con.execute('UPDATE notices SET repeats = repeats + 1 WHERE id = ?', (same['id'],))
                return dict(self.get(same['id'], con), repeat=True)
            why = '' if resolved else 'self' if level == 'agent' or self_tooling(key, title) else \
                'repeat' if level != 'inbox' and not his_hands(key, title) and not TASK_LINE.search(title) and \
                self.repeating(con, key, row['topic'], now) else ''
            if why:  # not his: an agent's fix task, never the inbox or the phone
                row['level'] = row['state'] = level = 'agent'
            if level == 'urgent' and agent_fixes(key, title):
                row['level'] = level = 'normal'  # an agent's job: it waits for a digest and its fix may withdraw it
            if level == 'urgent' and con.execute(  # the same trouble already buzzed today: its slot stays for new ones
                    "SELECT 1 FROM notices WHERE level = 'urgent' AND state = 'pushed' AND created_at > ? "
                    "AND (topic = ? OR (key != '' AND key = ?)) LIMIT 1", (now - 86400, row['topic'], key)).fetchone():
                row['level'] = level = 'normal'
            cur = con.execute('INSERT INTO notices (created_at, level, title, body, link, source, key, topic, alone, state) '
                              'VALUES (:created_at, :level, :title, :body, :link, :source, :key, :topic, :alone, :state)',
                              row)
            nid = cur.lastrowid
        if why:
            self.hand_over(why, dict(row, id=nid))
        if level == 'urgent' or row['alone']:  # sent behind the request: a slow push never holds up the sender
            if self.inline:
                self.flush(now)
            else:
                threading.Thread(target=self.flush, daemon=True, name='notify-now').start()
        with self.store.connect() as con:
            return self.get(nid, con)

    def repeating(self, con, key, topic_, now):
        """This alarm (its key, else its topic) already came on REPEAT_DAYS - 1 other days of the last week, with no
        🟢 for it since: today makes REPEAT_DAYS days unfixed."""
        field, value = ('key', key) if key else ('topic', topic_)
        since = now - 7 * 86400
        if key:
            base = key[:-3] if key.endswith(':ok') else key
            fixed = con.execute("SELECT MAX(created_at) FROM notices WHERE key IN (?, ?) AND created_at > ? AND "
                                "(title LIKE '🟢%' OR title LIKE '✅%')", (base, base + ':ok', since)).fetchone()[0]
            since = max(since, fixed or 0)
        rows = con.execute(REPEAT_SQL[field], (value, since)).fetchall()
        days = {datetime.fromtimestamp(r[0], self.tz).date() for r in rows}
        days.add(datetime.fromtimestamp(now, self.tz).date())
        return len(days) >= REPEAT_DAYS

    def hand_over(self, why, notice):
        """The notice to an agent's fix task; a filer that fails loses only the hand-over (the notice stays kept)."""
        filer = self.file_task
        if not filer:
            return
        try:
            filer(why, notice)
        except Exception:
            log.exception('handing notice %s to an agent failed', notice.get('id'))

    def get(self, nid, con):
        r = con.execute('SELECT * FROM notices WHERE id = ?', (nid,)).fetchone()
        return dict(r) if r else None

    def read(self, ids=None, everything=False, now=None):
        now = now or time.time()
        with self.store.connect() as con:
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
            kind, items = self.due(now)
            return self.push(kind, items, now) if items else None

    def due(self, now):
        """(kind, notices) the rules let out now, or (None, [])."""
        with self.store.connect() as con:
            held = [dict(r) for r in con.execute("SELECT * FROM notices WHERE state = 'held' ORDER BY id").fetchall()]
            pushes = [dict(r) for r in con.execute(
                'SELECT at, level FROM pushes WHERE ok = 1 AND at >= ? ORDER BY at', (self.day_start(now),))]
        if not held:
            return None, []
        sent = [p['at'] for p in pushes if p['level'] == 'urgent']
        urgent = [x for x in held if x['level'] == 'urgent']
        if urgent and len(sent) < URGENT_GUARD and now - max(sent, default=0) >= URGENT_GAP:
            return 'urgent', urgent  # day or night, past the quiet budget: urgent breaks through (his ask)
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

    def push(self, kind, items, now):
        if len(items) == 1:
            x = items[0]
            title, body, link = x['title'], x['body'], x['link'] or '/inbox'
        else:
            title = ('🔴 ' if kind == 'urgent' else '📬 ') + f'{len(items)} updates'
            lines = [x['title'] for x in items[-DIGEST_LINES:]]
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
        return {'kind': kind, 'count': len(items), 'ok': ok, 'channel': channel, 'error': error}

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

    def view(self, now=None, limit=300):
        now = now or time.time()
        with self.store.connect() as con:
            notices = [dict(r) for r in con.execute("SELECT * FROM notices WHERE state != 'agent' ORDER BY id DESC LIMIT ?",
                                                    (limit,))]
            unread = con.execute("SELECT COUNT(*) FROM notices WHERE read_at IS NULL AND state != 'agent'").fetchone()[0]
            since = self.day_start(now) - 6 * 86400
            pushes = [dict(r) for r in con.execute('SELECT * FROM pushes WHERE at >= ? ORDER BY id DESC', (since,))]
            made = con.execute("SELECT created_at, level FROM notices WHERE created_at >= ? AND state != 'agent'",
                               (since,)).fetchall()
            to_agent = con.execute("SELECT COUNT(*) FROM notices WHERE state = 'agent' AND created_at >= ?",
                                   (since,)).fetchone()[0]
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
        return {'now': now, 'unread': unread, 'notices': notices, 'pushes': pushes[:100], 'days': days,
                'to_agent': to_agent,  # this week's notices an agent's fix task took instead of him
                'channel': self.channel_name() if self.send else 'none',
                'rules': {'day_cap': DAY_CAP, 'digest_gap_h': DIGEST_GAP // 3600,
                          'wake': list(WAKE), 'batch_min': BATCH // 60}}


# ------------------------------------------------------------ channels

def legacy_bin():
    exe = shutil.which('telegram-alarm') or '/usr/local/bin/telegram-alarm'
    return exe if os.access(exe, os.X_OK) else None


def telegram(kind, title, body, link):
    """The old Telegram sender straight (its --direct skips the hub, so this never loops back here): the channel
    until the phone has subscribed to Beacon's own pushes, and the fallback when those fail."""
    exe = legacy_bin()
    if not exe:
        return False, 'none', 'no channel'
    text = title + (f'\n{body}' if body else '') + (f'\n{link}' if link else '')
    args = [exe, '--direct', '--from', '🔔 Beacon'] + (['--quiet'] if kind != 'urgent' else []) + [text]
    r = subprocess.run(args, capture_output=True, text=True, timeout=90, check=False)
    return r.returncode == 0, 'telegram', None if r.returncode == 0 else (r.stderr or r.stdout).strip()[:200]


def first_of(*senders):
    """A sender that tries each in turn until one takes the push."""
    def send(kind, title, body, link):
        got = (False, 'none', 'no channel')
        for f in senders:
            got = f(kind, title, body, link)
            if got[0]:
                return got
        return got
    return send


def topic(title, fold=False):
    """A title's first words. `fold` (agent work only): numbered copies are one trouble (task-agent-5 and task-agent-9
    failing); never for his hands, where pi-1 and pi-2 offline are two."""
    words = ' '.join(title.lower().split()[:TOPIC_WORDS])
    return re.sub(r'(?<=[a-z])-\d+\b', '', words) if fold else words


def agent_fixes(key, title):
    """A failure an agent can fix by itself: never worth waking him for."""
    if key.endswith(HANDS_KEYS):
        return False
    return key.startswith(AGENT_FIXES) or key.endswith(AGENT_FIX_ENDS) or any(w in title.lower() for w in AGENT_FIX_WORDS)


def self_tooling(key, title):
    """Beacon reporting on its own tooling: an agent's fix task, never his inbox (task 2436)."""
    if key.endswith(HANDS_KEYS):
        return False
    unit = key[len('failed-'):] if key.startswith('failed-') else key.split(':', 3)[3] if \
        key.startswith('job:') and key.count(':') >= 3 else ''
    return key.startswith(SELF_KEYS) or unit.startswith(SELF_UNITS) or any(w in title.lower() for w in SELF_WORDS)


def his_hands(key, title):
    """An alarm only he can clear (a login, keys to enter): it keeps reaching him however often it comes back."""
    t = title.lower()
    return key.endswith(HANDS_KEYS) or key.startswith(HANDS_PREFIXES) or any(w in t for w in HANDS_WORDS)


def settling(x, now):
    """A keyed 🔴 failure younger than SETTLE: its 🟢 may still come and withdraw it."""
    return bool(x['key']) and x['title'].startswith('🔴') and now - x['created_at'] < SETTLE


def from_alarm(text, key='', quiet=False, source='', urgent=False):
    """A notice from an old-style alarm line (the hub's machine and talk alarms): 🔴 that buzzed = urgent, a quiet
    line (news, not a call to act) and a 🟢 = inbox only, everything else waits for the digest."""
    title = str(text).split('\n', 1)[0]
    level = 'urgent' if urgent or (title.startswith('🔴') and not quiet) else 'inbox' if quiet else 'normal'
    return {'text': text, 'key': key, 'source': source, 'level': level}



# ------------------------------------------------------------ an agent's fix task instead of his inbox (task 2436)

SELF_SOURCE = 'notify:self'      # the one task for Beacon's own tooling
REPEAT_SOURCE = 'notify:repeat:'  # + the alarm's key (else its topic): one task per alarm that kept coming back
NOTE_GAP = 86400                 # the same alarm adds a note to its task at most this often
AGENT_TAG = 'claude'             # the task agent works it (step 1 of task 2436 is his go-ahead)

SELF_BODY = """## Goal
Beacon's own tooling stops failing and nagging: outdated copies, stopped collectors, its nightly checks, keys not in
the vault. These notices never reach his inbox or phone (task 2436); this task is where they go instead.

## Done-test
- Every alarm noted below is fixed at its cause, or explained in a note when it is not Beacon's to fix.
- No new note on this task for 24 h after the fix (the alarms stopped).

## Steps
1. 🤖 Read the notes, oldest first; group them by cause.
2. 🤖 Fix each cause in its repo (a PR where the repo needs one); note what each fix was.
3. 🤖 Close this task; the next self-alarm reopens it."""

REPEAT_BODY = """## Goal
An alarm kept coming back for {days} days with nothing fixing it, so it went quiet and became this task (task 2436:
an alarm repeating unfixed costs his attention every day and pays nothing back).

## Done-test
- The cause of "{title}" is fixed and its 🟢 came, or a note says why it can't be and what it needs from him (a ⏳ card).

## Steps
1. 🤖 Find why "{title}" keeps firing (its source, key and the notes below).
2. 🤖 Fix it, or ask him for his hands on one card when only he can (a box to plug in, a login).
3. 🤖 Close this task once the alarm's 🟢 is in the inbox.

## Context
- Source: {source}
- Key: {key}
- Link: {link}"""


def task_filer(tasks, project='beacon'):
    """f(why, notice) for Notify.file_task: find or (re)open the fix task, then note the notice on it (once a day per
    alarm). Tasks.create dedupes on `source`, so the same alarm always lands on the same task."""
    def file(why, n):
        alarm = n.get('key') or n.get('topic') or ''
        if why == 'repeat':
            title = clean(n['title'].lstrip('🔴🟠⚠️ '), 60)
            fields = {'title': f'Alarm fixed for good: {title}', 'source': REPEAT_SOURCE + alarm[:150],
                      'body': REPEAT_BODY.format(days=REPEAT_DAYS, title=n['title'], source=n.get('source') or '-',
                                                 key=n.get('key') or '-', link=n.get('link') or '-')}
        else:
            fields = {'title': "Beacon's own checks pass and stop nagging", 'source': SELF_SOURCE, 'body': SELF_BODY}
        try:
            t = tasks.create(dict(fields, project=project, tags=[AGENT_TAG], priority=3), 'agent')
        except sqlite3.IntegrityError:  # another hand-over made it a moment ago: its source now finds that one
            t = tasks.create(dict(fields, project=project, tags=[AGENT_TAG], priority=3), 'agent')
        if t['status'] in ('done', 'dropped'):
            t = tasks.update(t['id'], {'status': 'todo'})
        mark = f'[{alarm}]'
        recent = [c for c in t.get('comments') or [] if mark in c['text'] and c['at'] > n['created_at'] - NOTE_GAP]
        if not recent:
            text = f'🔔 {n["title"]} {mark}' + (f'\n{n["body"]}' if n.get('body') else '') + \
                (f'\n{n["link"]}' if n.get('link') else '')
            tasks.comment(t['id'], text[:1500], 'notify', at=n['created_at'])
        return t['id']
    return file
