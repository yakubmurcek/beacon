#!/usr/bin/env python3
# pyright: strict
"""The one repo workflow standard (engineering-standards skill, "Repo workflow standard"), applied and checked.

  repo-standard apply OWNER/REPO --type web|ios|tool|roblox [--check-cmd CMD] [--deny REGEX ...] [--dry-run]
      GitHub side: squash only (PR title and body), head branch deleted; public repos also get secret push
      protection, approval for every outside contributor's workflow run, CodeQL default setup and the ruleset on
      main (no bypass, PR, required checks up to date, no deletion or force push). Repo side: a PR adding what main
      lacks (check, PR rules, gitleaks, Dependabot, `.agent/automerge.json`, README "How we ship").
      The ruleset requires only checks a workflow on main already runs: run it again once that PR is merged.
  repo-standard lock OWNER/REPO
      Main takes only what the merge gate opened: its ruleset also requires the check only the gate's own GitHub App
      can report (client/gatekey.py). Refused until that app has reported in the repo once. Taken off only by the
      owner in the browser (Settings > Rules); the gate alarms when that happens.
  repo-standard check OWNER/REPO | --all [--json] [--report TASK]
      Drift from the standard, one line each; exit 1 when any. A private repo is "unprotected" (rulesets need
      GitHub Pro). --all: the owner's own repos pushed in the last 14 days, minus `repo_standard.exempt`.
"""
import argparse
import datetime
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterable
from typing import Any, cast

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'hub'))
settings = importlib.import_module('settings')  # the deployment's settings (hub/settings.py)

TEMPLATES = os.path.join(ROOT, 'templates', 'repo-standard')
ACTIONS_APP = 15368  # GitHub Actions: a required check only this app may report (a fork can't fake it)
CHECK, TITLE, SIZE, LEAKS = 'check', 'PR title', 'PR size', 'gitleaks'
STANDARD_CHECKS = [CHECK, TITLE, SIZE, LEAKS]
RULESET = 'main: standard'
SLUG = re.compile(r'[A-Za-z0-9][\w.-]*/[\w.-]+')  # owner/repo, nothing a shell or a URL could read as more
STATE = os.path.expanduser('~/.local/state/repo-standard/drift.json')  # the nightly report's last run
ACTIVE_DAYS = 14  # --all: repos pushed in the last two weeks (the repos in use)
RECENT_PRS = 3  # a check counts as reported when GitHub Actions reported it on each of the last 3 PRs that ran any
CODEQL_WAIT = 180  # seconds apply waits for CodeQL default setup before its ruleset rule
BRANCH = 'repo-standard'
KINDS = ('web', 'ios', 'tool', 'roblox')
# Lockfiles and generated files: left out of the PR size (pr-rules.yml) and the only files a Dependabot patch touches.
LOCKFILES = (r'(^|/)(package-lock\.json|pnpm-lock\.yaml|yarn\.lock|bun\.lockb?|uv\.lock|poetry\.lock|Cargo\.lock|'
             r'Podfile\.lock|Package\.resolved|Gemfile\.lock|go\.sum)$|\.generated\.|(^|/)generated/')
# The spec's default deny list: CI, the gate, agent instructions, check configs, dependencies, data shape, auth,
# billing, secrets, AI prompts. A repo adds its own with --deny.
DEFAULT_DENY = [
    r'^\.github/', r'^\.agent/', r'^\.claude/', r'(^|/)CLAUDE\.md$', r'(^|/)AGENTS\.md$', r'(^|/)REVIEW\.md$',
    r'^\.husky/', r'^\.githooks/', r'^\.lintstagedrc', r'(^|/)\.?eslint', r'(^|/)biome\.jsonc?$', r'oxlintrc',
    r'(^|/)\.prettier', r'(^|/)\.?ruff(\.strict)?\.toml$', r'(^|/)tsconfig[^/]*\.json$',
    r'(^|/)(vitest|jest|playwright)\.config', r'(^|/)(pytest\.ini|conftest\.py|setup\.cfg|tox\.ini|pyproject\.toml)$',
    r'(^|/)scripts/check', r'knip', r'jscpd', r'baseline',
    r'(^|/)package\.json$', LOCKFILES, r'^requirements', r'\.npmrc$',
    r'(^|/)migrations?/', r'\.sql$', r'(^|/)supabase/', r'drizzle',
    r'auth', r'session', r'middleware\.', r'billing', r'stripe', r'payment', r'webhook',
    r'secret', r'\.env', r'prompt',
    # build, deploy and app-signing config, and every other ecosystem's manifest (site-score pilot review)
    r'(^|/)\.gitleaks', r'(^|/)\.pre-commit-config\.yaml$', r'(^|/)requirements[^/]*\.(txt|in)$',
    r'(^|/)(Package\.swift|Podfile|Gemfile|Cargo\.toml|go\.mod)$', r'\.pbxproj$', r'\.entitlements$',
    r'(^|/)Info\.plist$', r'(^|/)(vercel\.json|wrangler\.(toml|jsonc?)|Dockerfile|\.nvmrc|\.node-version)$',
    r'(^|/)next\.config\.',
]
SETUP = {
    'npm': ('      - uses: actions/setup-node@949feb2413d6458794dcd2491c4babbbce0c15c1  # v7.1.0\n'
            '        with:\n          node-version-file: package.json\n          cache: npm\n'
            '      - run: npm ci\n', 'npm run check'),
    'pnpm': ('      - uses: pnpm/action-setup@73e46992e05b19abd31f2f3c20e0e7370d762115  # v6.1.1\n'
             '      - uses: actions/setup-node@949feb2413d6458794dcd2491c4babbbce0c15c1  # v7.1.0\n'
             '        with:\n          node-version-file: package.json\n          cache: pnpm\n'
             '      - run: pnpm install --frozen-lockfile\n', 'pnpm check'),
    'script': ('      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0  # v7.1.0\n'
               '        with:\n          python-version: "3.12"\n', 'scripts/check'),
}
SHIP = {
    'web': ('Merging to `main` deploys to production by itself; every PR gets its own preview deploy to try it on.',
            "Roll back: the host's instant rollback to the previous deployment (Vercel: Instant Rollback, then promote "
            'again, or later deploys never go live; Cloudflare Workers: `wrangler rollback`), then a PR reverting '
            'the squash commit.'),
    'ios': ('Merging to `main` changes nothing for users: a release goes to TestFlight, then a phased App Store '
            'release the owner submits.',
            'Roll back: pause the phased release in App Store Connect and turn the feature off by its remote flag, '
            'then a PR reverting the squash commit and a new build.'),
    'tool': ('Merging to `main` is the release; the machines that run it pull `main`.',
             'Roll back: a PR reverting the squash commit, then pull on the machines that run it.'),
    'roblox': ('Merging to `main` changes nothing for players: publishing the place stays a human step.',
               'Roll back: restore the previous place version in its version history, then a PR reverting the '
               'squash commit. Error counts after a publish judge a fix.'),
}


