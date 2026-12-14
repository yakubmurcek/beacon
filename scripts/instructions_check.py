#!/usr/bin/env python3
# pyright: strict
"""Instructions that name a repo file that is gone: the drift check for what agents read.

Agents act on CLAUDE.md, the files under .claude/, the README and docs/reference.md; the deployment adds its owner's
notes and the sessions' memory notes, kept outside the repo. A file renamed or deleted in the code while a line
still names it sends every later session the wrong way (2026-12-14: the owner notes still named web/brand.css and
a header script removed weeks before). This reads every `backticked` word that starts with one of the repo's own
top-level folders or files and fails on one that no longer exists.

Usage: scripts/instructions_check.py [extra file or folder ...]
  Without arguments it reads the repo's own instruction files (tests/test_instructions.py runs it in every check).
  Extra paths (the owner notes, a memory folder) are read too; the nightly run passes the deployment's own.
Exit 1 and one line per stale mention when any is found.
"""
from __future__ import annotations

import os
import re
import sys
from collections.abc import Iterator

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OWN = ['CLAUDE.md', 'README.md', 'docs/reference.md', '.claude']
TICKED = re.compile(r'`([^`\n]+)`')
# a placeholder or a pattern, not a file: `<name>`, `*.md`, `{a,b}`, `$VAR`, `...`
VAGUE = re.compile(r'[<>*{}$…]|\.\.\.')
# not checked: build folders, and `docs`, which the notes also use for other repos' docs (clean-the-snow `docs/…`)
# the code's own folders: a mention under one is checked even after the whole folder is gone
KNOWN = {'hub', 'web', 'scripts', 'client', 'collector', 'tests', 'ts', '.agent', '.claude', '.githooks'}
TOP_SKIP = {'.git', 'node_modules', '.venv', '.tools', '__pycache__', 'docs'}


def tops() -> set[str]:
    """The repo's own top-level names (`hub`, `web`, `CLAUDE.md` …): a mention must start with one to be checked."""
    return (KNOWN | set(os.listdir(ROOT))) - TOP_SKIP


def candidates(text: str, top: set[str]) -> Iterator[tuple[int, str]]:
    """(line number, path) for each backticked word that names something inside the repo."""
    for no, line in enumerate(text.splitlines(), 1):
        for span in TICKED.findall(line):
            for word in span.split():
                path = word.strip('.,;:()[]"\'').split('#')[0]
                path = re.sub(r':\d+(-\d+)?$', '', path)  # `hub/x.py:12`, `hub/x.py:12-20`
                if not path or VAGUE.search(path) or '://' in path or path.startswith(('-', '~', '/')):
                    continue
                if path.split('/')[0] in top and ('/' in path or '.' in path):
                    yield no, path.rstrip('/')


def files(paths: list[str]) -> Iterator[str]:
    for p in paths:
        if os.path.isdir(p):
            for d, _, names in os.walk(p):
                yield from (os.path.join(d, n) for n in sorted(names) if n.endswith('.md'))
        elif os.path.isfile(p):
            yield p


def stale(paths: list[str]) -> list[str]:
    top: set[str] = tops()
    out: list[str] = []
    for f in files(paths):
        with open(f, encoding='utf-8', errors='replace') as fh:
            text = fh.read()
        for no, path in candidates(text, top):
            if not os.path.exists(os.path.join(ROOT, path)):
                out.append(f'{f}:{no}: names `{path}`, which is not in the repo')
    return out


def main(argv: list[str]) -> int:
    own = [os.path.join(ROOT, p) for p in OWN]
    found = stale(own + argv)
    for line in found:
        print(line)
    if found:
        print(f'\n{len(found)} stale mention(s): fix the line to name what is there now, or drop it.')
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
