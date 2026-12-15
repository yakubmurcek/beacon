"""Who wrote last, per firm: read live from the owner's mail in ai-corpus, never copied into a file.

ai-corpus ingests the mailbox into its SQLite (source 'icloud-mail', one row per message and folder; settings
`corpus_db()`), every few minutes. This reads it read-only:
  - his mail is what sits in a Sent folder; theirs is any other folder but drafts, junk and deleted (drafts are one
    row per autosave); one message in two folders counts once;
  - only conversations count (Mailbox): theirs counts in a thread he wrote in, from a person he wrote to, or from
    the domain of a firm he applied to; role addresses (info@, careers@) only in his threads; no-reply and
    newsletter senders never;
  - a mail belongs to a firm by an address the data folder names (firm list `email`, a draft's To:, the note), by
    the firm's web and address domains once he applied, else when the domain's name is the firm's name
    (coolpeople.cz for CoolPeople Technology); free mail, hiring platforms and a domain two firms claim only ever
    match a full address.
No corpus on this box (a laptop, CI): no mail state, the cards stay as the files say.
"""

import datetime as dt
import json
import os
import re
import sqlite3
import time
import zoneinfo

from .data import settings  # the hub's settings, read the way the hub reads them

DAYS = 180  # how far back a conversation counts
STAMP_TTL = 60  # seconds between two looks at whether the mailbox changed
SENT = {'Sent Messages', 'Sent', 'Sent Items'}
NOT_MAIL = {'Drafts', 'Junk', 'Junk E-mail', 'Spam', 'Deleted Messages', 'Deleted Items', 'Trash', 'Bin'}
FREE = {
    'gmail.com', 'googlemail.com', 'outlook.com', 'hotmail.com', 'live.com', 'msn.com', 'icloud.com', 'me.com',
    'mac.com', 'yahoo.com', 'proton.me', 'protonmail.com', 'seznam.cz', 'email.cz', 'centrum.cz', 'post.cz',
    'volny.cz', 'atlas.cz', 'tiscali.cz', 'quick.cz', 'gmx.com', 'gmx.net', 'aol.com',
}
# hiring platforms that mail for many employers: never a firm's domain, only a full address
SHARED = {
    'teamio.eu', 'lmc.cz', 'jobs.cz', 'prace.cz', 'startupjobs.cz', 'linkedin.com', 'greenhouse.io', 'lever.co',
    'ashbyhq.com', 'workable.com', 'recruitee.com', 'breezy.hr', 'bamboohr.com', 'smartrecruiters.com', 'personio.de',
    'personio.com', 'teamtailor.com', 'jobstack.it', 'gem.com', 'myworkday.com', 'nofluffjobs.com',
}
AUTO = re.compile(
    r'(^|[-_.+])(no-?_?reply|do-?not-?reply|newsletters?|news|notifications?|notify|mailer-daemon|postmaster|marketing|bounces?)'
    r'([-_.+]|@)'
)
ROLE = re.compile(
    r'^(info|hello|hi|team|support|help|billing|invoices?|sales|office|contact|careers?|jobs?|hr|recruit\w*|kariera)@'
)
ADDR = re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+')
_stamp = {}  # db -> (when, value)


def owner_addresses():
    return {e.lower() for e in settings.OWNER.get('emails') or []}


def connect(db):
    if not db or not os.path.isfile(db):
        return None
    try:
        return sqlite3.connect(f'file:{db}?mode=ro', uri=True, timeout=5)
    except sqlite3.Error:
        return None


def stamp(db=None):
    """A value that changes when a mail arrives or is re-filed (a sent draft keeps its row and changes its folders):
    the page rebuilds the cards on it. Looked at once a minute at most; None: no corpus."""
    db = db or settings.corpus_db()
    when, value = _stamp.get(db, (0.0, None))
    if time.monotonic() - when < STAMP_TTL and when:
        return value
    con = connect(db)
    value = None
    if con is not None:
        try:
            value = con.execute(
                "SELECT count(*), max(ts), sum(length(meta_json)) FROM items WHERE source='icloud-mail'"
            ).fetchone()
        except sqlite3.Error:
            value = None
        finally:
            con.close()
    _stamp[db] = (time.monotonic(), value)
    return value


