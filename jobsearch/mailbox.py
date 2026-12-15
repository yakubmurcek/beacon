"""Who wrote last, per firm: the owner's own mail, read live from the ai-corpus SQLite (read-only).

The cards (jobsearch/cards.py) match a firm's mail by its addresses and its web domain, so a reply shows on the card
without anyone typing it into applications.md. The corpus keeps one row per mail (source 'icloud-mail'; the first
line of `text` is the subject; meta_json `folder`): a mail in a sent folder is his, one in the inbox or archive is
theirs; drafts, junk and trash are skipped.
  JOB_SEARCH_MAIL_DB   the SQLite to read (empty: no mail); default: the hub's corpus (settings corpus_db)
"""

import datetime as dt
import json
import os
import re
import sqlite3

from . import data

SOURCE = 'icloud-mail'
OUT = ('Sent Messages', 'Sent')
IN = ('INBOX', 'Archive')
DAYS = 365  # older mail says nothing about where a search stands
# Addresses on these domains say nothing about which firm wrote: free mail, job boards, LinkedIn's relays.
SHARED = {
    'gmail.com', 'googlemail.com', 'icloud.com', 'me.com', 'mac.com', 'outlook.com', 'hotmail.com', 'live.com',
    'yahoo.com', 'proton.me', 'protonmail.com', 'seznam.cz', 'email.cz', 'centrum.cz', 'post.cz', 'atlas.cz',
    'volny.cz', 'linkedin.com', 'jobs.cz', 'prace.cz', 'startupjobs.cz', 'lmc.eu',
}
# A machine wrote it (password resets, newsletters, calendar robots): no person answered him.
ROBOT = re.compile(r'^(no-?reply|do-?not-?reply|notifications?|mailer|newsletter|news|marketing|bounce|postmaster)\b')
EMAIL = re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+')


def db_path():
    explicit = os.environ.get('JOB_SEARCH_MAIL_DB')
    return explicit if explicit is not None else data.settings.corpus_db()


def watched(db=None):
    """The files whose change can bring new mail (the SQLite and its write-ahead log)."""
    db = db_path() if db is None else db
    return [db, db + '-wal'] if db else []


def domain_of(text):
    """'https://www.firm.cz/jobs' or 'jana@mail.firm.cz' -> 'firm.cz' style host (www. dropped); '' for shared ones."""
    host = text.split('@')[-1] if '@' in text and '//' not in text else re.sub(r'^\w+://', '', text).split('/')[0]
    host = host.lower().strip().strip('.').removeprefix('www.')
    if not re.match(r'^[\w-]+(\.[\w-]+)+$', host):
        return ''
    return '' if any(host == d or host.endswith('.' + d) for d in SHARED) else host


class Mailbox:
    """Every mail of the last DAYS, indexed by the other side's address and domain."""

    def __init__(self, db=None, today=None):
        self.by_addr, self.by_domain, self.his_threads = {}, {}, set()
        db = db_path() if db is None else db
        if not db or not os.path.exists(db):
            return
        since = ((today or dt.date.today()) - dt.timedelta(days=DAYS)).isoformat()
        try:
            con = sqlite3.connect(f'file:{db}?mode=ro', uri=True, timeout=5)
            try:
                rows = con.execute(
                    "SELECT sender, recipients, ts, substr(text, 1, 200), json_extract(meta_json, '$.folder'), thread_id"
                    ' FROM items WHERE source = ? AND ts >= ?',
                    (SOURCE, since),
                ).fetchall()
            finally:
                con.close()
        except sqlite3.Error:
            return  # no corpus or another shape: the cards show what the files say
        self.his_threads = set()
        for sender, recipients, ts, text, folder, thread in rows:
            mine = folder in OUT
            if not mine and (folder not in IN or ROBOT.match((sender or '').lower())):
                continue
            try:
                to = json.loads(recipients or '[]')
            except ValueError:
                to = []
            others = [a for a in (to if mine else [sender]) if isinstance(a, str)]
            m = {'when': ts or '', 'mine': mine, 'subject': (text or '').split('\n', 1)[0].strip(), 'thread': thread or ''}
            if mine and thread:
                self.his_threads.add(thread)
            for a in {x.lower().strip() for x in others}:
                self.by_addr.setdefault(a, []).append(m)
                d = domain_of(a)
                if d:
                    self.by_domain.setdefault(d, []).append(m)

    def find(self, addrs=(), domains=()):
        """The firm's mails, oldest first: to or from one of its addresses, or anyone on one of its domains."""
        seen, out = set(), []
        hits = [m for a in addrs for m in self.by_addr.get(a.lower(), [])]
        for d in filter(None, domains):  # by domain: only threads he wrote in (not the firm's newsletters and robots)
            hits += [
                m
                for host, ms in self.by_domain.items()
                if host == d or host.endswith('.' + d)
                for m in ms
                if m['mine'] or m['thread'] in self.his_threads
            ]
        for m in hits:
            if id(m) not in seen:
                seen.add(id(m))
                out.append(m)
        return sorted(out, key=lambda m: m['when'])


def emails(text):
    return {e.lower().rstrip('.') for e in EMAIL.findall(text or '')}