GH_FLAGS = {'-X', '-H', '--input', '-', '--source', '--no-archived', '--limit', '--json'}


class GhError(RuntimeError):
    pass


def run(args: list[str], stdin: str | None = None) -> str:
    """`gh` with these args; stdout, or GhError with GitHub's message. Swapped in tests."""
    if any(a.startswith('-') and a not in GH_FLAGS for a in args) or any('\n' in a for a in args):
        raise GhError(f'refused gh arguments: {args}')
    r = subprocess.run(['gh', *args], input=stdin, capture_output=True, text=True, timeout=120, check=False)
    if r.returncode:
        raise GhError((r.stderr or r.stdout).strip()[:300])
    return r.stdout


def api(path: str, method: str = 'GET', body: Any = None, raw: bool = False) -> Any:
    """One REST call (gh 2.46 on the boxes: `gh api` only, no newer subcommands)."""
    args = ['api', '-X', method, path]
    if raw:
        args[1:1] = ['-H', 'Accept: application/vnd.github.raw']
    if body is not None:
        args += ['--input', '-']
    out = run(args, json.dumps(body) if body is not None else None)
    return out if raw else (json.loads(out) if out.strip() else None)


def dig(x: Any, *keys: str) -> Any:
    """x[k1][k2]... through JSON objects, None where a key or object is missing."""
    for k in keys:
        if not isinstance(x, dict):
            return None
        x = cast(dict[str, Any], x).get(k)
    return x


def maybe(path: str, raw: bool = False) -> Any:
    """GET, None when absent (404)."""
    try:
        return api(path, raw=raw)
    except GhError as e:
        if '404' in str(e) or 'Not Found' in str(e):
            return None
        raise


def workflows(repo: str, ref: str = 'main') -> dict[str, str]:
    """{path: text} of the workflow files on `ref`."""
    listing: list[Any] = maybe(f'repos/{repo}/contents/.github/workflows?ref={ref}') or []
    return {f['path']: api(f"repos/{repo}/contents/{f['path']}?ref={ref}", raw=True)
            for f in listing if f['name'].endswith(('.yml', '.yaml'))}


def reported(repo: str) -> set[str]:
    """Check names GitHub Actions reported on each of the last RECENT_PRS pull requests that ran any (Dependabot's
    left out): what a ruleset may require. Read from GitHub, not the workflow files, which can't say whether a job
    reports on every PR (a paths filter, a push-only trigger, a reusable workflow's `caller / job` names)."""
    prs: list[Any] = api(f'repos/{repo}/pulls?state=all&sort=created&direction=desc&per_page=20') or []
    seen: list[set[str]] = []
    for pr in prs:
        if dig(pr, 'user', 'login') == 'dependabot[bot]':
            continue
        runs: list[Any] = dig(api(f"repos/{repo}/commits/{dig(pr, 'head', 'sha')}/check-runs?app_id={ACTIONS_APP}"
                                  '&per_page=100'), 'check_runs') or []
        if runs:
            seen.append({str(r['name']) for r in runs})
        if len(seen) == RECENT_PRS:
            break
    return seen[0].intersection(*seen[1:]) if len(seen) == RECENT_PRS else set()  # too few to tell


def stems(flows: dict[str, str]) -> set[str]:
    return {os.path.basename(p).rsplit('.', 1)[0] for p in flows}


def main_ruleset(repo: str) -> Any:
    """The active ruleset on the default branch (full body), else None."""
    found: list[Any] = api(f'repos/{repo}/rulesets') or []
    for r in found:
        full = api(f"repos/{repo}/rulesets/{r['id']}")
        inc: list[str] = dig(full, 'conditions', 'ref_name', 'include') or []
        if full.get('target') == 'branch' and full.get('enforcement') == 'active' and \
                ('~DEFAULT_BRANCH' in inc or 'refs/heads/main' in inc):
            return full
    return None


def rule(ruleset: Any, kind: str) -> Any:
    rules: list[Any] = dig(ruleset, 'rules') or []
    return next((r for r in rules if r['type'] == kind), None)


def gate_required(ruleset: Any) -> bool:
    """Only the merge gate's own app can open this branch."""
    app = settings.gate_app()
    return bool(app) and settings.GATE_CHECK in contexts(ruleset, app[0])


def contexts(ruleset: Any, app: int | None = None) -> list[str]:
    """Required check names; with `app`, only those bound to that app (a Vercel status is not Actions')."""
    got: list[Any] = dig(rule(ruleset, 'required_status_checks'), 'parameters', 'required_status_checks') or []
    return [c['context'] for c in got if app is None or c.get('integration_id') == app]


MANAGED = ('deletion', 'non_fast_forward', 'required_linear_history', 'pull_request', 'required_status_checks',
           'code_scanning')


