#!/usr/bin/env python3
# pyright: strict
"""The one repo workflow standard (engineering-standards skill, "Repo workflow standard"), applied and checked.

  repo-standard apply OWNER/REPO --type web|ios|tool|roblox [--check-cmd CMD] [--deny REGEX ...] [--dry-run]
      GitHub side: squash only, head branch deleted, auto-merge allowed; public repos also get secret push
      protection, approval for every outside contributor's workflow run, CodeQL default setup and the ruleset on
      main (no bypass, PR, required checks up to date, no deletion or force push). Repo side: a PR adding what main
      lacks (check, PR rules, gitleaks, Dependabot, `.agent/automerge.json`, README "How we ship").
      The ruleset requires only checks a workflow on main already runs: run it again once that PR is merged.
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
BRANCH = 'repo-standard'
KINDS = ('web', 'ios', 'tool', 'roblox')
# Lockfiles and generated files: left out of the PR size (pr-rules.yml) and the only files a Dependabot patch touches.
LOCKFILES = (r'(^|/)(package-lock\.json|pnpm-lock\.yaml|yarn\.lock|bun\.lockb?|uv\.lock|poetry\.lock|Cargo\.lock|'
             r'Podfile\.lock|Package\.resolved|Gemfile\.lock|go\.sum)$|\.generated\.|(^|/)generated/')
# The spec's default deny list: CI, the gate, agent instructions, check configs, dependencies, data shape, auth,
# billing, secrets, AI prompts. A repo adds its own with --deny.
DEFAULT_DENY = [
    r'^\.github/', r'^\.agent/', r'^\.claude/', r'(^|/)CLAUDE\.md$', r'(^|/)AGENTS\.md$',
    r'^\.husky/', r'^\.githooks/', r'^\.lintstagedrc', r'(^|/)\.?eslint', r'(^|/)biome\.jsonc?$', r'oxlintrc',
    r'(^|/)\.prettier', r'(^|/)\.?ruff(\.strict)?\.toml$', r'(^|/)tsconfig[^/]*\.json$',
    r'(^|/)(vitest|jest|playwright)\.config', r'(^|/)(pytest\.ini|conftest\.py|setup\.cfg|tox\.ini|pyproject\.toml)$',
    r'(^|/)scripts/check', r'knip', r'jscpd', r'baseline',
    r'(^|/)package\.json$', LOCKFILES, r'^requirements', r'\.npmrc$',
    r'(^|/)migrations?/', r'\.sql$', r'(^|/)supabase/', r'drizzle',
    r'auth', r'session', r'middleware\.', r'billing', r'stripe', r'payment', r'webhook',
    r'secret', r'\.env', r'prompt',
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


def jobs(workflow: str) -> set[str]:
    """Check names a workflow file reports: each job's `name:`, else its id (a job with a matrix or an expression in
    its name reports other names and is left out)."""
    m = re.search(r'^jobs:\s*\n(.*)', workflow, re.S | re.M)
    if not m:
        return set()
    out: set[str] = set()
    for block in re.split(r'(?m)^(?=  [\w-]+:\s*$)', m.group(1)):
        head = re.match(r'  ([\w-]+):\s*$', block.split('\n', 1)[0])
        if not head or re.search(r'(?m)^    strategy:', block):
            continue
        name = re.search(r'(?m)^    name:[ \t]*(\S.*)$', block)
        label = name.group(1).strip().strip('\'"') if name else head.group(1)
        if '${{' not in label:
            out.add(label)
    return out


def workflows(repo: str, ref: str = 'main') -> dict[str, str]:
    """{path: text} of the workflow files on `ref`."""
    listing: list[Any] = maybe(f'repos/{repo}/contents/.github/workflows?ref={ref}') or []
    return {f['path']: api(f"repos/{repo}/contents/{f['path']}?ref={ref}", raw=True)
            for f in listing if f['name'].endswith(('.yml', '.yaml'))}


def produced(flows: dict[str, str]) -> set[str]:
    out: set[str] = set()
    for text in flows.values():
        out |= jobs(text)
    return out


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


def contexts(ruleset: Any) -> list[str]:
    got: list[Any] = dig(rule(ruleset, 'required_status_checks'), 'parameters', 'required_status_checks') or []
    return [c['context'] for c in got]


def ruleset_body(required: list[str], codeql: bool) -> dict[str, Any]:
    rules = [{'type': 'deletion'}, {'type': 'non_fast_forward'}, {'type': 'required_linear_history'},
             {'type': 'pull_request', 'parameters': {
                 'required_approving_review_count': 0, 'dismiss_stale_reviews_on_push': False,
                 'require_code_owner_review': False, 'require_last_push_approval': False,
                 'required_review_thread_resolution': False, 'allowed_merge_methods': ['squash']}},
             {'type': 'required_status_checks', 'parameters': {
                 'strict_required_status_checks_policy': True, 'do_not_enforce_on_create': False,
                 'required_status_checks': [{'context': c, 'integration_id': ACTIONS_APP} for c in required]}}]
    if not required:  # GitHub refuses an empty list: until a workflow on main runs one, PR + no force push only
        rules.pop(4)
    if codeql:
        rules.append({'type': 'code_scanning', 'parameters': {'code_scanning_tools': [
            {'tool': 'CodeQL', 'security_alerts_threshold': 'high_or_higher', 'alerts_threshold': 'errors'}]}})
    return {'name': RULESET, 'target': 'branch', 'enforcement': 'active', 'bypass_actors': [],
            'conditions': {'ref_name': {'include': ['~DEFAULT_BRANCH'], 'exclude': []}}, 'rules': rules}


def wanted_checks(flows: dict[str, str], current: Any, extra: Iterable[str] = ()) -> list[str]:
    """Required checks: what the ruleset already requires plus the standard four, each only when a workflow on main
    runs it (a required check nothing reports holds every PR forever)."""
    have = produced(flows)
    return [c for c in dict.fromkeys([*contexts(current), *STANDARD_CHECKS, *extra]) if c in have]


# ------------------------------------------------------------------ files the PR adds

def check_setup(tree: set[str], pkg: Any, kind: str, check_cmd: str | None) -> tuple[str, str]:
    if check_cmd:
        kit = 'pnpm' if 'pnpm-lock.yaml' in tree else 'npm' if 'package.json' in tree else 'script'
        return SETUP[kit][0], check_cmd
    if 'check' in (dig(pkg, 'scripts') or {}):
        return SETUP['pnpm' if 'pnpm-lock.yaml' in tree else 'npm']
    if 'scripts/check' in tree:
        return SETUP['script']
    raise SystemExit(f'no `check` found ({kind}): give --check-cmd, or add the repo\'s one check first '
                     '(engineering-standards "the one check command")')


def dependabot(tree: set[str]) -> str:
    """Weekly, grouped, a 7-day cooldown; patch updates in their own group (the gate merges those), minors and
    majors apart (they wait for the owner)."""
    eco = [e for e, marks in (('npm', ('package.json',)), ('pip', ('requirements.txt', 'pyproject.toml',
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
        'why': 'Repo workflow standard (engineering-standards skill): fix and refactor PRs, and Dependabot patch '
               'updates, merge without the owner when every required check is green on current main and a fresh '
               'reviewer passes them against their task; never one that touches the paths below. Read by Beacon\'s '
               'merge gate from main on GitHub; changing this file always needs the owner\'s merge.',
        'repo': repo, 'base': 'main', 'types': ['fix', 'refactor'], 'authors': [login],
        'min_checks': len(required), 'hours': [9, 21], 'per_day': 3, 'max_lines': 400, 'max_files': 30,
        'rollback': SHIP[kind][1], 'deny_paths': [*DEFAULT_DENY, *deny]}, indent=2) + '\n'


def how_we_ship(kind: str) -> str:
    ship, back = SHIP[kind]
    return ('\n## How we ship\n\n'
            'Every change is a short branch and one pull request into `main` (squash merge, branch deleted). '
            'The ruleset on `main` requires the checks to pass on an up-to-date branch: the one `check`, '
            '`PR title` (`type(scope): summary`), `PR size` (400 changed lines, lockfiles and generated files '
            'left out; the `big-ok` label for an exception) and `gitleaks`. '
            f'{ship}\n\n{back}\n')


def planned_files(repo: str, kind: str, main: dict[str, Any], gate: dict[str, Any]) -> dict[str, str]:
    """{path: text} the PR adds or changes; a file main already has stays its own (check reports its drift).
    `main`: tree (paths), pkg (package.json or None), readme; `gate`: login, required, deny, check_cmd."""
    tree, pkg, readme = main['tree'], main['pkg'], main['readme']
    out: dict[str, str] = {}
    names = {os.path.basename(p) for p in tree if p.startswith('.github/workflows/')}
    if 'check.yml' not in names and not main.get('has_check'):  # a repo's own CI job counts (flashletter's ci.yml)
        setup, cmd = check_setup(tree, pkg, kind, gate['check_cmd'])
        runner = 'macos-latest' if kind == 'ios' else 'ubuntu-latest'
        text = read('check.yml').replace('__RUNNER__', runner).replace('__SETUP__\n', setup).replace('__CHECK__', cmd)
        if kind == 'ios':  # macOS minutes count 10x: on release PRs (label `release`), main and nightly only
            text = text.replace('    runs-on:', "    if: github.event_name != 'pull_request' || "
                                "contains(github.event.pull_request.labels.*.name, 'release')\n    runs-on:", 1)
        out['.github/workflows/check.yml'] = text
    if 'pr-rules.yml' not in names:
        out['.github/workflows/pr-rules.yml'] = read('pr-rules.yml').replace('__SKIP__', LOCKFILES.replace('\\', '\\\\'))
    if 'gitleaks.yml' not in names:
        out['.github/workflows/gitleaks.yml'] = read('gitleaks.yml')
    if '.github/dependabot.yml' not in tree:
        out['.github/dependabot.yml'] = dependabot(tree)
    if '.agent/automerge.json' not in tree:
        out['.agent/automerge.json'] = automerge(repo, kind, gate['login'], gate['required'], gate['deny'])
    if '## How we ship' not in (readme or ''):
        out['README.md'] = (readme or f'# {repo.split("/")[1]}\n').rstrip('\n') + '\n' + how_we_ship(kind)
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
    """opts: check_cmd (the repo's check, else found), deny (extra gate regexes), require (extra required checks)."""
    opts = opts or {}
    check_cmd: str | None = opts.get('check_cmd')
    deny: list[str] = list(opts.get('deny') or [])
    require: list[str] = list(opts.get('require') or [])
    repo = checked(repo)
    info = api(f'repos/{repo}')
    public = info['visibility'] == 'public'
    if info['default_branch'] != 'main':
        raise SystemExit(f"{repo}: default branch is {info['default_branch']}; the standard's one branch is main")
    plan = [('repo settings: squash only, branch deleted after merge', f'repos/{repo}', 'PATCH', {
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
            codeql = codeql or what.startswith('CodeQL')
            say(f'set {what}')
        except GhError as e:
            say(f'NOT set {what}: {e}')
    main = api(f'repos/{repo}/git/ref/heads/main')['object']['sha']
    tree = {t['path'] for t in api(f'repos/{repo}/git/trees/{main}?recursive=1')['tree']}
    pkg = json.loads(maybe(f'repos/{repo}/contents/package.json?ref=main', raw=True) or 'null')
    readme = maybe(f'repos/{repo}/contents/README.md?ref=main', raw=True)
    flows = workflows(repo)
    current = main_ruleset(repo) if public else None
    required = wanted_checks(flows, current, require)
    login: str = dig(settings.CONFIG, 'repo_standard', 'agent_login') or api('user')['login']
    has_check = bool(produced(flows) - {TITLE, SIZE, LEAKS})
    files = planned_files(repo, kind, {'tree': tree, 'pkg': pkg, 'readme': readme, 'has_check': has_check},
                          {'login': login, 'required': required or STANDARD_CHECKS, 'deny': list(deny),
                           'check_cmd': check_cmd})
    if files:
        say(('would open' if dry else 'opened') + ' PR: ' + (', '.join(files) if dry else open_pr(repo, files)))
    if not public:
        say('unprotected: private repo, rulesets need GitHub Pro (owner\'s money call); the gate and pre-push guard it')
        return 0
    code = [c for c in required if c not in (TITLE, SIZE, LEAKS)]
    if required and not code:  # a lock with no code check passes broken code: name the repo's own job
        names = sorted(produced(flows) - {TITLE, SIZE, LEAKS})
        say(f"ruleset NOT written: no code check would be required; give --require with the repo's check job "
            f"(its workflows on main run: {', '.join(names) or 'none'})")
        return 1
    body = ruleset_body(required, codeql)
    if dry:
        say(f"would {'update' if current else 'create'} ruleset {RULESET}: requires {', '.join(required) or 'nothing yet'}")
        return 0
    if current:
        api(f"repos/{repo}/rulesets/{current['id']}", 'PUT', body)
    else:
        api(f'repos/{repo}/rulesets', 'POST', body)
    got = main_ruleset(repo)
    strict = dig(rule(got, 'required_status_checks'), 'parameters', 'strict_required_status_checks_policy')
    say(f"ruleset {got['name']} on main, read back: requires {', '.join(contexts(got)) or 'nothing yet'}, "
        f"up to date with main: {bool(strict)}, bypass: {len(dig(got, 'bypass_actors') or [])}")
    missing = [c for c in (TITLE, SIZE, LEAKS) if c not in required]
    missing += [] if set(required) - {TITLE, SIZE, LEAKS} else [CHECK]
    if missing:
        say(f"not required yet (no workflow on main runs them): {', '.join(missing)}; run apply again after the PR merges")
    return 0


# ------------------------------------------------------------------ drift

def drift(repo: str) -> list[str]:
    """What differs from the standard, one plain line each."""
    repo = checked(repo)
    info = api(f'repos/{repo}')
    flows = workflows(repo)
    have = produced(flows)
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
                              ('allow_rebase_merge', False), ('delete_branch_on_merge', True))
            if info.get(key) is not want]
    listed: list[Any] = api(f'repos/{repo}/branches?per_page=100') or []
    branches: set[str] = {b['name'] for b in listed}
    return out + [f'long-lived branch {b} (trunk-based: one main)'
                  for b in sorted(branches & {'dev', 'develop', 'staging'})]


def drift_files(repo: str, flows: dict[str, str], have: set[str], rules: Any) -> list[str]:
    out = [f'no workflow on main runs the "{c}" check' for c in (TITLE, SIZE, LEAKS) if c not in have]
    if CHECK not in have and not (have - {TITLE, SIZE, LEAKS}):
        out.append('no workflow on main runs the repo\'s check')
    out += [f'{p} still triggers on a dev branch' for p, t in flows.items() if re.search(r'branches:.*\bdev\b', t)]
    listed: list[Any] = dig(maybe(f'repos/{repo}/actions/workflows'), 'workflows') or []
    out += [f"{wf['path']} is {wf['state']} (GitHub turns off scheduled runs after 60 quiet days)"
            for wf in listed if wf['state'] != 'active' and wf['path'] in flows]
    if not any(re.search(r'(?m)^\s*schedule:', t) for t in flows.values()):
        out.append('no workflow runs nightly on main (a red main with nothing merged goes unseen)')
    if not rules:
        out.append('no .agent/automerge.json on main: nothing merges by itself')
    elif str(rules.get('repo', '')).lower() != repo.lower() or rules.get('base', 'main') != 'main':
        out.append('.agent/automerge.json names another repo or base')
    if 'cooldown' not in (maybe(f'repos/{repo}/contents/.github/dependabot.yml?ref=main', raw=True) or ''):
        out.append('no Dependabot config with a cooldown')
    if '## How we ship' not in (maybe(f'repos/{repo}/contents/README.md?ref=main', raw=True) or ''):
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
    return out


def drift_ruleset(rs: Any, have: set[str], rules: Any) -> list[str]:
    if not rs:
        return ['no active ruleset on main']
    inc = rs['conditions']['ref_name']['include']
    out: list[str] = [] if inc in (['~DEFAULT_BRANCH'], ['refs/heads/main']) else [
        f"ruleset {rs['name']} covers {', '.join(inc)}, not main alone"]
    out += [f"ruleset {rs['name']} has bypass actors"] if rs.get('bypass_actors') else []
    out += [f'ruleset lacks {kind}' for kind in ('deletion', 'non_fast_forward', 'pull_request',
                                                 'required_status_checks') if not rule(rs, kind)]
    methods = dig(rule(rs, 'pull_request'), 'parameters', 'allowed_merge_methods') or ['squash']
    out += [] if methods == ['squash'] else [f'ruleset allows merge methods {methods}, should be squash only']
    rsc: dict[str, Any] = dig(rule(rs, 'required_status_checks'), 'parameters') or {}
    out += ['required checks need not be up to date with main (strict is off)'] if rsc and not rsc.get(
        'strict_required_status_checks_policy') else []
    req = contexts(rs)
    out += [f'ruleset requires "{c}" but no workflow on main runs it: every PR waits forever' for c in req if c not in have]
    out += [f'"{c}" runs but the ruleset does not require it' for c in STANDARD_CHECKS if c in have and c not in req]
    out += [] if set(req) - {TITLE, SIZE, LEAKS} else ['the ruleset requires no code check (the repo\'s one check)']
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
        except GhError as e:
            report[repo] = [f'not checked: {e}']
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
        except GhError as e:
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
    c = sub.add_parser('check')
    c.add_argument('repo', nargs='?')
    c.add_argument('--all', action='store_true')
    c.add_argument('--json', action='store_true')
    c.add_argument('--report', metavar='TASK', help='nightly: note new and fixed drift on this task')
    args = p.parse_args(argv)
    if args.cmd == 'apply':
        return apply(args.repo, args.type, {'check_cmd': args.check_cmd, 'deny': args.deny, 'require': args.require},
                     args.dry_run)
    if not args.repo and not args.all:
        p.error('check: give OWNER/REPO or --all')
    repos = own_repos() if args.all else [args.repo]
    return report(repos, args.report) if args.report else check(repos, args.json)


if __name__ == '__main__':
    sys.exit(main())
