# pyright: strict
"""A new repo's merge path, set up with its first commit: CI that runs the repo's one `check`, and the
`.agent/automerge.json` that lets Beacon's merge gate (`task-agent sync-prs`) land the PRs agents hand over.

Without both, a finished PR in a new repo waits forever (task 2480, 2026-12-14: 34 repos had no merge path and the
open-PR pile grew by ~15 a day). `tasks merge-path` runs this from the repo's folder; the engineering-standards
skill's new-repo step calls it right after `gh repo create`, so the files are in the first commit on `main`, which is
also the only place the gate reads rules from.

The rules written here are deliberately narrow (a few small PRs a day, in working hours, nothing that touches the
checks, the gate's own files, auth, keys, money, dependencies or the database shape); a repo loosens them later by a
PR a person merges, since `.agent/` is itself denied."""
import json
import os
import re
import subprocess
from typing import Any, cast

RULES_FILE = os.path.join('.agent', 'automerge.json')
WORKFLOW_FILE = os.path.join('.github', 'workflows', 'check.yml')
JOB = 'check'  # the CI job's name and so its check's name (`min_checks` counts it; branch rules require it)

# The gate's own files, every check and its configuration, dependencies, auth, keys, money and the database shape:
# a PR touching any of these waits for a person, whatever the reviewer says.
DENY_PATHS = [
    r'^\.agent/', r'^\.github/', r'^\.claude/', r'^\.husky/', r'^\.githooks/', r'^\.cursor/',
    r'(^|/)CLAUDE\.md$', r'(^|/)AGENTS\.md$', r'(^|/)\.pre-commit-config\.ya?ml$',
    r'^scripts/check', r'(^|/)Makefile$', r'baseline', r'ratchet',
    r'package(-lock)?\.json$', r'pnpm-(lock|workspace)\.yaml$', r'yarn\.lock$', r'^\.npmrc$', r'^\.nvmrc$',
    r'(^|/)pyproject\.toml$', r'^requirements', r'(^|/)uv\.lock$', r'(^|/)setup\.cfg$', r'(^|/)tox\.ini$',
    r'(^|/)pytest\.ini$', r'(^|/)conftest\.py$', r'pyrightconfig', r'(^|/)\.?ruff(\.strict)?\.toml$',
    r'tsconfig', r'biome', r'jscpd', r'knip', r'(^|/)\.?eslint(rc|ignore|\.config)', r'(^|/)\.prettier',
    r'(^|/)\.lintstagedrc',
    r'(^|/)vite\.config', r'mypy\.ini$', r'(^|/)\.flake8$', r'(^|/)\.pylintrc$',
    r'(^|/)\.stylelintrc', r'(^|/)lefthook', r'sonar-project', r'(^|/)\.(c8|nyc)rc',
    r'(^|/)(vitest|playwright|jest)\.(config|workspace|setup)', r'(^|/)\.coveragerc$',
    r'^\.gitleaks', r'\.env', r'auth', r'secret', r'session', r'middleware\.', r'billing', r'stripe', r'payment',
    r'webhook', r'^migrations/', r'^supabase/', r'drizzle', r'prisma', r'\.sql$',
    r'(^|/)(vercel|netlify|wrangler|fly)\.(json|toml)$', r'(^|/)Dockerfile$',
]
# Added lines (outside tests) that change the database shape, delete data, handle keys or silence a check.
DENY_PATCH = [
    r'ALTER\s+TABLE', r'(CREATE|DROP)\s+(TABLE|VIEW|TRIGGER|(UNIQUE\s+)?INDEX)', r'DROP\s+COLUMN', r'DELETE\s+FROM',
    r'\bUPDATE\s+\w+\s+SET\b', r'\bTRUNCATE\b', r'shutil\.rmtree', r'\bos\.(remove|unlink|rmdir)\(',
    r'secrets\s+(get|set)', r'Authorization', r'\bBearer\b', r'compare_digest',
    r'(?-i:\b[A-Z0-9_]*(TOKEN|SECRET|PASSWORD|PRIVATE_KEY|API_KEY|_KEY)[A-Z0-9_]*\b)',
    r'@ts-(ignore|nocheck|expect-error)|eslint-disable|#\s*noqa|type:\s*ignore|pyright:\s*(ignore|basic)|biome-ignore',
    r'ruff:\s*noqa|pragma:\s*no\s*cover|mypy:\s*ignore|pylint:\s*disable|istanbul\s+ignore|c8\s+ignore',
]
# Removed lines that were a key or auth check.
DENY_REMOVED = [r'compare_digest', r'Authorization', r'\bBearer\b', r'_TOKEN\b', r'secrets\s+(get|set)']

