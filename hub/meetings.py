# pyright: strict
"""Meetings at http://beacon/meetings: every recorded meeting, call and dictated note, and whether it was dealt with.

The owner records meetings and notes (Wispr Flow, Voice Memos); a job on another box (the calls repo's
`wispr_sync.py` / `auto_transcribe.py`) saves each as `output-scribe/<base>.txt` with sidecars: `.meta.json` (the
digest: speakers, summary, action items, follow-ups) and, for Wispr, `.wispr.md` (Wispr's own title and summary).
Then he talks it through with Claude and files tasks. This page says, per recording, which of that happened:

  - tasks:  every task whose body names the recording's file (the digest files them with the transcript link;
            "Make task" on this page writes the same link), open and closed;
  - talked: Claude sessions he drove (week.driven) that name the recording (its title, file name or Wispr link)
            in ai-corpus. A session naming 3+ recordings is a listing (a brief, a commit log), not a talk-through;
  - his mark: Done or Skip, stored here, beats both.
  - suggested tasks: the digest's follow-ups and his action items, and Wispr's "Next steps"; no model call.

Folder: settings `paths.calls_repo` when it exists on this box, else the corpus' mirror of that repo
(`<paths.corpus>/originals/transcripts`). Without either the page shows its empty state.

  GET  /api/meetings                   the list (his login or the token)
  POST /api/meetings/mark  {base, state: done|skip|open}
  POST /api/meetings/task  {base, text}   files one suggestion as a task, linked by the transcript path
"""
import contextlib
import datetime
import json
import logging
import os
import pathlib
import re
import sqlite3
import threading
import time
import unicodedata
from typing import Any, cast
from zoneinfo import ZoneInfo

import settings
import week

log = logging.getLogger('beacon.meetings')

SCHEMA = '''
CREATE TABLE IF NOT EXISTS meeting_marks (
  base TEXT PRIMARY KEY,   -- the recording's file name without extension
  state TEXT NOT NULL,     -- done | skip
  at REAL NOT NULL
);
'''
MARKS = ('done', 'skip')
SHORT_MIN = 2           # a recording under this many minutes is a fragment (a stray tap), folded away
LISTING = 3             # a session naming this many recordings is a listing, not a talk-through
OPENING_SEC = 3 * 3600  # named this soon after the session began: the session is about it (later: a passing mention)
GIST_MAX = 260
SUGGEST_MAX = 6
SUGGEST_LEN = 400     # a filed suggestion's longest text
CACHE_SEC = 60
SOURCE = 'claude-sessions'
STAMP = re.compile(r'--> (\d+):(\d+):(\d+)')
WHEN = re.compile(r'(\d{4}-\d{2}-\d{2})_(\d{2})-(\d{2})-(\d{2})$')
GENERIC = re.compile(r'^(speaker[ _]?\d+|vedlejší hlas|neznámý.*|unknown.*|.*\bhlas\b.*)$', re.I)
NEXT_HEAD = re.compile(r'^#{2,4}\s*(další kroky|next steps|action items|to-?dos?|úkoly)\s*$', re.I)
WHO_PREFIX = re.compile(r'^\((?:speaker \d+|[^)]{1,40})\)\s*', re.I)
WISPR_LINK = re.compile(r'https://notes\.wisprflow\.ai/shared/([A-Za-z0-9_-]{16,})')


def fold(text: str) -> str:
    t = unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z0-9]+', ' ', t).strip()


def folder() -> str | None:
    """The calls repo on this box, else the corpus' mirror of it; None when neither is here."""
    paths = cast(dict[str, Any], settings.CONFIG.get('paths') or {})
    for d in (os.environ.get('MEETINGS_DIR'), paths.get('calls_repo'),
              os.path.join(str(paths.get('corpus')), 'originals', 'transcripts') if paths.get('corpus') else None):
        if d and os.path.isdir(os.path.join(os.path.expanduser(d), 'output-scribe')):
            return os.path.expanduser(d)
    return None


def is_me(name: str) -> bool:
    names = cast(list[str], settings.OWNER.get('names') or [settings.OWNER_NAME])
    n = fold(name)
    return n in {fold(x) for x in names} or n in {fold(x).split(' ')[0] for x in names}


