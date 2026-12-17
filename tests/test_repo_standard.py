"""scripts/repo_standard.py: the repo workflow standard applied to a repo and its drift reported, against a fake GitHub."""
import importlib.util
import json
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location('repo_standard', os.path.join(ROOT, 'scripts', 'repo_standard.py'))
if _spec is None or _spec.loader is None:
    raise ImportError('scripts/repo_standard.py did not load')
rs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rs)

REPO = 'owner/app'
REAL_RUN = rs.run
CI = 'name: ci\non: [pull_request]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps: []\n'


class FakeGitHub:
    """Answers `gh api -X METHOD PATH` from a dict; every write is recorded."""

    def __init__(self, visibility='public'):
        self.calls, self.files, self.rulesets, self.pushed = [], {}, {}, {}
        self.repo = {'visibility': visibility, 'default_branch': 'main', 'allow_squash_merge': True,
                     'allow_merge_commit': True, 'allow_rebase_merge': True, 'delete_branch_on_merge': False}

    def __call__(self, args, stdin=None):
        if args[0] == 'repo':
            return json.dumps([{'nameWithOwner': REPO, 'pushedAt': '2999-01-01T00:00:00Z'}])
        raw = 'Accept: application/vnd.github.raw' in args
        args = [a for a in args if a not in ('-H', 'Accept: application/vnd.github.raw', '--input', '-')]
        method, path = args[2], args[3]
        body = json.loads(stdin) if stdin else None
        self.calls.append((method, path, body))
        if method == 'GET' and not raw and path.split('?')[0] in self.files and '/contents/' in path:
            return json.dumps({'sha': 'old'})  # the file's metadata, not its text
        return self.answer(method, path.split('?')[0], body)

    def answer(self, method, path, body):
        base = f'repos/{REPO}'
        if method == 'GET' and path in self.files:
            return self.files[path]
        if path.startswith(f'{base}/rulesets'):
            return self.ruleset(method, path, body)
        if path == base and method == 'PATCH':
            self.repo.update(body)
        fixed = {
            'user': {'login': 'agent'}, base: self.repo,
            f'{base}/git/ref/heads/main': {'object': {'sha': 'abc'}},
            f'{base}/git/trees/abc': {'tree': [{'path': p.split('/contents/')[1]} for p in self.files if '/contents/' in p]},
            f'{base}/contents/.github/workflows': [{'path': p.split('/contents/')[1], 'name': p.rsplit('/', 1)[1]}
                                                   for p in self.files if '/contents/.github/workflows/' in p],
            f'{base}/branches': [{'name': 'main'}],
        }
        if path == f'{base}/pulls' and method == 'POST':
            return json.dumps({'html_url': f'https://github.com/{REPO}/pull/1'})
        if path in fixed:
            return json.dumps(fixed[path])
        if method != 'GET':
            return '{}'
        raise rs.GhError('HTTP 404: Not Found')

    def ruleset(self, method, path, body):
        if path.endswith('/rulesets'):
            if method == 'POST':
                self.rulesets[1] = dict(body, id=1)
            return json.dumps([{'id': i} for i in self.rulesets])
        rid = int(path.rsplit('/', 1)[1])
        if method == 'PUT':
            self.rulesets[rid] = dict(body, id=rid)
        return json.dumps(self.rulesets[rid])

    def wrote(self, path):
        return [self.pushed[path]] if path in self.pushed else []


class Jobs(unittest.TestCase):
    def test_names_and_ids(self):
        flow = ('on: push\njobs:\n  check:\n    name: check\n    runs-on: x\n  lint:\n    runs-on: x\n'
                '  title:\n    name: "PR title"\n  m:\n    strategy:\n      matrix: {}\n')
        self.assertEqual(rs.jobs(flow), {'check', 'lint', 'PR title'})

    def test_lockfiles_never_count_and_code_does(self):
        import re
        for path in ('package-lock.json', 'web/pnpm-lock.yaml', 'uv.lock', 'src/api.generated.ts'):
            self.assertTrue(re.search(rs.LOCKFILES, path), path)
        self.assertFalse(re.search(rs.LOCKFILES, 'src/lock.ts'))