def read(db=None, me=None, now=None):
    """The mail of the last DAYS days: [{id, ts (UTC ISO), mine, other: [address], subject, thread}], oldest first."""
    me = me or owner_addresses()
    con = connect(db or settings.corpus_db())
    if con is None or not me:
        return []
    since = ((now or dt.datetime.now(dt.UTC)) - dt.timedelta(days=DAYS)).strftime('%Y-%m-%dT%H:%M:%SZ')
    try:
        rows = con.execute(
            "SELECT id, thread_id, sender, recipients, ts, substr(text, 1, 300), meta_json FROM items "
            "WHERE source='icloud-mail' AND ts >= ? ORDER BY ts",
            (since,),
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        con.close()
    out, seen = [], set()
    for rid, thread, raw_sender, recipients, ts, text, meta in rows:
        m = _json(meta)
        m = m if isinstance(m, dict) else {}
        folders = m.get('folders') if isinstance(m.get('folders'), list) else [m.get('folder')]
        folders = {f for f in folders if isinstance(f, str)}
        sender = str(raw_sender or '').strip().lower()
        mine = sender in me
        if (mine and not folders & SENT) or (not mine and (not folders or folders & NOT_MAIL)):
            continue  # drafts (one row per autosave), junk, deleted; a mail of his outside Sent is a draft
        key = m.get('message_id') or rid
        if key in seen:
            continue
        seen.add(key)
        if mine:
            to = _json(recipients)
            to = to if isinstance(to, list) else ADDR.findall(str(recipients or ''))
            other = [a.lower() for a in to if isinstance(a, str) and a.lower() not in me]
        else:
            other = [sender] if sender else []
        if not other:
            continue
        subject = str(text or '').split('\n', 1)[0].strip()
        out.append({'id': rid, 'ts': str(ts), 'mine': mine, 'other': other, 'subject': subject[:160], 'thread': thread})
    return out


def _json(raw):
    try:
        return json.loads(raw) if raw else None
    except (ValueError, TypeError):
        return None


def domain(addr):
    return addr.rsplit('@', 1)[-1].lower().removeprefix('www.')


def host(url):
    h = re.sub(r'^https?://', '', (url or '').lower()).split('/')[0].split(':')[0]
    return h.rsplit('@', 1)[-1].removeprefix('www.')  # a URL, or '@' + an address for its domain


def firm_of(emails, webs, key):
    """What makes an address the firm's: the addresses the files name, the domains given (its web, its addresses'
    domains, once he applied), its name. Free mail and hiring platforms only ever by the full address."""
    emails = {e.lower() for e in emails}
    domains = {host(w) for w in webs if host(w)}
    return {'key': key, 'emails': emails, 'domains': {d for d in domains if '.' in d and d not in FREE | SHARED}}


def named(d, key):
    """Is the domain's name the firm's name (coolpeople.cz for coolpeopletechnology)?"""
    parts = d.split('.')
    label = (parts[-2] if len(parts) >= 2 else '').replace('-', '')
    if not label or not key or d in FREE | SHARED:
        return False
    return label == key or (len(label) >= 6 and key.startswith(label)) or (len(key) >= 6 and label.startswith(key))


def local(ts):
    """A corpus time (UTC) as the owner's local 'YYYY-MM-DDTHH:MM'."""
    try:
        t = dt.datetime.fromisoformat(ts.replace('Z', '+00:00'))
    except (ValueError, AttributeError):
        return ts or ''
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.UTC)
    return t.astimezone(zoneinfo.ZoneInfo(settings.TIMEZONE)).strftime('%Y-%m-%dT%H:%M')


class Mailbox:
    """The conversations in a mailbox, indexed once by address and domain, so each card's state is a lookup.
    A mail to him counts when it answers him: in a thread he wrote in, or from a person he wrote to. One from the
    domain of a firm he applied to counts for that firm only (a recruiter answering a form). Role addresses (info@,
    careers@) count only in his threads, no-reply and newsletter senders never."""

    def __init__(self, mails):
        self.wrote = wrote = {a for x in mails if x['mine'] for a in x['other']}
        threads = {x['thread'] for x in mails if x['mine'] and x['thread']}
        self.mails = []  # (mail, answers him for sure)
        for x in mails:
            if x['mine']:
                self.mails.append((x, True))
                continue
            who = x['other'][0]
            if AUTO.search(who):
                continue
            if bool(x['thread']) and x['thread'] in threads:
                self.mails.append((x, True))
            elif not ROLE.match(who):
                self.mails.append((x, who in wrote))
        self.by_addr, self.by_domain = {}, {}
        for i, (x, _) in enumerate(self.mails):
            for a in x['other']:
                self.by_addr.setdefault(a, set()).add(i)
                self.by_domain.setdefault(domain(a), set()).add(i)

    def __bool__(self):
        return bool(self.mails)

    def domains(self, firm):
        """The mailbox's domains that are this firm's (its own, a subdomain of it, or its name)."""
        own = firm['domains']
        return {d for d in self.by_domain if d not in FREE | SHARED and (
            any(d == x or d.endswith('.' + x) for x in own) or named(d, firm['key']))}

    def state(self, firm, applied, shared=frozenset()):
        """The firm's conversation: {who: 'me'|'them', at, address, subject, count, mails: [the last 5, newest
        first]}, or None. `shared`: domains two firms claim, matched by full address only."""
        doms = self.domains(firm) - set(shared)
        hits = set().union(*(self.by_addr.get(a, set()) for a in firm['emails']), *(self.by_domain[d] for d in doms))
        got = []
        for i in sorted(hits):
            x, sure = self.mails[i]
            if not (sure or applied):
                continue
            hit = [a for a in x['other'] if a in firm['emails'] or domain(a) in doms]
            got.append({'who': 'me' if x['mine'] else 'them', 'at': local(x['ts']), 'address': hit[0], 'subject': x['subject']})
        if not got:
            return None
        return {**got[-1], 'count': len(got), 'mails': got[::-1][:5]}