def ruleset_body(required: list[str], codeql: bool, current: Any = None) -> dict[str, Any]:
    """The standard's ruleset. Over an existing one: its name, its other rules, its checks from other apps and its
    CodeQL rule stay; bypass actors go (the standard has none)."""
    had = cast(list[dict[str, Any]], dig(rule(current, 'required_status_checks'), 'parameters',
                                         'required_status_checks') or [])
    other = [c for c in had if c.get('integration_id') != ACTIONS_APP and c['context'] not in required]
    checks = [{'context': c, 'integration_id': ACTIONS_APP} for c in required] + other
    rules: list[Any] = [{'type': 'deletion'}, {'type': 'non_fast_forward'}, {'type': 'required_linear_history'},
                        {'type': 'pull_request', 'parameters': {
                            'required_approving_review_count': 0, 'dismiss_stale_reviews_on_push': False,
                            'require_code_owner_review': False, 'require_last_push_approval': False,
                            **(dig(rule(current, 'pull_request'), 'parameters') or {}),
                            # A review's open comment blocks the merge (claude.dev, "Rethinking Claude Code best practices")
                            'required_review_thread_resolution': True, 'allowed_merge_methods': ['squash']}}]
    if checks:  # GitHub refuses an empty list: until a PR reports one, PR + no force push only
        rules.append({'type': 'required_status_checks', 'parameters': {
            'strict_required_status_checks_policy': True, 'do_not_enforce_on_create': False,
            'required_status_checks': checks}})
    scanning = rule(current, 'code_scanning')
    if scanning:
        rules.append(scanning)
    elif codeql:
        rules.append({'type': 'code_scanning', 'parameters': {'code_scanning_tools': [
            {'tool': 'CodeQL', 'security_alerts_threshold': 'high_or_higher', 'alerts_threshold': 'errors'}]}})
    kept = [r for r in cast(list[dict[str, Any]], dig(current, 'rules') or []) if r['type'] not in MANAGED]
    return {'name': dig(current, 'name') or RULESET, 'target': 'branch', 'enforcement': 'active',
            'bypass_actors': [], 'conditions': {'ref_name': {'include': ['~DEFAULT_BRANCH'], 'exclude': []}},
            'rules': rules + kept}


def wanted_checks(have: set[str], current: Any, extra: Iterable[str] = ()) -> list[str]:
    """Required Actions checks: what the ruleset already requires (kept: apply never loosens a lock; drift names one
    that does not report), plus the standard four and `extra`, each only when recent PRs reported it (a newly
    required check that never reports holds every PR forever)."""
    kept = contexts(current, ACTIONS_APP)
    return list(dict.fromkeys([*kept, *(c for c in [*STANDARD_CHECKS, *extra] if c in have)]))


# ------------------------------------------------------------------ files the PR adds

def node_kit(tree: set[str], pkg: Any) -> str:
    """How the template installs a Node repo: pnpm (its version from `packageManager`, which pnpm/action-setup reads)
    or npm (`npm ci` needs package-lock.json). Anything else is refused: add the check workflow by hand."""
    if 'pnpm-lock.yaml' in tree:
        if not str(dig(pkg, 'packageManager') or '').startswith('pnpm@'):
            raise SystemExit('pnpm repo with no "packageManager": "pnpm@<version>" in package.json: '
                             'pnpm/action-setup needs it; add it first')
        return 'pnpm'
    if 'package-lock.json' in tree:
        return 'npm'
    raise SystemExit('a Node repo without pnpm-lock.yaml or package-lock.json (yarn, bun, none): the template '
                     'installs with pnpm or npm ci only; add the check workflow by hand')


def check_setup(tree: set[str], pkg: Any, kind: str, check_cmd: str | None) -> tuple[str, str]:
    node = 'package.json' in tree
    if check_cmd:
        return SETUP[node_kit(tree, pkg) if node else 'script'][0], check_cmd
    if 'check' in (dig(pkg, 'scripts') or {}):
        return SETUP[node_kit(tree, pkg)]
    if 'scripts/check' in tree:
        return SETUP['script']
    raise SystemExit(f'no `check` found ({kind}): give --check-cmd, or add the repo\'s one check first '
                     '(engineering-standards "the one check command")')


def node_version(setup: str, pkg: Any) -> str:
    """setup-node reads the version from package.json's engines or volta; without one, the current LTS."""
    if dig(pkg, 'engines', 'node') or dig(pkg, 'volta', 'node'):
        return setup
    return setup.replace('node-version-file: package.json', 'node-version: lts/*')


def dependabot(tree: set[str]) -> str:
    """Weekly, grouped, a 7-day cooldown; patch updates in their own group (the gate merges those), minors and
    majors apart (they wait for the owner)."""
    python = 'uv' if 'uv.lock' in tree else 'pip'  # Dependabot reads uv.lock only as its own ecosystem
    eco = [e for e, marks in (('npm', ('package.json',)), (python, ('requirements.txt', 'pyproject.toml',
                                                                    'requirements-dev.txt')),
                              ('swift', ('Package.swift',)), ('bundler', ('Gemfile',)))
           if any(m in tree for m in marks)]
    out = ['# Written by Beacon\'s `repo-standard apply`. Patch updates merge through the merge gate; minors and',
           '# majors wait for the owner. A new release waits 7 days first (most hijacked releases are pulled sooner).',
           'version: 2', 'updates:']
    for e in eco:
        out += [f'  - package-ecosystem: {e}', '    directory: /', '    schedule:', '      interval: weekly',
                '    open-pull-requests-limit: 5', '    commit-message:', '      prefix: build', '      include: scope',
                '    cooldown:', '      default-days: 7', '    labels: [dependencies]', '    groups:',
                '      patch:', '        update-types: [patch]', '      minor:', '        update-types: [minor]']
    out += ['  - package-ecosystem: github-actions', '    directory: /', '    schedule:', '      interval: weekly',
            '    commit-message:', '      prefix: ci', '      include: scope', '    cooldown:', '      default-days: 7',
            '    labels: [dependencies, github-actions]', '    groups:', '      actions:',
            '        update-types: [patch, minor]']
    return '\n'.join(out) + '\n'


