"""Deployment settings: who owns this hub, which machines it watches, where its neighbour apps and data live.

Read once from a JSON file, the first that exists of:
  $BEACON_CONFIG                     an explicit path (tests point it at config.example.json)
  ~/.config/beacon/config.json       the machine's own copy, shared by every checkout and worktree on it
Each top-level section of that file replaces the same section of config.example.json (committed, generic),
so a deployment lists only what differs and a fresh clone runs on the example alone.
"""
import datetime
import json
import os
import re
import time
import zoneinfo
from collections.abc import Callable
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(ROOT, 'config.example.json')
LOCAL = os.path.expanduser('~/.config/beacon/config.json')


def path():
    """The settings file in use, or None when only the example applies."""
    explicit = os.environ.get('BEACON_CONFIG')
    if explicit:
        return explicit
    return LOCAL if os.path.isfile(LOCAL) else None


def load(file=None):
    with open(EXAMPLE, encoding='utf-8') as f:
        out = json.load(f)
    file = file or path()
    if file and os.path.abspath(file) != os.path.abspath(EXAMPLE):
        with open(file, encoding='utf-8') as f:
            out.update(json.load(f))
    out.pop('_about', None)
    return out


CONFIG = load()
OWNER = CONFIG['owner']
OWNER_ID = OWNER['id']          # the author name his own task notes and answers carry
OWNER_NAME = OWNER['name']      # how pages and prompts call him
HUB = CONFIG['hub']
MACHINES = CONFIG['machines']
APPS = CONFIG['apps']
PROJECT_NAMES = CONFIG['project_names']
# The hub's days and clock times: one IANA zone for every page, collector and report (USAGE_TZ overrides it).
TIMEZONE = os.environ.get('USAGE_TZ') or CONFIG['timezone']


def local(at: float | None = None) -> datetime.datetime:
    """That moment (or now) on the owner's clock. The server itself runs on UTC, so time.localtime, date.today and
    their kin show him the wrong hour or day: tests/test_local_time.py keeps them out of hub/."""
    return datetime.datetime.fromtimestamp(time.time() if at is None else at, zoneinfo.ZoneInfo(TIMEZONE))


def p(key):
    """A path from the `paths` section, with ~ expanded."""
    return os.path.expanduser(CONFIG['paths'][key])


GATE_CHECK = 'merge gate'  # the check only the merge gate's own GitHub App may report (client/gatekey.py)


def gate_app() -> tuple[int, str] | None:
    """(app number, path of its private key) from settings `agent.gate_app`; None when the gate has no app of its own."""
    app = (CONFIG.get('agent') or {}).get('gate_app')
    number, key = (app.get('id'), app.get('key')) if isinstance(app, dict) else (None, None)
    if not isinstance(number, int) or number <= 0 or not isinstance(key, str) or not key:
        return None
    return number, os.path.expanduser(key)


def merge_lists() -> tuple[list[str], list[str]]:
    """(his own repos, client repos) from settings `agent.merge_default`, lowercase names without the owner. Both empty
    when either list is missing or is no list of names: then nobody knows whose a repo is."""
    lists = (CONFIG.get('agent') or {}).get('merge_default')
    out: list[list[str]] = []
    for key in ('own', 'clients'):
        names = lists.get(key) if isinstance(lists, dict) else None
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            return [], []
        out.append([str(n).rsplit('/', 1)[-1].lower() for n in names])
    return out[0], out[1]


def whose_repo(name: str) -> str:
    """'own', 'client' or 'unsure': may the merge gate's built-in rule cover this repo? The client list wins, and a repo
    in neither list is unsure: not covered."""
    own, clients = merge_lists()
    name = name.rsplit('/', 1)[-1].lower()
    return 'client' if name in clients else 'own' if name in own else 'unsure'


# A CI job whose name says it runs tests, and a code file that is a test itself, not a fixture or a document: `x.test.ts`,
# `test_x.py`, `x_test.go`, `XTests.swift`.
TEST_JOB = re.compile(r'(?<![a-z])(e2e|smoke|pytest|vitest|tests?)(?![a-z])|'
                      r'(^|/ ?)(unit|check)( ?\(.*\))?$', re.I)
NOT_TESTS = re.compile(r'deploy|preview|release|publish|lint|format|scan|audit|secret|leak|title', re.I)
TEST_FILE = re.compile(r'((^|/)__tests__/[^/]+\.[cm]?[jt]sx?|(^|/)test_[^/]+\.py|_test\.(py|go|dart)|'
                       r'\.(test|spec)\.([cm]?[jt]sx?|vue|svelte|dart|php|lua|luau)|Tests?\.(swift|java|kt|cs))$')


def runs_tests(jobs: list[str], tree: Callable[[], Any]) -> bool:
    """Does one of these CI jobs run the repo's tests: it is named for them (or is the repo standard's one `check`), and
    the same commit has test files (`tree`: GitHub's file tree, read only when a name fits)? A name alone proves
    nothing, and one that also says deploy, lint or scan does not count ("deploy to test"). One answer for the merge
    gate's built-in rule (client/task-agent) and for the open PRs with no way to merge (hub/loose.py)."""
    if not any(TEST_JOB.search(job.strip()) and not NOT_TESTS.search(job) for job in jobs):
        return False
    return any(f.get('type') == 'blob' and TEST_FILE.search(str(f.get('path'))) for f in (tree() or {}).get('tree') or [])


def corpus_db():
    """The ai-corpus SQLite (read-only): CORPUS_DB, else settings `week.corpus_db`, else corpus.db in `paths.corpus`."""
    explicit = os.environ.get('CORPUS_DB') or (CONFIG.get('week') or {}).get('corpus_db')
    return os.path.expanduser(explicit) if explicit else os.path.join(p('corpus'), 'corpus.db')


def browser():
    """The part of the settings pages need, served as /config.js before any page script."""
    return {
        'owner': {'id': OWNER_ID, 'name': OWNER_NAME, 'names': OWNER.get('names') or [OWNER_NAME]},
        'hub': {'machine': HUB['machine'], 'https': HUB.get('https', ''), 'agent_home': HUB['agent_home']},
        'machines': list(MACHINES),
        'machine_icons': {k: v['icon'] for k, v in MACHINES.items() if v.get('icon')},
        'project_names': PROJECT_NAMES,
        'project_colors': {k: v for k, v in (CONFIG.get('project_colors') or {}).items() if not k.startswith('_')},
        'site_names': CONFIG.get('site_names', {}),
        'timezone': TIMEZONE,
        'game': (CONFIG.get('rank') or {}).get('game_name') or 'The game',
    }
