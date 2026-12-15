#!/usr/bin/env python3
# pyright: strict
"""Two of the checks main's ruleset requires on every PR, run by GitHub (.github/workflows/pr-gates.yml) from main's
copy of this file and of .github/merge-rules.json, never the PR's own, so a change can't loosen the rules that gate it.

  python3 scripts/pr_gates.py window --sha SHA   # the `merge-window` status on one head
  python3 scripts/pr_gates.py window --all       # on every open, ready PR (the workflow's hourly schedule)
  python3 scripts/pr_gates.py owner --pr N       # exit 1 while the PR needs the owner's label

merge-window: green only inside the hours of the rules file (the owner's call 2026-12-15: merges happen while someone
is around), else pending; GitHub's auto-merge waits for it, so a PR finished at night merges in the morning.
owner-ok: a PR that touches an owner path (auth and secrets, CI and the merge rules, the checks, the database shape),
adds or removes a line the rules name outside tests (a data delete, a key, a schema change), or carries a
Quality-exception / Fail-first-exception line waits for the owner's label; a label older than the PR's head is
taken off again, so the OK covers the head he saw. Everything else merges on green checks alone.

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
from typing import Any, cast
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
    return cast(dict[str, Any], got)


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


def pr_facts(n: int, run: Gh = gh) -> tuple[list[dict[str, Any]], list[str], list[str], str]:
    """(file entries, commit messages, labels, head sha) of PR n."""
    pages: Any = json.loads(run(['api', '--paginate', '--slurp', f'repos/{repo()}/pulls/{n}/files?per_page=100']))
    files: list[dict[str, Any]] = [f for page in pages for f in page]
    commits: Any = json.loads(run(['api', '--paginate', '--slurp', f'repos/{repo()}/pulls/{n}/commits?per_page=100']))
    messages = [str(c['commit']['message']) for page in commits for c in page]
    pr: Any = json.loads(run(['api', f'repos/{repo()}/pulls/{n}']))
    labels: list[Any] = pr.get('labels') or []
    return files, messages, [str(x['name']) for x in labels], str(pr['head']['sha'])


def label_is_stale(n: int, head: str, label: str, run: Gh = gh) -> bool:
    """True when the owner's label is older than the PR's head: his OK covered an earlier head. By event times, not by
    which event started this run (a push and a hand-off seconds apart start runs in any order). The head's time is its
    committer date, or the time it reached the PR when GitHub's timeline shows that (a force push)."""
    pages: Any = json.loads(run(['api', '--paginate', '--slurp', f'repos/{repo()}/issues/{n}/timeline?per_page=100']))
    events: list[Any] = [e for page in pages for e in page]
    labelled = [str(e['created_at']) for e in events if e.get('event') == 'labeled' and field(e, 'label', 'name') == label]
    if not labelled:
        return True
    pushed = [str(e['created_at']) for e in events if e.get('event') == 'head_ref_force_pushed']
    pushed += [field(e, 'committer', 'date') for e in events if e.get('event') == 'committed' and e.get('sha') == head]
    newest_push = max((p for p in pushed if p), default='')
    return stamp(max(labelled)) < stamp(newest_push) if newest_push else False


def field(event: Any, outer: str, inner: str) -> str:
    """event[outer][inner] as text, '' when either is missing."""
    part = cast(dict[str, Any], event.get(outer) or {})
    return str(part.get(inner) or '')


def stamp(iso: str) -> float:
    return datetime.fromisoformat(iso.replace('Z', '+00:00')).timestamp()


def owner_check(n: int, r: dict[str, Any], run: Gh = gh) -> tuple[bool, str]:
    """(passes, why) for PR n. A label older than the head is taken off: his OK covered the head he saw."""
    files, messages, labels, head = pr_facts(n, run)
    why = owner_reasons(files, messages, r)
    if not why:
        return True, 'no owner path: green checks are enough'
    label = str(r['owner_label'])
    if label in labels and label_is_stale(n, head, label, run):
        run(['api', '-X', 'DELETE', f'repos/{repo()}/issues/{n}/labels/{label}'])
        labels.remove(label)
    if label in labels:
        return True, f"the owner's {label} label is on it ({'; '.join(why)})"
    return False, f"needs the owner's {label} label: {'; '.join(why)}"


def window_all(now: datetime, r: dict[str, Any], run: Gh = gh) -> int:
    """The window's status on every open, ready PR; one PR's failed post never stops the rest. Returns the failures."""
    failed = 0
    for sha in open_heads(run):
        try:
            print(f'{sha[:12]}: {post_window(sha, now, r, run)}')
        except subprocess.CalledProcessError as e:
            failed += 1
            print(f'{sha[:12]}: not posted: {str(e.stderr or e)[:200]}', file=sys.stderr)
    return failed


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=(__doc__ or '').split('\n\n', 1)[0])
    sub = p.add_subparsers(dest='cmd', required=True)
    w = sub.add_parser('window')
    w.add_argument('--sha')
    w.add_argument('--all', action='store_true')
    o = sub.add_parser('owner')
    o.add_argument('--pr', type=int, required=True)
    a = p.parse_args(argv)
    r = rules()
    if a.cmd == 'window':
        if not (a.all or a.sha):
            p.error('window needs --sha or --all')
        now = datetime.now().astimezone()
        if a.all:
            return 1 if window_all(now, r) else 0
        print(f'{a.sha[:12]}: {post_window(a.sha, now, r)}')
        return 0
    ok, why = owner_check(a.pr, r)
    print(why)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