# Pinned to commit SHAs (a tag can be moved to other code), the same pins as Beacon's own CI.
CHECKOUT = 'actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1  # v7.0.1'
SETUP_PYTHON = 'actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0  # v7.1.0'
SETUP_NODE = 'actions/setup-node@949feb2413d6458794dcd2491c4babbbce0c15c1  # v7.1.0'


def rules_for(slug: str, author: str, base: str = 'main') -> dict[str, Any]:
    """The rules file for a new repo `owner/name`: the gate reads exactly these keys (client/task-agent)."""
    return {
        'why': ('Set up with the repo (Beacon `tasks merge-path`): PRs an unattended agent run opened, or a session '
                'handed over with `tasks ready`, merge when every check is green on current base and a fresh reviewer '
                'passes them against their task; a few small ones a day, in working hours, never one that touches the '
                'paths below, adds the lines below, takes lines out of a test or says BREAKING CHANGE; one reverted '
                'merge stops it. Auth, keys, money, dependencies, the checks and the database shape stay for a person. '
                'Changing this file always needs a person\'s merge.'),
        'repo': slug,
        'types': ['*'],
        'per_day': 3,
        'max_lines': 400,
        'max_files': 30,
        'hours': [9, 21],
        'base': base,
        'authors': [author],
        'min_checks': 1,  # the one `check` job written below; raise it when CI grows
        'rollback': 'Rollback: git revert this squash commit on the base branch. Merged by the agent under the repo\'s '
                    'merge path (.agent/automerge.json).',
        'deny_paths': DENY_PATHS,
        'deny_patch': DENY_PATCH,
        'deny_removed': DENY_REMOVED,
    }


def _read(path: str) -> str | None:
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def check_steps(repo_dir: str) -> list[str] | None:
    """The CI steps that set up and run the repo's one `check`, found the engineering-standards way: `scripts/check`,
    else `npm run check` (package.json), else `make check`. None when the repo has no check yet."""
    def has(name: str) -> bool:
        return os.path.exists(os.path.join(repo_dir, name))
    pkg = _read(os.path.join(repo_dir, 'package.json'))
    try:
        scripts: object = json.loads(pkg).get('scripts') if pkg else None
    except (ValueError, AttributeError):  # not JSON, or not an object
        scripts = None
    npm_check = isinstance(scripts, dict) and 'check' in scripts
    make_check = re.search(r'^check\s*:', _read(os.path.join(repo_dir, 'Makefile')) or '', re.M)
    if has('scripts/check'):
        if not os.access(os.path.join(repo_dir, 'scripts', 'check'), os.X_OK):
            raise ValueError('scripts/check is not executable: `chmod +x scripts/check` (CI runs it as a program)')
        run = 'scripts/check'
    elif npm_check:
        run = 'pnpm run check' if has('pnpm-lock.yaml') else 'npm run check'
    elif make_check:
        run = 'make check'
    else:
        return None
    steps = [f'      - uses: {CHECKOUT}', '        with:', '          persist-credentials: false']
    if has('pyproject.toml') or has('requirements.txt'):
        steps += [f'      - uses: {SETUP_PYTHON}', '        with:', "          python-version: '3.12'"]
        # The check's tools (ruff, pyright, pytest) come from the repo's own pins; a fresh runner has none of them.
        if has('requirements-dev.txt'):
            steps += ['      - run: python -m pip install -r requirements-dev.txt']
        elif has('requirements.txt'):
            steps += ['      - run: python -m pip install -r requirements.txt']
        else:
            steps += ['      - run: python -m pip install -e ".[dev]" || python -m pip install -e .']
    if pkg is not None:
        steps += [f'      - uses: {SETUP_NODE}', '        with:', "          node-version: '24'"]
        if has('pnpm-lock.yaml'):
            steps += ['      - run: corepack enable', '      - run: pnpm install --frozen-lockfile']
        elif has('package-lock.json'):
            steps += ['      - run: npm ci']
        else:
            steps += ['      - run: npm install']
    return [*steps, f'      - run: {run}']