def read_json(path: pathlib.Path) -> dict[str, Any]:
    with contextlib.suppress(OSError, ValueError):
        out: object = json.loads(path.read_text(encoding='utf-8'))
        if isinstance(out, dict):
            return cast(dict[str, Any], out)
    return {}


def strs(v: object) -> list[str]:
    return [str(x) for x in cast(list[Any], v) if isinstance(x, str) and x.strip()] if isinstance(v, list) else []


def wispr_parts(text: str) -> dict[str, Any]:
    """Wispr's title, start, one-line gist and next steps from a `.wispr.md`."""
    lines = text.splitlines()
    title = next((ln[2:].strip() for ln in lines if ln.startswith('# ')), '')
    start = next((m.group(1) for ln in lines if (m := re.search(r'Start:\s*(\S+)', ln))), '')
    end = next((m.group(1) for ln in lines if (m := re.search(r'End:\s*(\S+)', ln))), '')
    gist, in_summary, in_next = '', False, False
    steps: list[str] = []
    for ln in lines:
        s = ln.strip()
        if s.startswith('## '):
            in_summary, in_next = s.lower().startswith('## wispr summary'), bool(NEXT_HEAD.match(s))
            continue
        if s.startswith('#'):
            in_next = bool(NEXT_HEAD.match(s))
            continue
        if in_summary and not gist and s and not s.startswith('-'):
            gist = s
        if in_next and s.startswith('- '):
            steps.append(WHO_PREFIX.sub('', s[2:].strip()))
    link = WISPR_LINK.search(text)
    return {'title': title, 'start': start, 'end': end, 'gist': gist, 'steps': steps, 'link': link.group(0) if link else ''}


def epoch(started: str) -> float:
    """When it began, in seconds; a time without a zone is the deployment's own (file names are local time)."""
    try:
        d = datetime.datetime.fromisoformat(str(started).replace('Z', '+00:00'))
    except ValueError:
        return 0.0
    if d.tzinfo is None:
        try:
            d = d.replace(tzinfo=ZoneInfo(settings.TIMEZONE))
        except Exception:  # an unknown zone name: read it as UTC
            d = d.replace(tzinfo=datetime.UTC)
    return d.timestamp()


def read_text(path: pathlib.Path) -> str:
    try:
        return path.read_text(encoding='utf-8', errors='replace')
    except (OSError, ValueError):
        return ''


def minutes(txt: str) -> int:
    stamps = STAMP.findall(txt)
    if not stamps:
        return 0
    h, m, s = (int(x) for x in stamps[-1])
    return round((h * 3600 + m * 60 + s) / 60)


def suggestions(meta: dict[str, Any], steps: list[str]) -> list[str]:
    """Things he could make a task of: the digest's follow-ups, his own action items, Wispr's next steps."""
    out: list[str] = []
    fups: object = meta.get('follow_ups')
    for f in cast(list[Any], fups if isinstance(fups, list) else []):
        if isinstance(f, dict) and isinstance(cast(dict[str, Any], f).get('what'), str):
            out.append(str(cast(dict[str, Any], f)['what']))
    for a in strs(meta.get('action_items')):
        who, _, what = a.partition(':')
        if what and is_me(who):
            out.append(what.strip())
        elif not what:
            out.append(a)
    out += steps
    seen: set[str] = set()
    uniq: list[str] = []
    for s in out:
        k = fold(s)[:60]
        if k and k not in seen:
            seen.add(k)
            uniq.append(s.strip().rstrip('.'))
    return uniq[:SUGGEST_MAX]