def automerge(repo: str, kind: str, login: str, required: list[str], deny: list[str]) -> str:
    return json.dumps({
        'why': 'Repo workflow standard (engineering-standards skill): fix and refactor PRs merge without the owner '
               'when every required check is green on current main and a fresh reviewer passes them against their '
               'task; never one that touches the paths below. Dependabot patch updates merge once every check '
               'passes; minors and majors wait for the owner. Read by Beacon\'s merge gate from main on GitHub; '
               'changing this file always needs the owner\'s merge.',
        'repo': repo, 'kind': kind, 'base': 'main', 'types': ['fix', 'refactor'], 'authors': [login],
        'min_checks': len(required), 'hours': [9, 21], 'per_day': 3, 'max_lines': 400, 'max_files': 30,
        'dependabot': {'merge': 'patch', 'max_lines': 5000},
        'rollback': SHIP[kind][1], 'deny_paths': [*DEFAULT_DENY, *deny]}, indent=2) + '\n'


def how_we_ship(kind: str, public: bool = True) -> str:
    ship, back = SHIP[kind]
    who = ('The ruleset on `main` requires the checks to pass on an up-to-date branch' if public else
           'A private repo has no ruleset (that needs GitHub Pro): the merge gate and the pre-push hook hold to the '
           'checks')
    return ('\n## How we ship\n\n'
            'Every change is a short branch and one pull request into `main` (squash merge, branch deleted). '
            f'{who}: the one `check`, '
            '`PR title` (`type(scope): summary`), `PR size` (400 changed lines, lockfiles and generated files '
            'left out; the `big-ok` label for an exception) and `gitleaks`. '
            f'{ship}\n\n{back}\n')


IOS_TRIGGERS = 'on:\n  pull_request:\n    types: [opened, synchronize, reopened, labeled]\n  workflow_dispatch:\n'


def check_workflow(tree: set[str], pkg: Any, kind: str, check_cmd: str | None, public: bool = True) -> str:
    setup, cmd = check_setup(tree, pkg, kind, check_cmd)
    text = read('check.yml').replace('__SETUP__\n', node_version(setup, pkg)).replace('__CHECK__', cmd)
    if kind != 'ios' or not any(p.endswith('.swift') for p in tree):  # an Expo app's checks need no Mac
        return text.replace('__RUNNER__', 'ubuntu-latest')
    text = text.replace('__RUNNER__', 'macos-latest')
    if public:  # Actions minutes are free on a public repo: every PR is checked
        return text
    # macOS minutes count 10x on a private repo: only release PRs (label `release`) and by hand; no push or nightly
    # run. Not on a public repo: a skipped required check counts as passing, so other PRs would merge unchecked.
    text = re.sub(r'(?ms)^on:\n.*?^permissions:', IOS_TRIGGERS + 'permissions:', text)
    return text.replace(
        '    runs-on:', "    if: contains(github.event.pull_request.labels.*.name, 'release') || "
        "github.event_name == 'workflow_dispatch'\n    runs-on:", 1)


def planned_files(repo: str, kind: str, main: dict[str, Any], gate: dict[str, Any]) -> dict[str, str]:
    """{path: text} the PR adds or changes; a file main already has stays its own (check reports its drift), but
    for the gate's min_checks. `main`: tree (paths), pkg (package.json or None), readme and readme_path, has_check,
    rules (automerge.json or None); `gate`: login, required, deny, check_cmd."""
    tree, pkg, readme = main['tree'], main['pkg'], main['readme']
    out: dict[str, str] = {}
    names = {os.path.basename(p).rsplit('.', 1)[0] for p in tree if p.startswith('.github/workflows/')}
    if 'check' not in names and not main.get('has_check'):  # a repo's own CI job counts (flashletter's ci.yml)
        out['.github/workflows/check.yml'] = check_workflow(tree, pkg, kind, gate['check_cmd'], main.get('public', True))
    if 'pr-rules' not in names:
        out['.github/workflows/pr-rules.yml'] = read('pr-rules.yml').replace('__SKIP__', LOCKFILES.replace('\\', '\\\\'))
    if 'gitleaks' not in names:
        out['.github/workflows/gitleaks.yml'] = read('gitleaks.yml')
    added = {'.github/workflows/check.yml': [CHECK], '.github/workflows/pr-rules.yml': [TITLE, SIZE],
             '.github/workflows/gitleaks.yml': [LEAKS]}
    ran = [c for p, cs in added.items() if p in out or os.path.basename(p).rsplit('.', 1)[0] in names for c in cs]
    need = list(dict.fromkeys([*gate['required'], *ran]))  # what the PR adds and the standard's checks main runs
    if not tree & {'.github/dependabot.yml', '.github/dependabot.yaml'}:
        out['.github/dependabot.yml'] = dependabot(tree)
    rules = main.get('rules')
    if not rules:
        out['.agent/automerge.json'] = automerge(repo, kind, gate['login'], need, gate['deny'])
    elif need and rules.get('min_checks') != len(need):
        out['.agent/automerge.json'] = json.dumps({**rules, 'min_checks': len(need)}, indent=2,
                                                  ensure_ascii=False) + '\n'
    if '## How we ship' not in (readme or ''):
        out[main.get('readme_path') or 'README.md'] = ((readme or f'# {repo.split("/")[1]}\n').rstrip('\n') + '\n'
                                                       + how_we_ship(kind, main.get('public', True)))
    return out


def read(name: str) -> str:
    with open(os.path.join(TEMPLATES, name), encoding='utf-8') as f:
        return f.read()


