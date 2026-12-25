# pyright: strict
"""The search behind ⌘K (web/hub.js): one query, the best few tasks, decisions and notes, ranked.

Pages and commands are matched in the browser (the palette has them already); this answers what only the hub
knows. Each hit is {kind, id, title, sub, project, status, href}: a title match beats a match deeper in the text,
open beats closed, newer beats older. Knowledge notes come only when the caller may read Knowledge at all.
"""
import contextlib
import logging
import re
import unicodedata
from collections.abc import Callable
from typing import Any, Protocol, cast
from urllib.parse import quote

from settings import local

try:
    from .store import fold as _fold
except ImportError:
    from store import fold as _fold

log = logging.getLogger('beacon.find')

PER_KIND = 6
SCAN = 400  # rows a kind is read from before ranking: enough for any real query, cheap on SQLite
Row = dict[str, Any]


def fold(text: str | None) -> str:
    return _fold(text) or ''

Hit = dict[str, Any]


class TaskStore(Protocol):
    def list(self, status: str, *, q: str | None = ..., limit: int = ...) -> list[Row]: ...

    def get(self, tid: int) -> Row | None: ...


class QuestionStore(Protocol):
    def list(self, status: str, *, q: str | None = ..., limit: int = ...) -> list[Row]: ...


class NoteStore(Protocol):
    def notes(self) -> list[Row]: ...


def score(needle: str, title: str, text: str, open_: bool, updated: float | None) -> float | None:
    """Higher is better; None: no match. Title start > word start in title > title > body only."""
    t = fold(title)
    if t.startswith(needle):
        s = 400
    elif re.search(r'(?:^|[^0-9a-z])' + re.escape(needle), t):
        s = 300
    elif needle in t:
        s = 200
    elif needle in fold(text):
        s = 100
    else:
        return None
    return s + (50 if open_ else 0) + min(float(updated or 0), 4e9) / 1e10  # recency breaks ties only