def workflow(steps: list[str], base: str = 'main') -> str:
    """The CI workflow around those steps: every push and PR, read-only token, a newer push cancels the older run."""
    return '\n'.join([
        'name: CI',
        'on:',
        '  push:',
        f'    branches: [{base}]  # a PR branch runs once, as the PR',
        '  pull_request:',
        '',
        'permissions:',
        '  contents: read',
        '',
        'concurrency:',
        '  group: ci-${{ github.ref }}',
        '  cancel-in-progress: true',
        '',
        '# The repo\'s one `check`, the same command the pre-push hook runs. Beacon\'s merge gate counts this job.',
        'jobs:',
        f'  {JOB}:',
        '    runs-on: ubuntu-latest',
        '    timeout-minutes: 20',
        '    steps:',
        *steps,
        '',
    ])


def origin_slug(repo_dir: str) -> str | None:
    """`owner/name` of the checkout's GitHub origin, else None."""
    r = subprocess.run(['git', '-C', repo_dir, 'remote', 'get-url', 'origin'], capture_output=True, text=True,
                       timeout=30, check=False)
    m = re.search(r'github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$', r.stdout.strip()) if r.returncode == 0 else None
    return m.group(1) if m else None


def write_files(repo_dir: str, slug: str, author: str, base: str = 'main',
                force: bool = False) -> tuple[list[str], list[str]]:
    """Write the workflow and the rules file. Returns (written, problems): an existing file is kept unless `force`
    (a repo's own CI or rules are never replaced by surprise). ValueError when the repo has no check to run."""
    steps = check_steps(repo_dir)
    if steps is None:
        raise ValueError('no `check` command yet (scripts/check, an npm "check" script or a Makefile `check:` '
                         'target): add the one check first (engineering-standards skill), then run this again')
    written: list[str] = []
    problems: list[str] = []
    for name, text in ((WORKFLOW_FILE, workflow(steps, base)), (RULES_FILE, json.dumps(rules_for(slug, author, base),
                                                                                  indent=2) + '\n')):
        path = os.path.join(repo_dir, name)
        if os.path.exists(path) and not force:
            problems.append(f'{name} already exists: kept (--force replaces it)')
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)
        written.append(name)
    return written, problems


def protect(slug: str, base: str = 'main') -> str:
    """Branch rules on GitHub: a PR into `base` needs the `check` job green. GitHub refuses them on private repos of
    a free plan; the gate checks green CI itself, so a refusal is reported, never fatal. Returns '' or the reason."""
    body = json.dumps({'required_status_checks': {'strict': False, 'contexts': [JOB]}, 'enforce_admins': False,
                       'required_pull_request_reviews': None, 'restrictions': None})
    r = subprocess.run(['gh', 'api', '-X', 'PUT', f'repos/{slug}/branches/{base}/protection', '--input', '-'],
                       input=body, capture_output=True, text=True, timeout=60, check=False)
    if r.returncode == 0:
        return ''
    try:
        said: object = json.loads(r.stdout)
    except ValueError:
        said = None
    message: object = cast(dict[str, object], said).get('message') if isinstance(said, dict) else None
    return str(message or r.stderr or r.stdout).strip()[:200]


def push_problem() -> str:
    """'' unless the GitHub login here is a classic token without the `workflow` scope: GitHub then refuses every
    push that adds or changes a file under .github/workflows (found on the agents' box, 2026-12-14), so the CI this
    writes must be pushed from a login that has it. A fine-grained token lists no scopes: not judged here."""
    r = subprocess.run(['gh', 'api', '-i', 'user'], capture_output=True, text=True, timeout=60, check=False)
    m = re.search(r'^x-oauth-scopes:(.*)$', r.stdout, re.I | re.M) if r.returncode == 0 else None
    if not m or not m.group(1).strip():
        return ''
    scopes = {x.strip() for x in m.group(1).split(',')}
    return '' if 'workflow' in scopes else ('this GitHub login lacks the `workflow` scope, so GitHub refuses a push '
                                            'of the CI file: push it from a login that has it (`gh auth refresh -s '
                                            'workflow` there)')
