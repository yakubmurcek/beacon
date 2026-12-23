# pyright: strict
"""Notes only (/notes-only): the second brain a stranger may look at while the owner types questions live.

It is an allowlist. A file outside the repo (settings `knowledge.show_list`) names every note that may show, and the
commit of the notes repo they were read at:

    commit 0123abc...                            the notes show exactly as they stood here, later edits don't
    hide: Some Client                            every line, bullet or table row with these words is left out
    knowledge/reference/agent-approval-gates.md
      topic: Agents                              the filter it sits under
      title: When an agent must stop and ask     its name on the page (else the note's own heading)
      about: How AI tools ask before they act    its one line on the page (else the note's first words)
      without: What this means for us            this heading and all under it is left out

This module can reach nothing else: it is given the list and the notes repo, never the corpus (mail, messages, calls,
chats) or the search over every note. A note that is not on the list has no way in, and a list that does not fit
(no commit, a note or a heading that is not there) shows less, never more.

What is left is cleaned once more: addresses, phone numbers, machine names and home folders go, a link to a note that
does not show becomes plain words.
"""
import logging
import math
import os
import re
import subprocess
import threading
from dataclasses import dataclass, field
from typing import Any

import notesearch

log = logging.getLogger('beacon.shownotes')

COMMIT = re.compile(r'[0-9a-f]{7,40}')
PATH = re.compile(r'knowledge/reference/(?:[\w-]+/)*[\w.-]+\.md')  # reference notes only: no decisions, no people
PHONE = re.compile(r'(?<![\w./-])(?:\+\d{1,3}[ -]?)?\d{3}[ -]\d{3}[ -]\d{3,4}(?![\w-])|(?<!\w)\+\d{9,13}\b')
ENOUGH = 0.7  # of a word's worth when one note alone has it: a question about none of the notes stays under
CLEAN: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r'[\w.+-]+@(?:[\w-]+\.)+[A-Za-z]{2,}\b'), '(address)'),
    (PHONE, '(number)'),
    (re.compile(r'\b\d{1,3}(?:\.\d{1,3}){3}\b'), '(address)'),
    (re.compile(r'(?:/root|/home/[\w.-]+|/Users/[\w.-]+|[A-Za-z]:\\+Users\\+[\w.-]+|/mnt/c/Users/[\w.-]+)(?=[\\/\s`)]|$)'), '~'),
    (re.compile(r'https?://[\w-]+(?::\d+)?(?=[/\s`)]|$)[^\s`)]*'), '(own server)'),  # a name without a dot: his network
    (re.compile(r'https?://[\w.-]+\.ts\.net[^\s`)]*'), '(own server)'),
    (re.compile(r'https?://claude\.ai/[^\s`)]*'), '(own page)'),
)


@dataclass
class Entry:
    path: str
    topic: str = 'Notes'
    title: str = ''
    about: str = ''
    without: list[str] = field(default_factory=list[str])


@dataclass
class ShowList:
    commit: str = ''
    hide: list[str] = field(default_factory=list[str])
    notes: list[Entry] = field(default_factory=list[Entry])


@dataclass
class Shown:
    id: str
    title: str
    topic: str
    changed: int
    blurb: str
    text: str
    path: str

    def card(self) -> dict[str, Any]:
        return {'id': self.id, 'title': self.title, 'topic': self.topic, 'changed': self.changed, 'blurb': self.blurb}


def read_list(text: str) -> ShowList:
    """The list file. A line it can't read is an error: a typo in `without:` or `hide:` must not show more."""
    out = ShowList()
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        key, _, value = line.partition(':')
        value = value.strip()
        if line.startswith('commit ') and COMMIT.fullmatch(line[7:].strip()):
            out.commit = line[7:].strip()
        elif PATH.fullmatch(line) and '..' not in line:
            out.notes.append(Entry(line))
        elif key == 'hide' and value:
            out.hide.append(notesearch.fold(value))
        elif key == 'topic' and value and out.notes:
            out.notes[-1].topic = value
        elif key == 'title' and value and out.notes:
            out.notes[-1].title = value
        elif key == 'about' and value and out.notes:
            out.notes[-1].about = value
        elif key == 'without' and value and out.notes:
            out.notes[-1].without.append(value)
        else:
            raise ValueError(f'the list of notes to show has a line it cannot read: {line[:60]}')
    if not out.commit:
        raise ValueError('the list of notes to show names no commit')
    return out


def without_sections(body: str, headings: list[str]) -> str:
    """The note without these sections. LookupError when one is not there: it was renamed, so what to drop is unknown."""
    out: list[str] = []
    left, level, code = list(headings), 0, False
    for line in body.splitlines():
        code ^= bool(notesearch.FENCE.match(line))
        m = None if code else notesearch.HEADING.match(line)
        if m and (not level or len(m.group(1)) <= level):
            level = 0
            name = m.group(2).rstrip()
            if name in headings:
                level = len(m.group(1))
                left = [h for h in left if h != name]
        if not level:
            out.append(line)
    if left:
        raise LookupError(f'no heading "{left[0]}"')
    return '\n'.join(out)