def snippet(text: str | None, needle: str, width: int = 90) -> str:
    """The line around the match in the body, short; else the body's first line."""
    flat = ' '.join(re.sub(r'[#*`>|]+|\[([^\]]*)\]\([^)]*\)', lambda m: m.group(1) or ' ', text or '').split())
    i = fold(flat).find(needle)
    if i < 0:
        return flat[:width]
    start = max(0, i - width // 3)
    return ('…' if start else '') + flat[start:start + width].strip() + ('…' if start + width < len(flat) else '')


def ranked(hits: list[tuple[float, Hit]]) -> list[Hit]:
    return [h for _, h in sorted(hits, key=lambda x: -x[0])][:PER_KIND]


def task_number(q: str) -> int | None:
    """A query that is a task's number (an agent's message names one), else None."""
    return int(q) if q.isascii() and q.isdigit() and len(q) < 10 else None


def tasks(store: TaskStore, q: str, needle: str) -> list[Hit]:
    hits: list[tuple[float, Hit]] = []
    want = task_number(q)
    rows = store.list('all', q=q, limit=SCAN)
    one = store.get(want) if want is not None else None
    if one:  # that task first, however old; titles with the number still follow
        rows = [one, *(t for t in rows if t['id'] != want)]
    for t in rows:
        open_ = t['status'] not in ('done', 'dropped')
        s = 1000.0 if t['id'] == want else score(needle, t['title'], t['body'], open_, t.get('updated_at'))
        if s is None:
            continue
        in_title = needle in fold(t['title'])
        hits.append((s, {'kind': 'task', 'id': t['id'], 'title': t['title'], 'project': t.get('project') or '',
                         'status': t['status'], 'sub': '' if in_title else snippet(t['body'], needle),
                         'href': f"/tasks#/task/{t['id']}"}))
    return ranked(hits)


def decisions(questions: QuestionStore, q: str, needle: str) -> list[Hit]:
    hits: list[tuple[float, Hit]] = []
    for x in questions.list('all', q=q, limit=SCAN):
        open_ = x['status'] == 'open'
        s = score(needle, x['question'], '\n'.join((x.get('context') or '', x.get('answer') or '')),
                  open_, x.get('answered_at') or x.get('created_at'))
        if s is None:
            continue
        sub = x.get('answer') or ('' if needle in fold(x['question']) else snippet(x.get('context'), needle))
        hits.append((s, {'kind': 'decision', 'id': x['id'], 'title': x['question'], 'project': x.get('project') or '',
                         'status': x['status'], 'sub': sub, 'href': f"/decisions#/q/{x['id']}"}))
    return ranked(hits)


def notes(knowledge: NoteStore, needle: str) -> list[Hit]:
    hits: list[tuple[float, Hit]] = []
    for n in knowledge.notes():
        s = score(needle, n.get('title') or '', n.get('blurb') or '', True, n.get('changed'))
        if s is None:
            continue
        hits.append((s, {'kind': 'note', 'id': n['path'], 'title': n.get('title') or n['path'], 'project': '',
                         'status': '', 'sub': n.get('section') or '', 'href': '/knowledge#/n/' + quote(n['path'], safe='')}))
    return ranked(hits)


def find(q: str, task_store: TaskStore, questions: QuestionStore, knowledge: NoteStore | None = None) -> dict[str, Any]:
    """{'q', 'groups': [{'kind', 'hits'}]}: only kinds with a hit, in a fixed order (tasks, decisions, notes)."""
    q = ' '.join(str(q or '').split())[:200]
    needle = fold(q)
    groups: list[dict[str, Any]] = []
    if needle:
        groups.append({'kind': 'task', 'hits': tasks(task_store, q, needle)})
        groups.append({'kind': 'decision', 'hits': decisions(questions, q, needle)})
        if knowledge is not None:
            with contextlib.suppress(OSError):  # no ai-brain on this box: no notes, the rest still answers
                groups.append({'kind': 'note', 'hits': notes(knowledge, needle)})
    return {'q': q, 'groups': [g for g in groups if g['hits']]}


# ---------------------------------------------------------------- the second brain (⌘K's constellation)

BRAIN_KINDS = ('note', 'research', 'voice', 'lead', 'decision', 'task', 'workflow', 'machine')
CLOSED_TASKS = 150  # done and dropped tasks the brain keeps: the newest, beside every open one
DECISIONS = 300
SUB = 90  # a row's second line, cut: the brain is read whole by the browser


def _cut(text: Any, width: int = SUB) -> str:
    flat = ' '.join(str(text or '').split())
    return flat if len(flat) <= width else flat[:width - 1].rstrip() + '…'


def _day(ts: Any) -> str:
    try:
        return local(float(ts)).strftime('%-d %b')
    except (TypeError, ValueError, OverflowError, OSError):
        return ''


def _rows(v: Any) -> list[Row]:
    """A list of rows from another service's view (its own shape is untyped JSON)."""
    return cast('list[Row]', v or [])


def lead_id(project: str, name: str, town: str = '') -> str:
    """The lead's key in /outreach#leads?l=…, folded exactly as web/outreach.js leadId does (empty parts left out, lower
    case, NFD, the combining accents U+0300-U+036F dropped, any other non-alphanumeric run a dash)."""
    text = unicodedata.normalize('NFD', '-'.join(filter(None, (project, name, town))).lower())
    return re.sub(r'[^a-z0-9]+', '-', re.sub('[\u0300-\u036f]', '', text))


def _tasks(store: TaskStore) -> list[list[str]]:
    rows = store.list('todo,doing', limit=2000) + store.list('done,dropped', limit=CLOSED_TASKS)
    return [['task', t['title'], t['status'], f"/tasks#/task/{t['id']}", t.get('project') or ''] for t in rows]


def _decisions(questions: QuestionStore) -> list[list[str]]:
    return [['decision', x['question'], 'waiting on you' if x['status'] == 'open' else _cut(x.get('answer') or x['status']),
             f"/decisions#/q/{x['id']}", x.get('project') or ''] for x in questions.list('all', limit=DECISIONS)]


def _notes(knowledge: Any) -> list[list[str]]:
    return [['note', n.get('title') or n['path'], _cut(n.get('blurb') or n.get('section')),
             '/knowledge#/n/' + quote(n['path'], safe=''), ''] for n in knowledge.notes()]


def _calls(knowledge: Any) -> list[list[str]]:
    out: list[list[str]] = []
    for c in knowledge.calls():
        sub = ' · '.join(x for x in (_day(c.get('start')), f"{c.get('minutes') or 1} min") if x)
        out.append(['voice', c.get('title') or 'Call', sub, '/knowledge#/call/' + quote(str(c['id']), safe=''), ''])
    return out


def _outreach(outreach: Any) -> list[list[str]]:
    view: Row = outreach.leads_view()
    out: list[list[str]] = []
    for r in _rows(view.get('research')):
        sub = ' · '.join(x for x in (r.get('kind'), r.get('date')) if x)
        href = r.get('link') or r.get('url') or '/outreach#research'
        out.append(['research', r.get('title') or 'Research', sub, href, r.get('project') or ''])
    for x in _rows(view.get('leads')):
        sub = ' · '.join(y for y in (x.get('town'), x.get('status')) if y)
        project, name = x.get('project') or '', x.get('name') or ''
        out.append(['lead', name or 'Lead', sub, '/outreach#leads?l=' + lead_id(project, name, x.get('town') or ''), project])
    return out


def _machines(machines: Any) -> list[list[str]]:
    out: list[list[str]] = []
    for m in _rows(machines.view().get('machines')):
        sub = ' · '.join(x for x in (m.get('role'), 'needs a look' if m.get('state') == 'bad' else '') if x)
        out.append(['machine', m['machine'], _cut(sub), '/machines#/m/' + quote(m['machine'], safe=''), ''])
    return out


def _workflows(features: dict[str, Any]) -> list[list[str]]:
    areas: dict[str, str] = {a['id']: a['label'] for a in _rows(features.get('areas'))}
    out: list[list[str]] = []
    for f in _rows(features.get('features')):
        what = _cut(f.get('what') or areas.get(str(f.get('area')), ''))
        out.append(['workflow', f['title'], what, '/beacon-map#' + quote(f['id'], safe=''), ''])
    return out


def brain(task_store: TaskStore, questions: QuestionStore, *, knowledge: Any = None, outreach: Any = None,
          machines: Any = None, features: Callable[[], dict[str, Any]] | None = None) -> dict[str, Any]:
    """Everything ⌘K draws as one constellation and searches as he types: {'kinds': {kind: count}, 'items':
    [[kind, title, sub, href, project]], 'missing': [kinds whose source is not on this box or failed]}.
    Notes and calls only when knowledge is given (the caller may read Knowledge). One failing source leaves only
    its own kind out."""
    sources: list[tuple[tuple[str, ...], Any]] = [
        (('task',), lambda: _tasks(task_store)),
        (('decision',), lambda: _decisions(questions)),
        (('note',), (lambda: _notes(knowledge)) if knowledge is not None else None),
        (('voice',), (lambda: _calls(knowledge)) if knowledge is not None else None),
        (('research', 'lead'), (lambda: _outreach(outreach)) if outreach is not None else None),
        (('machine',), (lambda: _machines(machines)) if machines is not None else None),
        (('workflow',), (lambda: _workflows(features())) if features is not None else None),
    ]
    items: list[list[str]] = []
    missing: list[str] = []
    for kinds, read in sources:
        if read is None:
            missing += kinds
            continue
        try:
            items += read()
        except Exception as e:  # a source that is down leaves its kind out, never the whole brain
            log.warning('brain %s: %s: %s', '/'.join(kinds), type(e).__name__, e)
            missing += kinds
    counts = {k: 0 for k in BRAIN_KINDS}
    for x in items:
        counts[x[0]] += 1
    return {'kinds': counts, 'items': items, 'missing': [k for k in BRAIN_KINDS if k in missing]}
