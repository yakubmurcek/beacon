#!/usr/bin/env python3
# pyright: strict
"""Fail-first: a change that touches code and tests must bring tests that fail on the old code.

A test that passes before the change as well as after it proves nothing about the change (research 2026-12-12:
fail-before-fix; Thoughtworks Radar on mutation testing for AI-written tests). For each changed test file
(`tests/test_*.py`), run the way CI runs the suite (`unittest discover -s tests -p <file>`):
- on this checkout it must pass and run at least one test (the setup works);
- on the merge base with only the change's files under `tests/` laid over it, it must not pass.
Runs in CI as part of `scripts/check` (a sandbox with no keys), never on a home box.

A change that may not bring a failing test (a pure refactor that edits a test, a test for behaviour that already
works) says so in a commit line `Fail-first-exception: <why>`; the merge gate then leaves it to a person.

Usage: scripts/fail_first.py <base-ref>
"""
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST_FILE = re.compile(r'^tests/test_[^/]*\.py$')
CODE = re.compile(r'^(hub|client|collector|scripts)/|\.py$')
RAN = re.compile(r'^Ran (\d+) tests? in ', re.M)
TIMEOUT = 600


def git(*args: str, cwd: str = ROOT) -> str:
    return subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def run_file(where: str, name: str) -> tuple[int, int]:
    """(exit code, tests run) of one test file, discovered the way CI runs the suite."""
    try:
        r = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-p', name], cwd=where,
                           capture_output=True, text=True, errors='replace', timeout=TIMEOUT, check=False)
    except subprocess.TimeoutExpired:
        return -1, 0
    ran = RAN.search(r.stderr)
    return r.returncode, int(ran.group(1)) if ran else 0


def changed(base: str) -> list[tuple[str, str]]:
    """(status, path) of every file the change touches, against the merge base, renames as their new path."""
    out = git('diff', '--name-status', '--find-renames', f'{base}...HEAD')
    rows: list[tuple[str, str]] = []
    for line in out.splitlines():
        parts = line.split('\t')
        rows.append((parts[0][0], parts[-1]))
    return rows


def exempt(base: str) -> bool:
    return bool(re.search(r'^Fail-first-exception: \S', git('log', '--format=%B', f'{base}..HEAD'), re.M))


def problems(base: str) -> list[str]:
    rows = [(s, p) for s, p in changed(base) if s != 'D']
    tests = [p for _, p in rows if TEST_FILE.match(p)]
    code = [p for _, p in rows if CODE.search(p) and not p.startswith('tests/')]
    if not (tests and code):
        print(f'fail-first: nothing to check ({len(code)} code files, {len(tests)} test files changed)')
        return []
    bad: list[str] = []
    for t in tests:
        rc, ran = run_file(ROOT, os.path.basename(t))
        if rc != 0 or ran == 0:
            bad.append(f'{t} does not pass on this change ({ran} tests ran, exit {rc})')
    if bad:
        return bad
    mb, head = git('merge-base', base, 'HEAD'), git('rev-parse', 'HEAD')
    with tempfile.TemporaryDirectory(prefix='fail-first-') as tmp:
        old = os.path.join(tmp, 'old')
        git('worktree', 'add', '--quiet', '--detach', old, mb)
        try:
            git('checkout', head, '--', *[p for _, p in rows if p.startswith('tests/')], cwd=old)
            for t in tests:
                rc, ran = run_file(old, os.path.basename(t))
                if rc == 0 and ran > 0:
                    bad.append(f'{t} passes on the old code too: it does not test this change')
        finally:
            git('worktree', 'remove', '--force', old)
    return bad


def main() -> int:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    base = sys.argv[1]
    if exempt(base):
        print('fail-first: skipped by a Fail-first-exception: commit line (the merge gate leaves it to a person)')
        return 0
    bad = problems(base)
    for b in bad:
        print(f'fail-first: {b}')
    if bad:
        print('Write a test that fails without the change, or add a commit line "Fail-first-exception: <why>".')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