def clean(body: str, hide: list[str]) -> str:
    kept = [b for b in notesearch.blocks(body) if not any(w in notesearch.fold(b) for w in hide)]
    levels = [len(m.group(1)) if (m := notesearch.HEADING.match(b)) else 0 if b.strip() else -1 for b in kept]
    out: list[str] = []
    for i, b in enumerate(kept):  # a heading nothing is left under goes too
        after = next((x for x in levels[i + 1:] if x >= 0), 1)
        if not (levels[i] > 0 and 0 < after <= levels[i]):
            out.append(b)
    text = '\n'.join(out)
    text = re.sub(r'\[\[(?:[^\]|\n]*\|)?([^\]\n]*)\]\]', lambda m: m.group(1).split('/')[-1].replace('-', ' '), text)
    text = re.sub(r'\[([^\]\n]+)\]\((?!https?://)[^)\s]*\)', r'\1', text)  # a link to a file of his: its words
    for pattern, instead in CLEAN:
        text = pattern.sub(instead, text)
    return re.sub(r'\n{3,}', '\n\n', text).strip()


def frontless(text: str) -> str:
    return re.sub(r'\A---\n.*?\n---\n', '', text, count=1, flags=re.S)


def first_words(body: str) -> str:
    for b in notesearch.blocks(body):
        text = re.sub(r'\s+', ' ', notesearch.plain(b)).strip()
        if len(text) > 40 and not b.lstrip().startswith(('#', '|', '```', '>')):
            return text if len(text) <= 180 else text[:180].rsplit(' ', 1)[0] + '…'
    return ''


def near(found: list[tuple[float, str]], notes: int) -> list[str]:
    """The notes that answer. One shared common word is no answer, and on a shared screen a stray hit reads as a mistake."""
    best = max((worth for worth, _ in found), default=0)
    return [path for worth, path in found if worth >= max(ENOUGH * math.log(1 + notes), best * 0.4)]


class ShowNotes:
    """The notes on the list, as they stood at its commit."""

    def __init__(self, list_path: str, brain_dir: str) -> None:
        self.list_path = os.path.expanduser(list_path)
        self.brain = os.path.expanduser(brain_dir)
        self._lock = threading.Lock()
        self._built: tuple[int, dict[str, Shown], notesearch.Index] | None = None

    def _git(self, *args: str) -> str:
        r = subprocess.run(['git', '-C', self.brain, *args], check=False, capture_output=True, text=True, timeout=20)
        if r.returncode:
            raise LookupError(f'git {args[0]} failed')
        return r.stdout

    def _read(self, e: Entry, listed: ShowList) -> Shown | None:
        try:
            body = frontless(self._git('show', f'{listed.commit}:{e.path}'))
            changed = int(self._git('log', '-1', '--format=%ct', listed.commit, '--', e.path) or 0)
            body = clean(without_sections(body, e.without), listed.hide)
        except LookupError as err:
            log.warning('notes only: %s is left out: %s', e.path, err)
            return None
        m = re.match(r'#\s+(.+)\n?', body)
        title = e.title or (re.sub(r'[*`]', '', m.group(1)).strip() if m else '')
        text = body[m.end():].strip() if m else body
        if not title or not text:
            log.warning('notes only: %s is left out: nothing of it may show', e.path)
            return None
        name = e.path.rsplit('/', 1)[-1].removesuffix('.md')
        return Shown(name, title, e.topic, changed, e.about or first_words(text), text, e.path)

    def _notes(self) -> tuple[dict[str, Shown], notesearch.Index]:
        """Read once per version of the list; no list means no notes."""
        with self._lock:
            try:
                version = os.stat(self.list_path).st_mtime_ns
            except OSError:
                return {}, notesearch.Index([])
            if self._built and self._built[0] == version:
                return self._built[1], self._built[2]
            with open(self.list_path, encoding='utf-8') as f:
                listed = read_list(f.read())
            self._git('cat-file', '-e', listed.commit + '^{commit}')  # not pulled yet: an error now, tried again next time
            notes = {n.id: n for e in listed.notes if (n := self._read(e, listed))}
            index = notesearch.Index(notesearch.read(n.path, n.title, n.blurb, n.topic, n.text) for n in notes.values())
            self._built = (version, notes, index)
            return notes, index

    def overview(self) -> dict[str, Any]:
        notes, _ = self._notes()
        return {'notes': [n.card() for n in sorted(notes.values(), key=lambda n: -n.changed)],
                'words': sum(len(n.text.split()) for n in notes.values())}

    def search(self, q: str) -> dict[str, Any]:
        q = (q or '').strip()[:200]
        if not q:
            raise ValueError('empty search')
        notes, index = self._notes()
        by_path = {n.path: n for n in notes.values()}
        found = near(index.search(q, 8), len(notes))
        items = [{**by_path[p].card(), 'snippet': notesearch.answer(by_path[p].text, q)} for p in found]
        return {'q': q, 'marks': notesearch.marks(q), 'items': items}

    def note(self, note_id: str) -> dict[str, Any] | None:
        n = self._notes()[0].get(note_id)
        return {**n.card(), 'text': n.text} if n else None