def read_recording(out: pathlib.Path, base: str) -> dict[str, Any]:
    txt = read_text(out / f'{base}.txt')
    meta = read_json(out / f'{base}.meta.json')
    wtext = read_text(out / f'{base}.wispr.md')
    w = wispr_parts(wtext) if wtext else {}
    sp: object = meta.get('speakers')
    names: list[Any] = (list(cast(dict[str, Any], sp).values()) if isinstance(sp, dict)
                        else cast(list[Any], sp) if isinstance(sp, list) else [])
    speakers = [str(v) for v in names if isinstance(v, str)]
    people: list[str] = []
    for n in speakers:
        if n.strip() and not is_me(n) and not GENERIC.match(n.strip()) and n not in people:
            people.append(n.strip()[:48])
    when = WHEN.search(base)
    at = next((e for e in (epoch(str(c)) for c in (meta.get('started_at'), w.get('start'),
               f'{when.group(1)}T{when.group(2)}:{when.group(3)}:{when.group(4)}' if when else '') if c) if e > 0), 0.0)
    source = 'note' if base.startswith('note-') else 'wispr' if meta.get('source') == 'wispr' or w else 'memo'
    summary = str(meta.get('summary') or '')
    gist = str(w.get('gist') or '') or summary.split('. ')[0]
    if len(gist) > GIST_MAX:
        gist = gist[:GIST_MAX - 1].rsplit(' ', 1)[0] + '…'
    title = next((t for t in (str(w.get('title') or '').strip(), str(meta.get('title') or '').strip())
                  if t and not re.match(r'^wispr[ _-]*\d{4}', t, re.I) and t != base), '')
    mins = minutes(txt)
    w0, w1 = epoch(str(w.get('start') or '')), epoch(str(w.get('end') or ''))
    if 0 < w0 <= w1:  # Wispr's own clock: its transcript times are only estimated
        mins = max(mins, round((w1 - w0) / 60))
    return {
        'base': base, 'source': source, 'at': at, 'minutes': mins,
        'title': title if fold(title) not in ('', 'wispr') else _name_of(base),
        'gist': gist, 'people': people, 'solo': bool(summary) and not people,
        'short': mins < SHORT_MIN and len(txt) < 1500,
        'digested': bool(summary), 'wispr_link': w.get('link') or _wispr_link(meta.get('share_link')),
        'wispr_id': str(meta.get('wispr_id') or ''),
        'suggested': suggestions(meta, cast(list[str], w.get('steps') or [])),
    }


def _wispr_link(v: object) -> str:
    """A Wispr share link only when it is one (it becomes a link and a search key)."""
    return v if isinstance(v, str) and WISPR_LINK.fullmatch(v) else ''


def _name_of(base: str) -> str:
    """A readable name from the file name ("interview_2026-12-09_09-55-13" -> "Interview"), '' for a bare date."""
    words = re.sub(r'_?\d{4}-\d{2}-\d{2}.*$', '', base).replace('-', ' ').replace('_', ' ').strip()
    return '' if fold(words) in ('', 'wispr', 'note') else words[:1].upper() + words[1:]


def read_folder(root: str) -> list[dict[str, Any]]:
    out = pathlib.Path(root) / 'output-scribe'
    bases = sorted({p.name[:-4] for p in out.glob('*.txt')})
    recs: list[dict[str, Any]] = []
    for b in bases:
        try:
            recs.append(read_recording(out, b))
        except Exception:  # one odd file must not take the page down
            log.exception('meetings: skipped %s', b)
    return recs


# ------------------------------------------------------------ talked through: the corpus

def phrase(text: str) -> str:
    """An FTS5 phrase for this text (its words only), or '' when it is too short to mean this recording."""
    words = fold(text).split()
    return '"' + ' '.join(words) + '"' if len(words) >= 3 and len(''.join(words)) >= 14 else ''


