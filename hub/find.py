# pyright: strict
"""The search behind ⌘K (web/hub.js): one query, the best few tasks, decisions and notes, ranked.

Pages and commands are matched in the browser (the palette has them already); this answers what only the hub
knows. Each hit is {kind, id, title, sub, project, status, href}: a title match beats a match deeper in the text,
open beats closed, newer beats older. Knowledge notes come only when the caller may read Knowledge at all.
"""
import contextlib
import re
from typing import Any, Protocol
from urllib.parse import quote

try:
    from .store import fold as _fold
except ImportError:
    from store import fold as _fold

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