def push_branch(repo: str, files: dict[str, str]) -> None:
    """One commit with every file on a new branch off main, pushed over SSH: GitHub refuses workflow files from an
    OAuth token without the `workflow` scope (gh's default login), and a deploy over SSH needs none."""
    work = tempfile.mkdtemp(prefix='repo-standard-')
    try:
        def git(*args: str) -> None:
            r = subprocess.run(['git', '-C', work, *args], capture_output=True, text=True, timeout=300, check=False,
                               stdin=subprocess.DEVNULL, env={**os.environ, 'GIT_SSH_COMMAND': 'ssh -o BatchMode=yes'})
            if r.returncode:
                raise GhError(f"git {args[0]}: {(r.stderr or r.stdout).strip()[:300]}")
        git('clone', '-q', '--depth', '1', '--branch', 'main', f'git@github.com:{repo}.git', '.')
        if subprocess.run(['git', '-C', work, 'ls-remote', '--exit-code', 'origin', BRANCH],
                          capture_output=True, timeout=60, check=False).returncode == 0:
            raise SystemExit(f'branch {BRANCH} already exists on {repo}: finish or close its PR first')
        git('checkout', '-q', '-b', BRANCH)
        for path, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(work, path)) or work, exist_ok=True)
            with open(os.path.join(work, path), 'w', encoding='utf-8') as f:
                f.write(text)
        git('add', '--', *files)
        git('commit', '-q', '-m', 'ci: repo workflow standard\n\nWritten by Beacon\'s `repo-standard apply`.')
        git('push', '-q', 'origin', BRANCH)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def open_pr(repo: str, files: dict[str, str]) -> str:
    """The branch with every file, then a PR."""
    push_branch(repo, files)
    return api(f'repos/{repo}/pulls', 'POST', {
        'title': 'ci: repo workflow standard', 'head': BRANCH, 'base': 'main',
        'body': 'Adds what `main` lacks from the repo workflow standard (Beacon `repo-standard apply`):\n\n'
                + ''.join(f'- `{p}`\n' for p in files)
                + '\nAfter merge, run `repo-standard apply` again so the ruleset requires the new checks.\n\n'
                  'Rollback: revert this squash commit; the repo then has its old CI and no gate rules.'})['html_url']


def checked(repo: str) -> str:
    """`repo` when it is a plain owner/name, else a refusal (it ends up in API paths and a clone URL)."""
    if not SLUG.fullmatch(repo):
        raise SystemExit(f'not an OWNER/REPO: {repo!r}')
    return repo


def apply(repo: str, kind: str, opts: dict[str, Any] | None = None, dry: bool = False,
          say: Callable[[str], None] = print) -> int:
    """opts: check_cmd (the repo's check, else found), deny (extra gate regexes), require (extra required checks).
    Everything is read and planned first: a refusal (no check, a branch left over) changes nothing."""
    opts = opts or {}
    require: list[str] = list(opts.get('require') or [])
    repo = checked(repo)
    info = api(f'repos/{repo}')
    public = info['visibility'] == 'public'
    if info['default_branch'] != 'main':
        raise SystemExit(f"{repo}: default branch is {info['default_branch']}; the standard's one branch is main")
    main, have = read_main(repo), reported(repo)
    current = main_ruleset(repo) if public else None
    required = wanted_checks(have, current, require)
    main['has_check'] = bool(({CHECK, *contexts(current, ACTIONS_APP), *require} & have) - {TITLE, SIZE, LEAKS})
    login: str = dig(settings.CONFIG, 'repo_standard', 'agent_login') or api('user')['login']
    main['public'] = public
    files = planned_files(repo, kind, main, {'login': login, 'required': required,
                                             'deny': list(opts.get('deny') or []), 'check_cmd': opts.get('check_cmd')})
    code = [c for c in required if c not in (TITLE, SIZE, LEAKS)]
    if public and required and not code:  # a lock with no code check passes broken code: name the repo's own job
        say(f"ruleset NOT written: no code check would be required; give --require with the repo's check job "
            f"(recent PRs reported: {', '.join(sorted(have - {TITLE, SIZE, LEAKS})) or 'none'})")
        return 1
    covers: list[str] = dig(current, 'conditions', 'ref_name', 'include') or []
    if current and covers not in (['~DEFAULT_BRANCH'], ['refs/heads/main']):
        raise SystemExit(f"ruleset {current['name']} covers {', '.join(covers)}: apply would take the others' "
                         'protection away. Retire those branches or move them to a ruleset of their own first')
    for c in contexts(current, ACTIONS_APP):
        if c not in have:
            say(f'kept required "{c}", though recent PRs did not all report it (check lists it)')
    if files and not dry:
        if maybe(f'repos/{repo}/branches/{BRANCH}'):
            raise SystemExit(f'branch {BRANCH} already exists on {repo}: finish or close its PR first')
        can_push(repo)
    codeql = set_repo(repo, public, dry, say)
    if files:
        say(('would open' if dry else 'opened') + ' PR: ' + (', '.join(files) if dry else open_pr(repo, files)))
    if not public:
        say('unprotected: private repo, rulesets need GitHub Pro (owner\'s money call); the gate and pre-push guard it')
        return 0
    return write_ruleset(repo, ruleset_body(required, codeql, current), current, dry, say)


def read_main(repo: str) -> dict[str, Any]:
    sha = api(f'repos/{repo}/git/ref/heads/main')['object']['sha']
    tree = {t['path'] for t in api(f'repos/{repo}/git/trees/{sha}?recursive=1')['tree']}
    readme_path = next((p for p in sorted(tree) if p.lower() == 'readme.md'), 'README.md')  # case as the repo has it
    gate = maybe(f'repos/{repo}/contents/.agent/automerge.json?ref=main', raw=True)
    return {'tree': tree, 'readme_path': readme_path,
            'pkg': json.loads(maybe(f'repos/{repo}/contents/package.json?ref=main', raw=True) or 'null'),
            'readme': maybe(f'repos/{repo}/contents/{readme_path}?ref=main', raw=True) if readme_path in tree else None,
            'rules': json.loads(gate) if gate else None}


def can_push(repo: str) -> None:
    """The PR goes up over SSH: a box without a key for GitHub refuses here, before any setting changes."""
    r = subprocess.run(['git', 'ls-remote', '--exit-code', f'git@github.com:{repo}.git', 'HEAD'], capture_output=True,
                       text=True, timeout=60, check=False, stdin=subprocess.DEVNULL,
                       env={**os.environ, 'GIT_SSH_COMMAND': 'ssh -o BatchMode=yes'})
    if r.returncode:
        raise SystemExit(f'no SSH access to {repo} from here: {(r.stderr or r.stdout).strip()[:200]}')


