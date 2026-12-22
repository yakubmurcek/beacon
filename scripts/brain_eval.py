#!/usr/bin/env python3
# pyright: strict
"""Does the brain find the right note? Scores real questions against the note that should answer each.

    scripts/brain_eval.py                      the Knowledge page's own note search (hub/knowledge.py)
    scripts/brain_eval.py --gbrain "gbrain"    the gbrain CLI's word search (no key, so nothing is paid);
                                               any command prefix works: "ssh box /path/to/gbrain"
    scripts/brain_eval.py --set held           only the questions kept aside while tuning
    scripts/brain_eval.py -v                   each question with the place its note came in

The questions live outside this repo, because they name the owner's own notes: ~/.config/beacon/brain-questions.tsv
(or --questions FILE), one per line: set, language, question, accepted note paths separated by spaces.
hit@1 = the right note came first, hit@5 = it is among the first five. No model runs and nothing is written.
"""
import argparse
import json
import os
import shlex
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'hub'))
QUESTIONS = os.path.expanduser('~/.config/beacon/brain-questions.tsv')
DEPTH = 10


@dataclass
class Case:
    group: str
    lang: str
    question: str
    notes: list[str]


def read_cases(path: str) -> list[Case]:
    out: list[Case] = []
    with open(path, encoding='utf-8') as f:
        for n, line in enumerate(f, 1):
            if not line.strip() or line.startswith('#'):
                continue
            parts = line.rstrip('\n').split('\t')
            if len(parts) != 4 or not parts[3].split():
                raise ValueError(f'{path}:{n}: want set, language, question, notes (tab separated)')
            out.append(Case(parts[0], parts[1], parts[2], parts[3].split()))
    return out


def place(found: list[str], wanted: list[str]) -> int | None:
    """1 for the first result, None when no accepted note is in the list."""
    return next((i for i, p in enumerate(found, 1) if p in wanted), None)


def score(places: list[int | None]) -> dict[str, float]:
    n = len(places) or 1
    return {'questions': len(places), 'hit1': sum(p == 1 for p in places) / n,
            'hit5': sum(p is not None and p <= 5 for p in places) / n}


def page_search() -> Callable[[str], list[str]]:
    import knowledge
    k = cast(Any, knowledge.Knowledge())
    return lambda q: [str(x['path']) for x in k.brain_search(q, DEPTH)]


def gbrain_search(command: str) -> Callable[[str], list[str]]:
    env = {k: v for k, v in os.environ.items() if k != 'OPENAI_API_KEY'}

    def run(q: str) -> list[str]:
        args = ['search', q, '--json', '--limit', str(DEPTH), '--snippet-chars', '40']
        cmd = shlex.split(command)
        cmd += [shlex.quote(a) for a in args] if cmd[0] == 'ssh' else args  # ssh hands one line to a shell
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60, env=env, check=True).stdout
        rows = cast(list[dict[str, Any]], json.loads(out[out.find('['):] or '[]'))
        return [str(r.get('slug')) + '.md' for r in rows]
    return run


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=(__doc__ or '').splitlines()[0])
    p.add_argument('--questions', default=QUESTIONS)
    p.add_argument('--gbrain', help='score this gbrain command instead of the page')
    p.add_argument('--set', dest='group', help='only this set of questions')
    p.add_argument('-v', action='store_true', dest='verbose')
    a = p.parse_args(argv)
    try:
        cases = [c for c in read_cases(a.questions) if a.group in (None, c.group)]
    except (OSError, ValueError) as e:
        print(f'no questions to ask: {e}', file=sys.stderr)
        return 2
    search = gbrain_search(a.gbrain) if a.gbrain else page_search()
    places = [place(search(c.question), c.notes) for c in cases]
    if a.verbose:
        for c, at in zip(cases, places, strict=True):
            print(f'{at or "-":>3}  {c.group:5} {c.lang}  {c.question}')
    for name in dict.fromkeys(['all', *(c.group for c in cases), *(c.lang for c in cases)]):
        s = score([at for c, at in zip(cases, places, strict=True) if name in ('all', c.group, c.lang)])
        print(f"{name:5} {s['questions']:3.0f} questions   first {s['hit1']:4.0%}   top five {s['hit5']:4.0%}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
