"""Who wrote last, per firm: the owner's own mail, read live from the ai-corpus SQLite (read-only).

The cards (jobsearch/cards.py) match a firm's mail by its addresses and its web domain, so a reply shows on the card
without anyone typing it into applications.md. The corpus keeps one row per mail (source 'icloud-mail'; the first
line of `text` is the subject; meta_json `folder`): a mail in a sent folder is his, any other is
theirs (so is one he filed into his own folders); drafts, junk and trash are skipped.
  JOB_SEARCH_MAIL_DB   the SQLite to read (empty: no mail); default: the hub's corpus (settings corpus_db)
"""

import datetime as dt
import json
import logging
import os
import re
import sqlite3
import urllib.parse

from . import data

SOURCE = 'icloud-mail'
OUT = ('Sent Messages', 'Sent')
SKIP = ('Drafts', 'Junk', 'Spam', 'Trash', 'Deleted Messages', 'Notes')  # his own folders count as received
DAYS = 365  # older mail says nothing about where a search stands
# Addresses on these domains say nothing about which firm wrote: free mail, job boards, LinkedIn's relays.
SHARED = {
    'gmail.com', 'googlemail.com', 'icloud.com', 'me.com', 'mac.com', 'outlook.com', 'hotmail.com', 'live.com',
    'yahoo.com', 'proton.me', 'protonmail.com', 'seznam.cz', 'email.cz', 'centrum.cz', 'post.cz', 'atlas.cz',
    'volny.cz', 'linkedin.com', 'jobs.cz', 'prace.cz', 'startupjobs.cz', 'lmc.eu',
}
log = logging.getLogger(__name__)
# An out-of-office or an automatic 'we got it': nobody answered him yet.
AUTO = re.compile(
    r'^(automatic reply|auto(matic)?[- ]?reply|autoreply|auto:|out of office|abwesenheit|automatická odpověď|nepřítomnost)',
    re.I,
)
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
    """Every mail of the last DAYS, indexed by the other side's address and domain and by thread."""

    def __init__(self, db=None, today=None):
        self.by_addr, self.by_domain, self.by_thread, self.db = {}, {}, {}, None
        db = db_path() if db is None else db
        if not db or not os.path.exists(db):
            return
        since = ((today or dt.date.today()) - dt.timedelta(days=DAYS)).isoformat()
        try:
            con = sqlite3.connect(f'file:{urllib.parse.quote(db)}?mode=ro', uri=True, timeout=5)
            try:
                rows = con.execute(
                    'SELECT rowid, sender, recipients, ts, substr(text, 1, 200),'
                    " CASE WHEN json_valid(meta_json) THEN json_extract(meta_json, '$.folder') END, thread_id"
                    ' FROM items WHERE source = ? AND ts >= ?',
                    (SOURCE, since),
                ).fetchall()
            finally:
                con.close()
        except sqlite3.Error as e:  # the cards then show what the files say; the log says why the mail is missing
            log.warning('job search mail: %s unreadable: %s', db, e)
            return
        self.db = db
        for rowid, sender, recipients, ts, text, folder, thread in rows:
            subject = str(text or '').split('\n', 1)[0].strip()
            mine = folder in OUT
            robot = ROBOT.match(str(sender or '').lower()) or AUTO.match(subject)
            if not mine and (not folder or folder in SKIP or robot):
                continue
            try:
                to = json.loads(recipients or '[]')
            except (TypeError, ValueError):
                to = []
            others = [a for a in ((to if isinstance(to, list) else []) if mine else [sender]) if isinstance(a, str)]
            m = {'id': rowid, 'when': str(ts or ''), 'mine': mine, 'subject': subject, 'thread': str(thread or '')}
            if m['thread']:
                self.by_thread.setdefault(m['thread'], []).append(m)
            for a in {x.lower().strip() for x in others}:
                m.setdefault('addrs', set()).add(a)
                self.by_addr.setdefault(a, []).append(m)
                d = domain_of(a)
                if d:
                    self.by_domain.setdefault(d, []).append(m)

    def bodies(self, ids):
        """{rowid: the mail's text without its subject line, the quoted older mails and the signature}."""
        ids = [i for i in ids if isinstance(i, int)]
        if not ids or not self.db:
            return {}
        try:
            con = sqlite3.connect(f'file:{urllib.parse.quote(self.db)}?mode=ro', uri=True, timeout=5)
            try:
                rows = con.execute(
                    'SELECT rowid, substr(text, 1, 6000) FROM items WHERE rowid IN (SELECT value FROM json_each(?))',
                    (json.dumps(ids),),
                ).fetchall()
            finally:
                con.close()
        except sqlite3.Error as e:
            log.warning('job search mail: %s unreadable: %s', self.db, e)
            return {}
        return {i: own_words(t) for i, t in rows}

    def on_domain(self, d):
        return [m for host, ms in self.by_domain.items() if host == d or host.endswith('.' + d) for m in ms]

    def find(self, addrs=(), domains=(), talking=False):
        """The firm's mails, oldest first. His own: to one of its addresses, or (once he is in touch) to anyone on its
        domain. Theirs: in a thread he wrote in (a colleague or a recruiter's own address too), or from a listed
        address once the files say he is in touch (a form application gets its first answer by mail)."""
        addrs = {a.lower() for a in addrs}
        direct = [m for a in addrs for m in self.by_addr.get(a, [])]
        mine = [m for m in direct if m['mine']]
        if talking or mine:  # his mail to anyone on the domain counts once he is in touch
            mine += [m for d in domains if d for m in self.on_domain(d) if m['mine']]
        threads = {m['thread'] for m in mine if m['thread']}
        theirs = [m for t in threads for m in self.by_thread.get(t, []) if not m['mine']]
        if talking:
            theirs += [m for m in direct if not m['mine']]
        seen, out = set(), []
        for m in mine + theirs:
            if id(m) not in seen:
                seen.add(id(m))
                out.append(m)
        return sorted(out, key=lambda m: m['when'])


QUOTE = re.compile(r'^(On .{5,200} wrote:|Dne .{5,200} napsal.*:|-{2,} ?(Original|Forwarded|Původní).*|From: .*|Od: .*|>.*)$',
                   re.M | re.I)


def own_words(text, limit=900):
    """A mail's own new words: no subject line, nothing from the first quote header on, whitespace folded."""
    body = str(text or '').split('\n', 1)[1] if '\n' in str(text or '') else ''
    m = QUOTE.search(body)
    body = body[:m.start()] if m else body
    body = re.sub(r'\s+', ' ', body).strip()
    return body if len(body) <= limit else body[:limit].rsplit(' ', 1)[0] + ' …'


def emails(text):
    return {e.lower().rstrip('.') for e in EMAIL.findall(text or '')}
