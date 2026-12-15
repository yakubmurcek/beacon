#!/usr/bin/env python3
# pyright: strict
"""Two of the checks main's ruleset requires on every PR, run by GitHub (.github/workflows/pr-gates.yml) from main's
copy of this file and of .github/merge-rules.json, never the PR's own, so a change can't loosen the rules that gate it.

  python3 scripts/pr_gates.py window --sha SHA   # the `merge-window` status on one head
  python3 scripts/pr_gates.py window --all       # on every open, ready PR (the workflow's schedule, at 9:00 and 21:00)
  python3 scripts/pr_gates.py owner --pr N [--pushed]   # exit 1 while the PR needs the owner's label

merge-window: green only inside the hours of the rules file (the owner's call 2026-12-15: merges happen while someone
is around), else pending; GitHub's auto-merge waits for it, so a PR finished at night merges in the morning.
owner-ok: a PR that touches an owner path (auth and secrets, CI and the merge rules, the checks, the database shape),
adds or removes a line the rules name outside tests (a data delete, a key, a schema change), or carries a
Quality-exception / Fail-first-exception line waits for the owner's label; a new push takes the label
off again, so the OK covers the head he saw. Everything else merges on green checks alone.

GitHub calls go through `gh` with the job's token (GH_TOKEN, GITHUB_REPOSITORY), as the workflow sets them.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES = os.path.join(ROOT, '.github', 'merge-rules.json')
WINDOW = 'merge-window'  # the status context the ruleset requires

Gh = Callable[[list[str]], str]


def rules(path: str = RULES) -> dict[str, Any]:
    with open(path, encoding='utf-8') as f:
        got: Any = json.load(f)
    if not isinstance(got, dict):
        raise ValueError(f'{path}: not an object')
    return dict(got)


def window_open(now: datetime, r: dict[str, Any]) -> bool:
    """Inside [lo, hi) local hours of the rules' time zone, any day of the week."""
    w: dict[str, Any] = r['merge_window']
    lo, hi = int(w['hours'][0]), int(w['hours'][1])
    return lo <= now.astimezone(ZoneInfo(str(w['timezone']))).hour < hi


def window_words(now: datetime, r: dict[str, Any]) -> tuple[str, str]:
    """(state, description) of the merge-window status right now."""
    lo, hi = r['merge_window']['hours']
    if window_open(now, r):
        return 'success', f'Merge hours: open until {hi}:00'
    return 'pending', f'Outside merge hours: merges from {lo}:00'


TESTS = re.compile(r'(^|/)tests?/|(^|/)test_[^/]*\.py$|\.test\.[jt]sx?$')


def owner_reasons(files: Iterable[dict[str, Any]], messages: Iterable[str], r: dict[str, Any]) -> list[str]:
    """Why this PR needs the owner's OK ([] = it doesn't): the owner paths it touches (old or new name), outside tests
    an added or removed line the rules name, and the exception lines its commits carry. `files` are GitHub's PR
    file entries (filename, previous_filename, patch)."""
    files = list(files)
    paths = [re.compile(p, re.I) for p in r['owner_paths']]
    names = sorted({str(f[k]) for f in files for k in ('filename', 'previous_filename') if f.get(k)})
    why = [f'touches {n}' for n in names if any(p.search(n) for p in paths)]
    for key, sign, verb in (('owner_added_lines', '+', 'adds'), ('owner_removed_lines', '-', 'removes')):
        for pat in r.get(key, []):
            rx = re.compile(pat, re.I)
            for f in files:
                if TESTS.search(str(f['filename'])):
                    continue  # a test's temp folder or fake token is no live data or key
                hit = next((x for x in str(f.get('patch') or '').splitlines()
                            if x.startswith(sign) and not x.startswith(sign * 3) and rx.search(x)), None)
                if hit:
                    why.append(f"{verb} {hit[1:].strip()[:60]!r} in {f['filename']}")
    lines = [re.compile(p, re.M) for p in r['owner_commit_lines']]
    for m in messages:
        why += [f'a commit says {x.group(0)}' for p in lines for x in [p.search(m)] if x]
    return list(dict.fromkeys(why))


def gh(args: list[str]) -> str:
    return subprocess.run(['gh', *args], capture_output=True, text=True, timeout=120, check=True).stdout


def repo() -> str:
    return os.environ['GITHUB_REPOSITORY']


def post_window(sha: str, now: datetime, r: dict[str, Any], run: Gh = gh) -> str:
    state, words = window_words(now, r)
    run(['api', '-X', 'POST', f'repos/{repo()}/statuses/{sha}', '-f', f'state={state}', '-f', f'context={WINDOW}',
         '-f', f'description={words}'])
    return state


def open_heads(run: Gh = gh) -> list[str]:
    """The head of every open, ready (not draft) PR into the default branch."""
    pulls: Any = json.loads(run(['api', '--paginate', '--slurp', f'repos/{repo()}/pulls?state=open&per_page=100']))
    flat: list[Any] = [p for page in pulls for p in page]
    return [str(p['head']['sha']) for p in flat if not p.get('draft')]


def pr_facts(n: int, run: Gh = gh) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """(file entries, commit messages, labels) of PR n."""
    pages: Any = json.loads(run(['api', '--paginate', '--slurp', f'repos/{repo()}/pulls/{n}/files?per_page=100']))
    names: list[dict[str, Any]] = [dict(f) for page in pages for f in page]
    commits: Any = json.loads(run(['api', '--paginate', '--slurp', f'repos/{repo()}/pulls/{n}/commits?per_page=100']))
    messages = [str(c['commit']['message']) for page in commits for c in page]
    pr: Any = json.loads(run(['api', f'repos/{repo()}/pulls/{n}']))
    return names, messages, [str(x['name']) for x in pr.get('labels') or []]


def owner_check(n: int, pushed: bool, r: dict[str, Any], run: Gh = gh) -> tuple[bool, str]:
    """(passes, why) for PR n. A push takes the owner's label off a PR that needs it: his OK covered the old head."""
    files, messages, labels = pr_facts(n, run)
    why = owner_reasons(files, messages, r)
    if not why:
        return True, 'no owner path: green checks are enough'
    label = str(r['owner_label'])
    if label in labels and pushed:
        run(['api', '-X', 'DELETE', f'repos/{repo()}/issues/{n}/labels/{label}'])
        labels.remove(label)
    if label in labels:
        return True, f"the owner's {label} label is on it ({'; '.join(why)})"
    return False, f"needs the owner's {label} label: {'; '.join(why)}"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split('\n\n', 1)[0])
    sub = p.add_subparsers(dest='cmd', required=True)
    w = sub.add_parser('window')
    w.add_argument('--sha')
    w.add_argument('--all', action='store_true')
    o = sub.add_parser('owner')
    o.add_argument('--pr', type=int, required=True)
    o.add_argument('--pushed', action='store_true', help='this run follows a push to the PR')
    a = p.parse_args(argv)
    r = rules()
    if a.cmd == 'window':
        if not (a.all or a.sha):
            p.error('window needs --sha or --all')
        now = datetime.now().astimezone()
        for sha in open_heads() if a.all else [a.sha]:
            print(f'{sha[:12]}: {post_window(sha, now, r)}')
        return 0
    ok, why = owner_check(a.pr, a.pushed, r)
    print(why)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