class Apply(unittest.TestCase):
    def setUp(self):
        self.gh = FakeGitHub()
        self.gh.files[f'repos/{REPO}/contents/package.json'] = json.dumps({'scripts': {'check': 'vitest'}})
        self.gh.files[f'repos/{REPO}/contents/README.md'] = '# app\n'
        rs.run = self.gh
        self.addCleanup(setattr, rs, 'run', REAL_RUN)
        real_push = rs.push_branch
        rs.push_branch = lambda repo, files: self.gh.pushed.update(files)
        self.addCleanup(setattr, rs, 'push_branch', real_push)
        self.out = []

    def apply(self, **kw):
        return rs.apply(REPO, 'web', say=self.out.append, **kw)

    def test_settings_lock_and_pr(self):
        self.apply()
        self.assertEqual(self.gh.repo['allow_merge_commit'], False)
        self.assertEqual(self.gh.repo['delete_branch_on_merge'], True)
        self.assertEqual(self.gh.repo['security_and_analysis']['secret_scanning_push_protection'], {'status': 'enabled'})
        self.assertIn(('PUT', f'repos/{REPO}/actions/permissions/fork-pr-contributor-approval',
                       {'approval_policy': 'all_external_contributors'}), self.gh.calls)
        check = self.gh.wrote('.github/workflows/check.yml')[0]
        self.assertIn('run: npm run check', check)
        self.assertIn('schedule:', check)  # the nightly run on main
        gate = json.loads(self.gh.wrote('.agent/automerge.json')[0])
        self.assertEqual((gate['repo'], gate['authors'], gate['min_checks']), (REPO, ['agent'], 4))
        self.assertIn(r'^\.github/', gate['deny_paths'])
        readme = self.gh.wrote('README.md')[0]
        self.assertIn('## How we ship', readme)
        self.assertIn('Roll back', readme)
        deps = self.gh.wrote('.github/dependabot.yml')[0]
        self.assertIn('cooldown', deps)
        self.assertIn('update-types: [patch]', deps)  # patches apart from minors: only those merge alone

    def test_ruleset_requires_only_checks_main_runs(self):
        self.gh.files[f'repos/{REPO}/contents/.github/workflows/check.yml'] = read('check.yml').replace('__SETUP__\n', '')
        self.apply()
        ruleset = self.gh.rulesets[1]
        req = next(r for r in ruleset['rules'] if r['type'] == 'required_status_checks')['parameters']
        self.assertEqual([c['context'] for c in req['required_status_checks']], ['check'])
        self.assertTrue(req['strict_required_status_checks_policy'])
        self.assertEqual(ruleset['bypass_actors'], [])
        self.assertEqual(ruleset['conditions']['ref_name']['include'], ['~DEFAULT_BRANCH'])
        self.assertTrue(any('run apply again' in line for line in self.out))

    def test_no_check_yet_means_no_empty_required_list(self):
        self.apply()
        self.assertFalse([r for r in self.gh.rulesets[1]['rules'] if r['type'] == 'required_status_checks'])

    def test_existing_files_are_kept(self):
        self.gh.files[f'repos/{REPO}/contents/.github/dependabot.yml'] = 'version: 2\n'
        self.gh.files[f'repos/{REPO}/contents/README.md'] = '# app\n\n## How we ship\nours\n'
        self.apply()
        self.assertEqual(self.gh.wrote('.github/dependabot.yml'), [])
        self.assertEqual(self.gh.wrote('README.md'), [])

    def test_a_repos_own_ci_job_is_its_check(self):
        del self.gh.files[f'repos/{REPO}/contents/package.json']  # no `check` script: it would refuse otherwise
        self.gh.files[f'repos/{REPO}/contents/.github/workflows/ci.yml'] = CI
        self.apply()
        self.assertEqual(self.gh.wrote('.github/workflows/check.yml'), [])
        self.assertTrue(self.gh.wrote('.github/workflows/gitleaks.yml'))

    def test_no_lock_without_a_code_check(self):
        self.gh.files[f'repos/{REPO}/contents/.github/workflows/pr-rules.yml'] = read('pr-rules.yml')
        self.gh.files[f'repos/{REPO}/contents/.github/workflows/ci.yml'] = CI.replace('test:', 'build:')
        self.assertEqual(self.apply(), 1)
        self.assertEqual(self.gh.rulesets, {})
        self.assertIn('--require', self.out[-1])
        self.out.clear()
        self.assertEqual(self.apply(opts={'require': ['build']}), 0)
        req = next(r for r in self.gh.rulesets[1]['rules'] if r['type'] == 'required_status_checks')['parameters']
        self.assertEqual([c['context'] for c in req['required_status_checks']], ['PR title', 'PR size', 'build'])

    def test_private_repo_gets_no_ruleset(self):
        self.gh.repo['visibility'] = 'private'
        self.apply()
        self.assertEqual(self.gh.rulesets, {})
        self.assertTrue(any(line.startswith('unprotected') for line in self.out))

    def test_dry_run_writes_nothing(self):
        self.apply(dry=True)
        self.assertEqual([c for c in self.gh.calls if c[0] != 'GET'], [])

    def test_no_check_command_refuses(self):
        del self.gh.files[f'repos/{REPO}/contents/package.json']
        with self.assertRaises(SystemExit):
            self.apply()