def set_repo(repo: str, public: bool, dry: bool, say: Callable[[str], None]) -> bool:
    """The repo's settings; True when CodeQL default setup is configured (its ruleset rule may then be added)."""
    plan = [('repo settings: squash only (PR title and body), branch deleted after merge', f'repos/{repo}', 'PATCH', {
        'allow_squash_merge': True, 'allow_merge_commit': False, 'allow_rebase_merge': False,
        'delete_branch_on_merge': True,
        'squash_merge_commit_title': 'PR_TITLE', 'squash_merge_commit_message': 'PR_BODY'})]
    if public:
        plan += [('secret scanning and push protection', f'repos/{repo}', 'PATCH', {'security_and_analysis': {
                     'secret_scanning': {'status': 'enabled'}, 'secret_scanning_push_protection': {'status': 'enabled'}}}),
                 ('every outside contributor\'s workflow run waits for approval',
                  f'repos/{repo}/actions/permissions/fork-pr-contributor-approval', 'PUT',
                  {'approval_policy': 'all_external_contributors'}),
                 ('CodeQL default setup', f'repos/{repo}/code-scanning/default-setup', 'PATCH', {'state': 'configured'})]
    codeql = False
    for what, path, method, body in plan:
        if dry:
            say(f'would set {what}')
            continue
        try:
            api(path, method, body)
            say(f'set {what}')
        except GhError as e:
            say(f'NOT set {what}: {e}')
            continue
        if what.startswith('CodeQL'):
            codeql = codeql_ready(repo)
            say('CodeQL configured' if codeql else 'CodeQL not configured yet: its ruleset rule waits for the next apply')
    return codeql


def codeql_setup_done(repo: str) -> bool:
    """Default setup's own 'CodeQL Setup' run has ended: GitHub scans only PRs opened after it."""
    runs = cast(list[Any], dig(maybe(f'repos/{repo}/actions/runs?event=dynamic&per_page=100'), 'workflow_runs') or [])
    setup: list[Any] = [r for r in runs if dig(r, 'path') == 'dynamic/github-code-scanning/codeql']
    return bool(setup) and dig(setup[0], 'status') == 'completed'


