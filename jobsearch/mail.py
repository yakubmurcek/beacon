"""Who wrote last, per firm: read live from the owner's mail in ai-corpus, never copied into a file.

ai-corpus ingests the mailbox into its SQLite (source 'icloud-mail', one row per message and folder; settings
`corpus_db()`), every few minutes. This reads it read-only:
  - his mail is what sits in a Sent folder, theirs what sits in the inbox or the archive; drafts (one row per
    autosave), junk and deleted mail are left out, and one message in two folders counts once;
  - only conversations count: a mail to him counts when he has written to that address or in that thread, or when
    it comes from the firm's own domain to a firm he applied to (a recruiter answering a form); newsletters and
    no-reply senders never do;
  - a mail belongs to a firm by an address the data folder names (firm list `email`, a draft's To:), by the
    firm's web domain, else when the domain's name is the firm's name (coolpeople.cz for CoolPeople Technology);
    free mail domains only ever match a full address.
No corpus on this box (a laptop, CI): no mail state, the cards stay as the files say.
"""

import datetime as dt
import json
import os
import re
import sqlite3
import sys
import zoneinfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'hub'))
import settings  # noqa: E402

DAYS = 180  # how far back a conversation counts
SENT = {'Sent Messages', 'Sent', 'Sent Items'}
RECEIVED = {'INBOX', 'Archive'}
FREE = {
    'gmail.com', 'googlemail.com', 'outlook.com', 'hotmail.com', 'live.com', 'msn.com', 'icloud.com', 'me.com',
    'mac.com', 'yahoo.com', 'proton.me', 'protonmail.com', 'seznam.cz', 'email.cz', 'centrum.cz', 'post.cz',
    'volny.cz', 'atlas.cz', 'tiscali.cz', 'quick.cz', 'gmx.com', 'gmx.net', 'aol.com',
}
AUTO = re.compile(
    r'^(no-?reply|do-?not-?reply|newsletter|news|notifications?|notify|mailer-daemon|postmaster|marketing|bounce)[\w.+-]*@'
)
ADDR = re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+')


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
    """A cheap value that changes when a mail arrives: the page rebuilds the cards on it (None: no corpus)."""
    con = connect(db or settings.corpus_db())
    if con is None:
        return None
    try:
        return con.execute("SELECT count(*), max(ts) FROM items WHERE source='icloud-mail'").fetchone()
    except sqlite3.Error:
        return None
    finally:
        con.close()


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
        try:
            m = json.loads(meta or '{}') or {}
        except ValueError:
            m = {}
        folders = set(m.get('folders') or [m.get('folder')])
        sender = (raw_sender or '').strip().lower()
        mine = sender in me
        if not (folders & (SENT if mine else RECEIVED)):
            continue  # drafts, junk, deleted; a mail of his outside Sent is a draft
        key = m.get('message_id') or rid
        if key in seen:
            continue
        seen.add(key)
        if mine:
            try:
                to = json.loads(recipients or '[]')
            except ValueError:
                to = ADDR.findall(recipients or '')
            other = [a.lower() for a in to if isinstance(a, str) and a.lower() not in me]
        else:
            other = [sender]
        if not other:
            continue
        subject = (text or '').split('\n', 1)[0].strip()
        out.append({'id': rid, 'ts': ts, 'mine': mine, 'other': other, 'subject': subject[:160], 'thread': thread})
    return out


def conversations(mails):
    """Only the mails of real conversations (see the module's docstring): his, and theirs that answer him."""
    wrote = {a for x in mails if x['mine'] for a in x['other']}
    threads = {x['thread'] for x in mails if x['mine'] and x['thread']}
    for x in mails:
        if x['mine']:
            yield x, True
        elif not AUTO.match(x['other'][0]):
            yield x, x['other'][0] in wrote or (x['thread'] in threads and bool(x['thread']))


def domain(addr):
    return addr.rsplit('@', 1)[-1].lower().removeprefix('www.')


def host(url):
    h = re.sub(r'^https?://', '', (url or '').lower()).split('/')[0].split(':')[0]
    return h.removeprefix('www.')


def matches(addr, firm):
    """Is this address the firm's? firm: {key, emails, domains}."""
    if addr in firm['emails']:
        return True
    d = domain(addr)
    if d in FREE:
        return False
    if any(d == x or d.endswith('.' + x) for x in firm['domains']):
        return True
    parts = d.split('.')
    label, key = (parts[-2] if len(parts) >= 2 else ''), firm['key']
    if not label:
        return False
    return label == key or (len(label) >= 5 and key.startswith(label)) or (len(key) >= 5 and label.startswith(key))


def firm_of(emails, webs, key):
    emails = {e.lower() for e in emails}
    domains = {domain(e) for e in emails if domain(e) not in FREE} | {host(w) for w in webs if host(w)}
    return {'key': key, 'emails': emails, 'domains': {d for d in domains if '.' in d and d not in FREE}}  # never a bare TLD


def local(ts):
    """A corpus time (UTC) as the owner's local 'YYYY-MM-DDTHH:MM'."""
    try:
        t = dt.datetime.fromisoformat(ts.replace('Z', '+00:00'))
    except (ValueError, AttributeError):
        return ts or ''
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.UTC)
    return t.astimezone(zoneinfo.ZoneInfo(settings.TIMEZONE)).strftime('%Y-%m-%dT%H:%M')


def state(mails, firm, applied):
    """The firm's conversation: {who: 'me'|'them', at, address, subject, count, mails: [the last 5, newest first]}
    or None when there is none."""
    got = []
    for x, answered in conversations(mails):
        hit = [a for a in x['other'] if matches(a, firm)]
        if not hit or not (answered or applied):
            continue
        got.append({'who': 'me' if x['mine'] else 'them', 'at': local(x['ts']), 'address': hit[0], 'subject': x['subject']})
    if not got:
        return None
    last = got[-1]
    return {**last, 'count': len(got), 'mails': got[::-1][:5]}