class Drift(unittest.TestCase):
    def setUp(self):
        self.gh = FakeGitHub()
        rs.run = self.gh
        self.addCleanup(setattr, rs, 'run', REAL_RUN)

    def test_fresh_repo_lists_every_gap(self):
        lines = rs.drift(REPO)
        self.assertIn('setting allow_merge_commit is True, should be False', lines)
        self.assertIn('no active ruleset on main', lines)
        self.assertIn('no .agent/automerge.json on main: nothing merges by itself', lines)

    def test_applied_repo_matches(self):
        for name in ('check.yml', 'pr-rules.yml', 'gitleaks.yml'):
            self.gh.files[f'repos/{REPO}/contents/.github/workflows/{name}'] = read(name)
        self.gh.files[f'repos/{REPO}/contents/.github/dependabot.yml'] = rs.dependabot({'package.json'})
        self.gh.files[f'repos/{REPO}/contents/README.md'] = rs.how_we_ship('web')
        self.gh.files[f'repos/{REPO}/contents/.agent/automerge.json'] = rs.automerge(REPO, 'web', 'a', rs.STANDARD_CHECKS, [])
        self.gh.files[f'repos/{REPO}/actions/permissions/fork-pr-contributor-approval'] = json.dumps(
            {'approval_policy': 'all_external_contributors'})
        rs.apply(REPO, 'web', say=lambda _: None)
        self.assertEqual(rs.drift(REPO), [])

    def test_required_check_nothing_runs(self):
        self.gh.rulesets[1] = dict(rs.ruleset_body(['check', 'e2e'], False), id=1)
        self.gh.files[f'repos/{REPO}/contents/.github/workflows/ci.yml'] = CI
        lines = rs.drift(REPO)
        self.assertIn('ruleset requires "e2e" but no workflow on main runs it: every PR waits forever', lines)

    def test_private_is_unprotected(self):
        self.gh.repo['visibility'] = 'private'
        self.assertEqual(rs.drift(REPO)[0], 'unprotected: private repo, rulesets need GitHub Pro')

    def test_only_plain_repo_names(self):
        for bad in ('owner/app;rm', '../x', '-X/y', 'owner/app/extra'):
            with self.assertRaises(SystemExit):
                rs.drift(bad)

    def test_check_exit_code(self):
        out = []
        self.assertEqual(rs.check([REPO], say=out.append), 1)
        self.assertTrue(out[0].startswith(REPO))


class Report(unittest.TestCase):
    def test_notes_only_new_and_fixed_drift(self):
        import tempfile
        gh = FakeGitHub()
        rs.run = gh
        self.addCleanup(setattr, rs, 'run', REAL_RUN)
        notes = []
        real = rs.run_tasks
        rs.run_tasks = lambda args, text: notes.append((args, text))
        self.addCleanup(setattr, rs, 'run_tasks', real)
        real_state = rs.STATE
        rs.STATE = os.path.join(tempfile.mkdtemp(), 'drift.json')
        self.addCleanup(setattr, rs, 'STATE', real_state)
        self.assertEqual(rs.report([REPO], '9', say=lambda _: None), 0)
        self.assertIn('no active ruleset on main', notes[0][1].splitlines()[1])
        self.assertEqual(len(notes[0][1].splitlines()), 2)  # one line per repo
        self.assertEqual(notes[0][0], ['note', '9', '-'])  # the text goes in on stdin
        rs.report([REPO], '9', say=lambda _: None)
        self.assertEqual(len(notes), 1)  # nothing changed: no second note
        gh.repo['allow_merge_commit'] = False
        rs.report([REPO], '9', say=lambda _: None)
        self.assertEqual(notes[1][1].splitlines()[1], '✅ owner/app: fixed: setting allow_merge_commit is True, should be False')


def read(name):
    with open(os.path.join(rs.TEMPLATES, name), encoding='utf-8') as f:
        return f.read()


if __name__ == '__main__':
    unittest.main()