def codeql_ready(repo: str) -> bool:
    """Waits up to CODEQL_WAIT for default setup to finish. 'configured' and even a first analysis come back
    before its setup run ends, and a PR opened in between gets no CodeQL scan, so the code_scanning rule would
    hold it (tuxie#7 2026-12-18, iDontVapeApp#83 2026-12-19)."""
    for _ in range(CODEQL_WAIT // 10 + 1):
        if (dig(maybe(f'repos/{repo}/code-scanning/default-setup'), 'state') == 'configured'
                and codeql_setup_done(repo)):
            return True
        SLEEP(10)
    return False


SLEEP = time.sleep  # swapped in tests


def write_ruleset(repo: str, body: dict[str, Any], current: Any, dry: bool, say: Callable[[str], None]) -> int:
    required = contexts(body, ACTIONS_APP)
    if dry:
        say(f"would {'update' if current else 'create'} ruleset {body['name']}: requires "
            f"{', '.join(contexts(body)) or 'nothing yet'}")
        return 0
    if current:
        api(f"repos/{repo}/rulesets/{current['id']}", 'PUT', body)
    else:
        api(f'repos/{repo}/rulesets', 'POST', body)
    got = main_ruleset(repo)
    if not got:
        say('ruleset written but not read back as active on main: look at Settings > Rules')
        return 1
    strict = dig(rule(got, 'required_status_checks'), 'parameters', 'strict_required_status_checks_policy')
    say(f"ruleset {got['name']} on main, read back: requires {', '.join(contexts(got)) or 'nothing yet'}, "
        f"up to date with main: {bool(strict)}, bypass: {len(dig(got, 'bypass_actors') or [])}, "
        f"CodeQL: {bool(rule(got, 'code_scanning'))}")
    missing = [c for c in (TITLE, SIZE, LEAKS) if c not in required]
    missing += [] if set(required) - {TITLE, SIZE, LEAKS} else [CHECK]
    if missing:
        say(f"not required yet (recent PRs did not report them): {', '.join(missing)}; run apply again once a PR "
            'after the standard PR has run them')
    return 0


def lock(repo: str, say: Callable[[str], None] = print) -> int:
    """Adds the merge gate's check to main's ruleset (made when there is none) and touches nothing else in it."""
    repo, app = checked(repo), settings.gate_app()
    if not app:
        raise SystemExit('the settings name no agent.gate_app: the gate has no key of its own yet')
    current = main_ruleset(repo)
    if gate_required(current) and not current.get('bypass_actors'):
        say(f'{repo}: main is already locked to the merge gate')
        return 0
    seen = api(f'repos/{repo}/commits/main/check-runs?app_id={app[0]}&per_page=100')
    runs: list[Any] = dig(seen, 'check_runs') or []
    if settings.GATE_CHECK not in [r['name'] for r in runs]:
        raise SystemExit(f"the gate's app has not reported on {repo}'s main: run `client/gatekey.py test {repo}` on the "
                         "gate's machine first, or the lock would hold every merge, the gate's too")
    body: dict[str, Any] = ({k: current[k] for k in ('name', 'target', 'enforcement', 'conditions', 'rules')} if current
            else ruleset_body([], False))
    rules = [r for r in body['rules'] if r['type'] != 'required_status_checks']
    had: dict[str, Any] = dig(rule(body, 'required_status_checks'), 'parameters') or {}
    listed: list[Any] = had.get('required_status_checks') or []
    others = [c for c in listed if c['context'] != settings.GATE_CHECK]
    rules.append({'type': 'required_status_checks', 'parameters': {
        'do_not_enforce_on_create': False, **had, 'strict_required_status_checks_policy': True,
        'required_status_checks': [*others, {'context': settings.GATE_CHECK, 'integration_id': app[0]}]}})
    body = {**body, 'rules': rules, 'bypass_actors': []}
    if current:
        api(f"repos/{repo}/rulesets/{current['id']}", 'PUT', body)
    else:
        api(f'repos/{repo}/rulesets', 'POST', body)
    if not gate_required(main_ruleset(repo)):
        say(f'{repo}: written but not read back: look at Settings > Rules')
        return 1
    say(f'{repo}: main now takes only what the merge gate opens')
    return 0


# ------------------------------------------------------------------ drift

def drift(repo: str) -> list[str]:
    """What differs from the standard, one plain line each."""
    repo = checked(repo)
    info = api(f'repos/{repo}')
    flows = workflows(repo)
    have = reported(repo)
    gate = maybe(f'repos/{repo}/contents/.agent/automerge.json?ref=main', raw=True)
    rules = json.loads(gate) if gate else None
    out = [*drift_settings(repo, info), *drift_files(repo, flows, have, rules)]
    if info['visibility'] != 'public':
        return ['unprotected: private repo, rulesets need GitHub Pro', *out]
    return [*out, *drift_public(repo, info), *drift_ruleset(main_ruleset(repo), have, rules)]


def drift_settings(repo: str, info: Any) -> list[str]:
    out: list[str] = [] if info['default_branch'] == 'main' else [f"default branch is {info['default_branch']}, not main"]
    out += [f'setting {key} is {info.get(key)}, should be {want}'
            for key, want in (('allow_squash_merge', True), ('allow_merge_commit', False),
                              ('allow_rebase_merge', False), ('delete_branch_on_merge', True),
                              ('squash_merge_commit_title', 'PR_TITLE'), ('squash_merge_commit_message', 'PR_BODY'))
            if info.get(key) != want]
    listed: list[Any] = api(f'repos/{repo}/branches?per_page=100') or []
    branches: set[str] = {b['name'] for b in listed}
    return out + [f'long-lived branch {b} (trunk-based: one main)'
                  for b in sorted(branches & {'dev', 'develop', 'staging'})]


def kind_of(rules: Any) -> str:
    """The repo's type as apply wrote it into automerge.json ('' when absent or the file is not an object)."""
    return str(cast(dict[str, Any], rules).get('kind') or '') if isinstance(rules, dict) else ''


DEV_INLINE = re.compile(r'branches:[^\n]*\bdev\b')  # branches: [main, dev]
DEV_ITEM = re.compile(r'branches:\s*\n(?:[ \t]+-[^\n]*\n)*?[ \t]+-[ \t]*[\'"]?dev[\'"]?[ \t]*$', re.M)  # - dev


def dev_trigger(workflow: str) -> bool:
    return bool(DEV_INLINE.search(workflow) or DEV_ITEM.search(workflow))


def drift_files(repo: str, flows: dict[str, str], have: set[str], rules: Any) -> list[str]:
    out = [f'recent PRs did not report the "{c}" check' for c in (TITLE, SIZE, LEAKS) if c not in have]
    if CHECK not in have and not (have - {TITLE, SIZE, LEAKS}):
        out.append('recent PRs reported no check of the repo\'s own')
    out += [f'{p} still triggers on a dev branch' for p, t in flows.items() if dev_trigger(t)]
    listed: list[Any] = dig(maybe(f'repos/{repo}/actions/workflows'), 'workflows') or []
    out += [f"{wf['path']} is {wf['state']} (GitHub turns off scheduled runs after 60 quiet days)"
            for wf in listed if wf['state'] != 'active' and wf['path'] in flows]
    ios = kind_of(rules) == 'ios'  # macOS minutes: no nightly run (the spec)
    if not ios and not any(re.search(r'(?m)^\s*schedule:', t) for t in flows.values()):
        out.append('no workflow runs nightly on main (a red main with nothing merged goes unseen)')
    if not rules:
        out.append('no .agent/automerge.json on main: nothing merges by itself')
    elif str(rules.get('repo', '')).lower() != repo.lower() or rules.get('base', 'main') != 'main':
        out.append('.agent/automerge.json names another repo or base')
    deps = next((t for t in (maybe(f'repos/{repo}/contents/.github/dependabot.{x}?ref=main', raw=True)
                             for x in ('yml', 'yaml')) if t), '')
    if 'cooldown' not in deps:
        out.append('no Dependabot config with a cooldown')
    if '## How we ship' not in (maybe(f'repos/{repo}/readme', raw=True) or ''):
        out.append('README has no "How we ship" (rollback) section')
    return out


def drift_public(repo: str, info: Any) -> list[str]:
    out: list[str] = []
    if dig(info, 'security_and_analysis', 'secret_scanning_push_protection', 'status') != 'enabled':
        out.append('secret push protection is off')
    policy = dig(maybe(f'repos/{repo}/actions/permissions/fork-pr-contributor-approval'), 'approval_policy')
    if policy != 'all_external_contributors':
        out.append(f"outside contributors' workflow runs: {policy}, should need approval")
    if dig(maybe(f'repos/{repo}/actions/runners'), 'total_count'):
        out.append('self-hosted runners on a public repo')
    state = dig(maybe(f'repos/{repo}/code-scanning/default-setup'), 'state')
    if state != 'configured':
        out.append(f'CodeQL default setup is {state or "off"}')
    return out


def drift_ruleset(rs: Any, have: set[str], rules: Any) -> list[str]:
    if not rs:
        return ['no active ruleset on main']
    inc = rs['conditions']['ref_name']['include']
    out: list[str] = [] if inc in (['~DEFAULT_BRANCH'], ['refs/heads/main']) else [
        f"ruleset {rs['name']} covers {', '.join(inc)}, not main alone"]
    out += [f"ruleset {rs['name']} has bypass actors"] if rs.get('bypass_actors') else []
    out += [f'ruleset lacks {kind}' for kind in ('deletion', 'non_fast_forward', 'pull_request',
                                                 'required_status_checks', 'code_scanning') if not rule(rs, kind)]
    methods = dig(rule(rs, 'pull_request'), 'parameters', 'allowed_merge_methods') or ['squash']
    out += [] if methods == ['squash'] else [f'ruleset allows merge methods {methods}, should be squash only']
    out += [] if dig(rule(rs, 'pull_request'), 'parameters', 'required_review_thread_resolution') is not False else [
        'an open review comment does not block a merge (run apply)']
    rsc: dict[str, Any] = dig(rule(rs, 'required_status_checks'), 'parameters') or {}
    out += ['required checks need not be up to date with main (strict is off)'] if rsc and not rsc.get(
        'strict_required_status_checks_policy') else []
    out += ['main is not locked to the merge gate (run lock)'] if settings.gate_app() and not gate_required(rs) else []
    req, ours = [c for c in contexts(rs) if c != settings.GATE_CHECK], contexts(rs, ACTIONS_APP)
    out += [f'ruleset requires "{c}" but recent PRs did not all report it: such PRs wait forever'
            for c in ours if c not in have]
    out += [f'"{c}" runs but the ruleset does not require it' for c in STANDARD_CHECKS if c in have and c not in req]
    out += [] if set(req) - {TITLE, SIZE, LEAKS} else ['the ruleset requires no code check (the repo\'s one check)']
    if kind_of(rules) == 'web' and not any('e2e' in c.lower() for c in req):
        out.append('web app: no main-flows e2e check is required')
    if rules and req and rules.get('min_checks') != len(req):
        out.append(f"automerge.json min_checks is {rules.get('min_checks')}, the ruleset requires {len(req)}")
    return out


def own_repos() -> list[str]:
    """The owner's own repos pushed in the last ACTIVE_DAYS days, minus the exempt ones."""
    cfg: dict[str, Any] = dig(settings.CONFIG, 'repo_standard') or {}
    owner = cfg.get('owner') or api('user')['login']
    since = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=ACTIVE_DAYS)).strftime('%Y-%m-%dT%H:%M:%SZ')
    out = json.loads(run(['repo', 'list', owner, '--source', '--no-archived', '--limit', '300', '--json',
                          'nameWithOwner,pushedAt']))
    exempt = {x.lower() for x in cfg.get('exempt', [])}
    return sorted(checked(r['nameWithOwner']) for r in out if r['pushedAt'] >= since
                  and r['nameWithOwner'].split('/')[1].lower() not in exempt)