def talked(db: str, recs: list[dict[str, Any]], marks: tuple[str, ...]) -> dict[str, list[dict[str, Any]]]:
    """base -> the driven sessions that name it, newest first. Empty when there is no corpus."""
    if not os.path.exists(db):
        return {}
    try:
        con = sqlite3.connect(pathlib.Path(db).resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
    except sqlite3.Error:
        return {}
    try:
        return _talked(con, recs, marks)
    except sqlite3.Error:
        log.exception('meetings: the corpus could not be read: %s', db)
        return {}
    finally:
        con.close()


HITS = ("SELECT i.thread_id, min(i.ts) FROM items_fts f JOIN items i ON i.rowid = f.rowid "
        "WHERE items_fts MATCH ? AND i.source = ? AND i.kind IN ('session', 'session-harness') GROUP BY i.thread_id")
TYPED = ("SELECT CASE WHEN kind = 'session' THEN substr(text, 1, 400) ELSE text END, ts FROM items WHERE thread_id = ? "
         "AND source = ? AND (kind = 'session' OR (kind = 'session-harness' AND text LIKE '<system-reminder>%')) "
         "AND sender = 'user' ORDER BY ts LIMIT 60")


def _talked(con: sqlite3.Connection, recs: list[dict[str, Any]], marks: tuple[str, ...]) -> dict[str, list[dict[str, Any]]]:
    hits: dict[str, dict[str, str]] = {}  # base -> thread -> last ts
    for r in recs:  # short ones too: a session naming them is more likely a listing
        keys = [k for k in (phrase(r['title']), phrase(r['base']),
                            r['wispr_link'].rsplit('/', 1)[-1] if r['wispr_link'] else '') if k]
        if not keys:
            continue
        q = ' OR '.join(f'text:{k}' if k.startswith('"') else f'text:"{k}"' for k in keys)
        try:
            found = con.execute(HITS, (q, SOURCE)).fetchall()
        except sqlite3.Error:
            log.warning('meetings: search failed for %s', r['base'])
            continue
        for tid, ts in found:
            hits.setdefault(r['base'], {})[tid] = ts
    per_thread: dict[str, int] = {}
    for ts in hits.values():
        for tid in ts:
            per_thread[tid] = per_thread.get(tid, 0) + 1
    info: dict[str, dict[str, Any] | None] = {}
    out: dict[str, list[dict[str, Any]]] = {}
    short = {r['base'] for r in recs if r['short']}
    for base, ts in hits.items():
        if base in short:
            continue
        for tid, at in sorted(ts.items(), key=lambda x: x[1], reverse=True):
            if per_thread[tid] >= LISTING:
                continue
            if tid not in info:
                info[tid] = _session(con, tid, marks)
            s = info[tid]
            if s and week.epoch(at) - s['start'] <= OPENING_SEC:
                out.setdefault(base, []).append({'id': s['id'], 'line': s['line'], 'at': at})
    return out


def _session(con: sqlite3.Connection, tid: str, marks: tuple[str, ...]) -> dict[str, Any] | None:
    """The session as a link when he drove it (2+ typed messages, not opened by a job), else None."""
    rows = [(str(t), str(ts)) for (t, ts) in con.execute(TYPED, (tid, SOURCE))]
    typed = [week.clean(t) for t, _ in rows if week.is_typed(t)]
    if len(typed) < 2 or (rows and week.is_automation(rows[0][0], marks)):
        return None
    first = re.sub(r'<[^>]+>', ' ', typed[0])
    return {'id': tid, 'line': ' '.join(first.split())[:140], 'start': week.epoch(rows[0][1])}


# ------------------------------------------------------------ the page

class Meetings:
    def __init__(self, store: Any, tasks: Any = None, corpus_db: str | None = None, root: str | None = None) -> None:
        self.store, self.tasks = store, tasks
        self.db: str = corpus_db or cast(str, settings.corpus_db())
        self.root = root
        self.lock = threading.Lock()
        self.cache: tuple[float, list[dict[str, Any]], dict[str, list[dict[str, Any]]]] | None = None
        with store.connect() as con:
            con.executescript(SCHEMA)

    def where(self) -> str | None:
        return self.root or folder()

    def marks(self) -> dict[str, str]:
        with self.store.connect() as con:
            return {str(r['base']): str(r['state']) for r in con.execute('SELECT base, state FROM meeting_marks')}

    def mark(self, base: str, state: str) -> dict[str, Any]:
        if not base or len(base) > 200:
            raise ValueError('base')
        with self.store.connect() as con:
            if state in MARKS:
                con.execute('INSERT OR REPLACE INTO meeting_marks (base, state, at) VALUES (?, ?, ?)',
                            (base, state, time.time()))
            elif state == 'open':
                con.execute('DELETE FROM meeting_marks WHERE base = ?', (base,))
            else:
                raise ValueError('state: done, skip or open')
        return {'base': base, 'state': state}

    def recordings(self) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
        """The files and the sessions that name them, at most a minute old (the corpus search is the slow part)."""
        with self.lock:
            now = time.time()
            if self.cache and now - self.cache[0] < CACHE_SEC:
                return self.cache[1], self.cache[2]
            root = self.where()
            recs = read_folder(root) if root else []
            sessions = talked(self.db, recs, week.markers())
            self.cache = (now, recs, sessions)
            return recs, sessions

    def linked_tasks(self, bases: list[str]) -> dict[str, list[dict[str, Any]]]:
        if not self.tasks:
            return {}
        out: dict[str, list[dict[str, Any]]] = {}
        with self.store.connect() as con:  # every task, however old: no cap, no annotate
            rows = [dict(r) for r in con.execute("SELECT id, title, status, body FROM tasks WHERE body LIKE '%output-scribe/%'")]
        for t in rows:
            body = str(t.get('body') or '')
            if 'output-scribe/' not in body:
                continue
            for b in bases:
                if f'output-scribe/{b}.' in body:
                    out.setdefault(b, []).append({'id': t['id'], 'title': t['title'], 'status': t['status'],
                                                  'suggestion': _suggestion_of(body)})
        return out

    def view(self) -> dict[str, Any]:
        recs, sessions = self.recordings()
        tasks = self.linked_tasks([r['base'] for r in recs])
        marks = self.marks()
        items: list[dict[str, Any]] = []
        for r in recs:
            ts = tasks.get(r['base'], [])
            ss = sessions.get(r['base'], [])
            made = {fold(t['suggestion'])[:60] for t in ts if t['suggestion']}
            mark = marks.get(r['base'])
            state = mark or ('worked' if ts or ss else 'new')
            items.append({**r, 'tasks': ts, 'sessions': ss[:4], 'mark': mark, 'state': state,
                          'suggested': [{'text': s, 'made': fold(s)[:60] in made} for s in r['suggested']]})
        items.sort(key=lambda x: x['at'], reverse=True)
        return {'meetings': items, 'folder': bool(self.where()), 'corpus': os.path.exists(self.db),
                'owner': settings.OWNER_NAME}

    def make_task(self, base: str, text: str, project: str | None = None) -> dict[str, Any]:
        """One suggestion as a task, its body naming the transcript, so the page links it back."""
        text = ' '.join((text or '').split())[:SUGGEST_LEN]  # a long digest follow-up still files, cut, not a 400
        if not self.tasks or not text:
            raise ValueError('text')
        rec = next((r for r in self.recordings()[0] if r['base'] == base), None)
        if rec is None:
            raise ValueError('base: no such recording')
        title = text if len(text) <= 70 else text[:69].rsplit(' ', 1)[0] + '…'
        name = rec['title'] or base
        body = '\n'.join([
            '## Goal', f'{text}.', f'From the recording "{name}"' + (f' ({_day(rec["at"])}).' if rec['at'] else '.'), '',
            '## Done-test', f'- Done: {text}', '',
            '## Steps', f'1. 👤 {settings.OWNER_NAME}: {text}', '',
            '## Context', f'- Transcript: output-scribe/{base}.txt',
            *([f'- Wispr: {rec["wispr_link"]}'] if rec['wispr_link'] else []),
            f'- Suggestion: {text}',
        ])
        fields: dict[str, Any] = {'title': title, 'body': body, 'tags': ['meeting']}
        if project:
            fields['project'] = project
        return cast(dict[str, Any], self.tasks.create(fields))


def _day(at: float) -> str:
    try:
        return datetime.datetime.fromtimestamp(at, ZoneInfo(settings.TIMEZONE)).date().isoformat()
    except Exception:
        return datetime.datetime.fromtimestamp(at, datetime.UTC).date().isoformat()


def _suggestion_of(body: str) -> str:
    m = re.search(r'^- Suggestion: (.+)$', body, re.M) or re.search(r'^Úkol: (.+?)\. Z hovoru', body, re.M)
    return m.group(1).strip() if m else ''