def check(repos: list[str], as_json: bool = False, say: Callable[[str], None] = print) -> int:
    report: dict[str, list[str]] = {}
    for repo in repos:
        try:
            report[repo] = drift(repo)
        except (GhError, ValueError, KeyError, TypeError) as e:  # one odd file never stops the nightly run
            report[repo] = [f'not checked: {type(e).__name__}: {e}']
    if as_json:
        say(json.dumps(report, indent=2))
    else:
        for repo, lines in report.items():
            say(f"{repo}: {'matches the standard' if not lines else f'{len(lines)} differences from the standard'}")
            for line in lines:
                say(f'  - {line}')
    return 1 if any(report.values()) else 0


def report(repos: list[str], task: str, say: Callable[[str], None] = print) -> int:
    """The nightly drift job: one note on the drift task with a line per new difference and per one that went away
    since the last run (state: the last run's report). Drift is the job's finding, not its failure: exit 1 only
    when a repo could not be read."""
    if not task.isdigit():
        raise SystemExit(f'not a task number: {task!r}')
    state = STATE
    now: dict[str, list[str]] = {}
    failed = False
    for repo in repos:
        try:
            now[repo] = drift(repo)
        except (GhError, ValueError, KeyError, TypeError) as e:
            failed = True
            say(f'{repo}: not checked: {e}')
    try:
        with open(state, encoding='utf-8') as f:
            before: dict[str, list[str]] = json.load(f)
    except (OSError, ValueError):
        before = {}
    lines: list[str] = []
    for r, xs in now.items():  # one line per repo that changed: new differences, then fixed ones
        new = [x for x in xs if x not in before.get(r, [])]
        fixed = [x for x in before.get(r, []) if x not in xs]
        lines += [f'🔧 {r}: ' + '; '.join(new)] if new else []
        lines += [f'✅ {r}: fixed: ' + '; '.join(fixed)] if fixed else []
    if lines:
        run_tasks(['note', task, '-'], f"Repo standard drift, {sum(map(len, now.values()))} open in {len(now)} repos:\n"
                  + '\n'.join(lines))
    os.makedirs(os.path.dirname(state) or '.', exist_ok=True)
    with open(state, 'w', encoding='utf-8') as f:
        json.dump({**before, **now}, f, indent=1)
    say(f'{len(now)} repos checked, {len(lines)} changes noted')
    return 1 if failed else 0


def run_tasks(args: list[str], text: str) -> None:
    """The note goes in on stdin (`tasks note ID -`): no file content ever lands on a command line."""
    subprocess.run(['tasks', *args], input=text, check=True, capture_output=True, text=True, timeout=60)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog='repo-standard', description=(__doc__ or '').split('\n')[0])
    sub = p.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('apply')
    a.add_argument('repo')
    a.add_argument('--type', choices=KINDS, required=True)
    a.add_argument('--check-cmd')
    a.add_argument('--deny', action='append', default=[], help='an extra deny_paths regex for the merge gate')
    a.add_argument('--require', action='append', default=[], help="a check the ruleset requires (the repo's own CI job)")
    a.add_argument('--dry-run', action='store_true')
    k = sub.add_parser('lock')
    k.add_argument('repo')
    c = sub.add_parser('check')
    c.add_argument('repo', nargs='?')
    c.add_argument('--all', action='store_true')
    c.add_argument('--json', action='store_true')
    c.add_argument('--report', metavar='TASK', help='nightly: note new and fixed drift on this task')
    args = p.parse_args(argv)
    if args.cmd == 'apply':
        return apply(args.repo, args.type, {'check_cmd': args.check_cmd, 'deny': args.deny, 'require': args.require},
                     args.dry_run)
    if args.cmd == 'lock':
        return lock(args.repo)
    if not args.repo and not args.all:
        p.error('check: give OWNER/REPO or --all')
    repos = own_repos() if args.all else [args.repo]
    return report(repos, args.report) if args.report else check(repos, args.json)


if __name__ == '__main__':
    sys.exit(main())
