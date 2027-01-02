"""scripts/repo_standard.py: the repo workflow standard applied to a repo and its drift reported, against a fake GitHub."""
import importlib.util
import json
import os
import unittest
from unittest import mock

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
        self.calls, self.files, self.rulesets, self.pushed, self.prs = [], {}, {}, {}, []
        self.codeql = 'not-configured'
        self.scanned = True  # default setup's first analysis lands as soon as it is configured
        self.repo = {'visibility': visibility, 'default_branch': 'main', 'allow_squash_merge': True,
                     'allow_merge_commit': True, 'allow_rebase_merge': True, 'delete_branch_on_merge': False}

    def code_scanning(self, method, path, body):
        """CodeQL default setup: its state, its own setup run (ends only when `scanned`), its analyses."""
        if path == 'code-scanning/default-setup':
            self.codeql = body['state'] if method == 'PATCH' and self.codeql != 'stuck' else self.codeql
            return json.dumps({'state': self.codeql})
        if path.startswith('actions/runs'):
            done = self.codeql == 'configured' and self.scanned
            return json.dumps({'workflow_runs': [{'path': 'dynamic/github-code-scanning/codeql',
                                                  'status': 'completed' if done else 'in_progress'}]})
        return json.dumps([{'tool': {'name': 'CodeQL'}}] if self.codeql == 'configured' else [])

    def report(self, *names, prs=3):
        """The last `prs` pull requests each had these checks reported by GitHub Actions."""
        self.prs = [{'user': {'login': 'agent'}, 'head': {'sha': f'h{i}'}, 'checks': list(names)} for i in range(prs)]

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
        if path.startswith((f'{base}/code-scanning/', f'{base}/actions/runs')):
            return self.code_scanning(method, path.removeprefix(f'{base}/'), body)
        if path == f'{base}/readme':
            got = [t for p, t in self.files.items() if p.lower().endswith('/contents/readme.md')]
            if got:
                return got[0]
        if path.startswith(f'{base}/commits/') and path.endswith('/check-runs'):
            sha = path.split('/')[-2]
            pr = next(p for p in self.prs if p['head']['sha'] == sha)
            return json.dumps({'check_runs': [{'name': n} for n in pr['checks']]})
        fixed = {
            'user': {'login': 'agent'}, base: self.repo,
            f'{base}/git/ref/heads/main': {'object': {'sha': 'abc'}},
            f'{base}/git/trees/abc': {'tree': [{'path': p.split('/contents/')[1]} for p in self.files if '/contents/' in p]},
            f'{base}/contents/.github/workflows': [{'path': p.split('/contents/')[1], 'name': p.rsplit('/', 1)[1]}
                                                   for p in self.files if '/contents/.github/workflows/' in p],
            f'{base}/branches': [{'name': 'main'}],
            f'{base}/pulls': self.prs,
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

    def writes(self):
        return [c for c in self.calls if c[0] != 'GET']


def required(ruleset):
    got = next((r for r in ruleset['rules'] if r['type'] == 'required_status_checks'), None)
    return [c['context'] for c in got['parameters']['required_status_checks']] if got else []


class Patterns(unittest.TestCase):
    def test_lockfiles_never_count_and_code_does(self):
        import re
        for path in ('package-lock.json', 'web/pnpm-lock.yaml', 'uv.lock', 'src/api.generated.ts'):
            self.assertTrue(re.search(rs.LOCKFILES, path), path)
        self.assertFalse(re.search(rs.LOCKFILES, 'src/lock.ts'))

    def test_a_dev_trigger_in_either_yaml_form(self):
        self.assertTrue(rs.dev_trigger('on:\n  push:\n    branches: [main, dev]\n'))
        self.assertTrue(rs.dev_trigger('on:\n  push:\n    branches:\n      - main\n      - dev\n'))
        self.assertFalse(rs.dev_trigger('on:\n  push:\n    branches:\n      - main\n      - devtools\n'))


class Apply(unittest.TestCase):
    def setUp(self):
        self.gh = FakeGitHub()
        self.gh.files[f'repos/{REPO}/contents/package.json'] = json.dumps({'scripts': {'check': 'vitest'}})
        self.gh.files[f'repos/{REPO}/contents/package-lock.json'] = '{}'
        self.gh.files[f'repos/{REPO}/contents/README.md'] = '# app\n'
        rs.run = self.gh
        self.addCleanup(setattr, rs, 'run', REAL_RUN)
        real_push = rs.push_branch
        rs.push_branch = lambda repo, files: self.gh.pushed.update(files)
        self.addCleanup(setattr, rs, 'push_branch', real_push)
        real_probe = rs.can_push
        rs.can_push = lambda repo: None
        self.addCleanup(setattr, rs, 'can_push', real_probe)
        real_sleep = rs.SLEEP
        rs.SLEEP = lambda _: None
        self.addCleanup(setattr, rs, 'SLEEP', real_sleep)
        self.out = []

    def apply(self, kind='web', **kw):
        return rs.apply(REPO, kind, say=self.out.append, **kw)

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
        self.assertIn('node-version: lts/*', check)  # package.json names no Node version
        gate = json.loads(self.gh.wrote('.agent/automerge.json')[0])
        self.assertEqual((gate['repo'], gate['kind'], gate['authors'], gate['min_checks']), (REPO, 'web', ['agent'], 4))
        self.assertEqual(gate['dependabot'], {'merge': 'patch', 'max_lines': 5000})
        self.assertIn(r'^\.github/', gate['deny_paths'])
        readme = self.gh.wrote('README.md')[0]
        self.assertIn('## How we ship', readme)
        self.assertIn('Roll back', readme)
        deps = self.gh.wrote('.github/dependabot.yml')[0]
        self.assertIn('cooldown', deps)
        self.assertIn('update-types: [patch]', deps)  # patches apart from minors: only those merge alone

    def test_ruleset_requires_only_checks_recent_prs_reported(self):
        self.gh.files[f'repos/{REPO}/contents/.github/workflows/check.yml'] = read('check.yml')
        self.gh.report('check', 'deploy')
        self.gh.prs[0]['checks'].append('PR title')  # on one PR only (a paths filter): never required
        self.apply()
        ruleset = self.gh.rulesets[1]
        self.assertEqual(required(ruleset), ['check'])
        req = next(r for r in ruleset['rules'] if r['type'] == 'required_status_checks')['parameters']
        self.assertTrue(req['strict_required_status_checks_policy'])
        self.assertEqual(ruleset['bypass_actors'], [])
        self.assertEqual(ruleset['conditions']['ref_name']['include'], ['~DEFAULT_BRANCH'])
        self.assertTrue(any('run apply again' in line for line in self.out))

    def test_no_check_yet_means_no_empty_required_list(self):
        self.apply()
        self.assertEqual(required(self.gh.rulesets[1]), [])

    def test_codeql_rule_only_once_default_setup_is_configured(self):
        self.apply()
        self.assertTrue(any(r['type'] == 'code_scanning' for r in self.gh.rulesets[1]['rules']))
        self.gh.rulesets.clear()
        self.gh.codeql = 'stuck'
        self.apply()
        self.assertFalse(any(r['type'] == 'code_scanning' for r in self.gh.rulesets[1]['rules']))
        self.assertTrue(any('CodeQL not configured yet' in line for line in self.out))

    def test_codeql_rule_waits_for_the_setup_run_not_just_a_scan(self):
        # PRs opened before default setup's own run ends get no CodeQL scan, though 'configured' and a first
        # analysis are already there (tuxie#7 2026-12-18, iDontVapeApp#83 2026-12-19)
        self.gh.scanned = False
        self.apply()
        self.assertFalse(any(r['type'] == 'code_scanning' for r in self.gh.rulesets[1]['rules']))
        self.assertTrue(any('CodeQL not configured yet' in line for line in self.out))

    def test_an_open_review_comment_blocks_a_merge_even_where_the_old_ruleset_said_no(self):
        old = {'rules': [{'type': 'pull_request', 'parameters': {'required_review_thread_resolution': False}}]}
        for current in (None, old):
            got = next(r for r in rs.ruleset_body([], False, current)['rules'] if r['type'] == 'pull_request')
            self.assertIs(got['parameters']['required_review_thread_resolution'], True)
        body = rs.ruleset_body(['check'], False)
        said = 'an open review comment does not block a merge (run apply)'
        self.assertNotIn(said, rs.drift_ruleset(body, {'check'}, None))
        next(r for r in body['rules'] if r['type'] == 'pull_request')['parameters']['required_review_thread_resolution'] = False
        self.assertIn(said, rs.drift_ruleset(body, {'check'}, None))

    def test_an_existing_ruleset_keeps_what_the_standard_does_not_manage(self):
        self.gh.report('check')
        self.gh.rulesets[5] = dict(rs.ruleset_body([], False), id=5, name='protect main', bypass_actors=[{'x': 1}],
                                   rules=[{'type': 'required_signatures'},
                                          {'type': 'required_status_checks', 'parameters': {
                                              'strict_required_status_checks_policy': False,
                                              'required_status_checks': [{'context': 'Vercel', 'integration_id': 8329},
                                                                         {'context': 'gone', 'integration_id': 15368}]}}])
        self.gh.codeql = 'stuck'
        self.apply()
        got = self.gh.rulesets[5]
        self.assertEqual(got['name'], 'protect main')
        self.assertEqual(required(got), ['gone', 'check', 'Vercel'])  # apply never loosens a lock
        self.assertTrue(any('kept required "gone"' in line for line in self.out))
        self.assertIn({'type': 'required_signatures'}, got['rules'])
        self.assertEqual(got['bypass_actors'], [])

    def test_existing_files_are_kept(self):
        self.gh.files[f'repos/{REPO}/contents/.github/dependabot.yaml'] = 'version: 2\n'
        self.gh.files[f'repos/{REPO}/contents/.github/workflows/gitleaks.yaml'] = 'x'
        self.gh.files[f'repos/{REPO}/contents/README.md'] = '# app\n\n## How we ship\nours\n'
        self.apply()
        self.assertEqual([p for p in self.gh.pushed if 'dependabot' in p or 'gitleaks' in p or 'README' in p], [])

    def test_a_lowercase_readme_is_extended_in_place(self):
        del self.gh.files[f'repos/{REPO}/contents/README.md']
        self.gh.files[f'repos/{REPO}/contents/readme.md'] = '# app\n\nOur own text.\n'
        self.apply()
        self.assertEqual(self.gh.wrote('README.md'), [])
        self.assertIn('Our own text.', self.gh.wrote('readme.md')[0])

    def test_a_stale_min_checks_is_corrected(self):
        self.gh.report('check', 'PR title', 'PR size', 'gitleaks')
        self.gh.files[f'repos/{REPO}/contents/.agent/automerge.json'] = json.dumps({'repo': REPO, 'min_checks': 2})
        self.apply()
        self.assertEqual(json.loads(self.gh.wrote('.agent/automerge.json')[0]), {'repo': REPO, 'min_checks': 4})

    def test_a_repos_own_ci_job_is_its_check(self):
        del self.gh.files[f'repos/{REPO}/contents/package.json']  # no `check` script: it would refuse otherwise
        self.gh.report('test')
        self.apply(opts={'require': ['test']})
        self.assertEqual(self.gh.wrote('.github/workflows/check.yml'), [])
        self.assertTrue(self.gh.wrote('.github/workflows/gitleaks.yml'))
        self.assertEqual(required(self.gh.rulesets[1]), ['test'])

    def test_no_lock_without_a_code_check_and_nothing_changed(self):
        self.gh.report('PR title', 'PR size', 'build')
        self.assertEqual(self.apply(), 1)
        self.assertEqual(self.gh.writes(), [])  # refused before any setting
        self.assertIn('--require', self.out[-1])
        self.out.clear()
        self.assertEqual(self.apply(opts={'require': ['build']}), 0)
        self.assertEqual(required(self.gh.rulesets[1]), ['PR title', 'PR size', 'build'])

    def test_refusals_change_nothing(self):
        cases = [
            ('a leftover branch', lambda: self.gh.files.__setitem__(f'repos/{REPO}/branches/repo-standard',
                                                                    '{"name": "repo-standard"}')),
            ('no check', lambda: self.gh.files.pop(f'repos/{REPO}/contents/package.json')),
            ('npm without a lockfile', lambda: self.gh.files.pop(f'repos/{REPO}/contents/package-lock.json')),
            ('pnpm without packageManager', lambda: self.gh.files.update({
                f'repos/{REPO}/contents/pnpm-lock.yaml': 'x'})),
        ]
        for what, setup in cases:
            with self.subTest(what):
                self.setUp()
                setup()
                with self.assertRaises(SystemExit):
                    self.apply()
                self.assertEqual(self.gh.writes(), [])

    def test_a_ruleset_covering_other_branches_is_refused_before_any_change(self):
        self.gh.rulesets[5] = dict(rs.ruleset_body([], False), id=5, name='main + dev',
                                   conditions={'ref_name': {'include': ['refs/heads/main', 'refs/heads/dev'],
                                                            'exclude': []}})
        with self.assertRaises(SystemExit):
            self.apply()
        self.assertEqual(self.gh.writes(), [])

    def test_too_few_prs_to_tell_means_nothing_newly_required(self):
        self.gh.report('check', prs=2)
        self.apply()
        self.assertEqual(required(self.gh.rulesets[1]), [])

    def swift(self):
        self.gh.files[f'repos/{REPO}/contents/App/App.swift'] = 'import SwiftUI\n'

    def test_private_swift_app_spends_no_macos_minutes_on_main_or_at_night(self):
        self.swift()
        self.gh.repo['visibility'] = 'private'
        self.apply(kind='ios')
        check = self.gh.wrote('.github/workflows/check.yml')[0]
        self.assertNotIn('schedule:', check)
        self.assertNotIn('push:', check)
        self.assertIn("labels.*.name, 'release')", check)
        self.assertIn('runs-on: macos-latest', check)

    def test_public_swift_app_checks_every_pr(self):
        # public repos get macOS minutes free, and a release-only `if:` lets every other PR merge with its
        # required check skipped (GitHub counts skipped as passing)
        self.swift()
        self.apply(kind='ios')
        check = self.gh.wrote('.github/workflows/check.yml')[0]
        self.assertNotIn("'release'", check)
        self.assertIn('push:', check)
        self.assertIn('runs-on: macos-latest', check)

    def test_expo_app_checks_on_linux(self):
        # I Don't Vape: an Expo app's lint, types and tests need no Mac
        self.apply(kind='ios')
        check = self.gh.wrote('.github/workflows/check.yml')[0]
        self.assertIn('runs-on: ubuntu-latest', check)
        self.assertNotIn("'release'", check)

    def test_private_repo_gets_no_ruleset(self):
        self.gh.repo['visibility'] = 'private'
        self.apply()
        self.assertEqual(self.gh.rulesets, {})
        self.assertTrue(any(line.startswith('unprotected') for line in self.out))
        self.assertIn('no ruleset (that needs GitHub Pro)', self.gh.wrote('README.md')[0])

    def test_min_checks_counts_the_checks_the_pr_adds(self):
        self.gh.files[f'repos/{REPO}/contents/.github/workflows/check.yml'] = read('check.yml')
        self.gh.report('check')  # only the check ran before the standard's PR
        self.apply()
        self.assertEqual(json.loads(self.gh.wrote('.agent/automerge.json')[0])['min_checks'], 4)

    def test_a_rerun_never_lowers_min_checks_to_what_is_required_so_far(self):
        # tuxie 2026-12-19: after the standard PR merged, the rerun planned a PR setting min_checks 4 -> 1, because
        # only `check` was required yet; the standard's own workflows on main count too
        for name in ('check', 'pr-rules', 'gitleaks'):
            self.gh.files[f'repos/{REPO}/contents/.github/workflows/{name}.yml'] = read(f'{name}.yml')
        self.gh.files[f'repos/{REPO}/contents/.agent/automerge.json'] = json.dumps({'min_checks': 4})
        self.gh.report('check')
        self.apply()
        self.assertEqual(self.gh.wrote('.agent/automerge.json'), [])

    def test_uv_repos_get_dependabots_uv_ecosystem(self):
        self.assertIn('package-ecosystem: uv', rs.dependabot({'pyproject.toml', 'uv.lock'}))
        self.assertIn('package-ecosystem: pip', rs.dependabot({'requirements.txt'}))

    def test_the_deny_list_holds_build_deploy_and_signing_config(self):
        import re
        for path in ('.gitleaksignore', '.pre-commit-config.yaml', 'api/requirements-dev.txt', 'Package.swift',
                     'ios/Podfile', 'Cargo.toml', 'go.mod', 'App.xcodeproj/project.pbxproj', 'App/App.entitlements',
                     'App/Info.plist', 'vercel.json', 'wrangler.toml', 'Dockerfile', '.nvmrc', 'next.config.mjs'):
            self.assertTrue(any(re.search(d, path) for d in rs.DEFAULT_DENY), path)
        self.assertFalse(any(re.search(d, 'src/components/Button.tsx') for d in rs.DEFAULT_DENY))

    def test_dry_run_writes_nothing(self):
        self.apply(dry=True)
        self.assertEqual(self.gh.writes(), [])


class Drift(unittest.TestCase):
    def setUp(self):
        self.gh = FakeGitHub()
        rs.run = self.gh
        self.addCleanup(setattr, rs, 'run', REAL_RUN)
        real_sleep = rs.SLEEP
        rs.SLEEP = lambda _: None
        self.addCleanup(setattr, rs, 'SLEEP', real_sleep)

    def test_fresh_repo_lists_every_gap(self):
        lines = rs.drift(REPO)
        self.assertIn('setting allow_merge_commit is True, should be False', lines)
        self.assertIn('no active ruleset on main', lines)
        self.assertIn('no .agent/automerge.json on main: nothing merges by itself', lines)
        self.assertIn('CodeQL default setup is not-configured', lines)

    def applied(self, kind='tool'):
        for name in ('check.yml', 'pr-rules.yml', 'gitleaks.yml'):
            self.gh.files[f'repos/{REPO}/contents/.github/workflows/{name}'] = read(name)
        self.gh.files[f'repos/{REPO}/contents/.github/dependabot.yaml'] = rs.dependabot({'package.json'})
        self.gh.files[f'repos/{REPO}/contents/README.md'] = rs.how_we_ship(kind)
        self.gh.files[f'repos/{REPO}/contents/.agent/automerge.json'] = rs.automerge(REPO, kind, 'a', rs.STANDARD_CHECKS, [])
        self.gh.files[f'repos/{REPO}/actions/permissions/fork-pr-contributor-approval'] = json.dumps(
            {'approval_policy': 'all_external_contributors'})
        self.gh.report(*rs.STANDARD_CHECKS)
        real_probe, real_push = rs.can_push, rs.push_branch
        rs.can_push, rs.push_branch = (lambda repo: None), (lambda repo, files: None)
        self.addCleanup(setattr, rs, 'can_push', real_probe)
        self.addCleanup(setattr, rs, 'push_branch', real_push)
        rs.apply(REPO, kind, say=lambda _: None)

    def test_applied_repo_matches(self):
        self.applied()
        self.assertEqual(rs.drift(REPO), [])

    def gate(self, *reported):
        """The settings name the gate's app, which reported these checks on main."""
        patch = mock.patch.dict(rs.settings.CONFIG['agent'], {'gate_app': {'id': 42, 'key': '/k.pem'}})
        patch.start()
        self.addCleanup(patch.stop)
        self.gh.files[f'repos/{REPO}/commits/main/check-runs'] = json.dumps({'check_runs': [{'name': n} for n in reported]})

    def test_lock_adds_the_gates_check_from_its_app_and_changes_nothing_else(self):
        self.applied()
        before = json.loads(json.dumps(self.gh.rulesets[1]))
        self.gate('merge gate')
        self.assertEqual(rs.drift(REPO), ['main is not locked to the merge gate (run lock)'])
        self.assertEqual(rs.lock(REPO, say=lambda _: None), 0)
        after = self.gh.rulesets[1]
        checks = rs.rule(after, 'required_status_checks')['parameters']['required_status_checks']
        self.assertEqual(checks[-1], {'context': 'merge gate', 'integration_id': 42})
        self.assertEqual(checks[:-1], rs.rule(before, 'required_status_checks')['parameters']['required_status_checks'])
        self.assertEqual([r for r in after['rules'] if r['type'] != 'required_status_checks'],
                         [r for r in before['rules'] if r['type'] != 'required_status_checks'])
        self.assertEqual(rs.drift(REPO), [])
        rs.apply(REPO, 'tool', say=lambda _: None)  # the standard applied again keeps the lock
        self.assertTrue(rs.gate_required(self.gh.rulesets[1]))

    def test_lock_makes_a_ruleset_where_there_is_none(self):
        self.gate('merge gate')
        self.assertEqual(rs.lock(REPO, say=lambda _: None), 0)
        self.assertEqual(required(self.gh.rulesets[1]), ['merge gate'])
        self.assertEqual(self.gh.rulesets[1]['bypass_actors'], [])

    def test_lock_refuses_before_the_gates_key_was_seen_working(self):
        self.applied()
        with self.assertRaises(SystemExit):
            rs.lock(REPO)  # no app in the settings
        self.gate()
        writes = len(self.gh.writes())
        with self.assertRaises(SystemExit):
            rs.lock(REPO)  # its app never reported here: every merge would wait forever
        self.assertEqual(len(self.gh.writes()), writes)

    def test_a_web_app_needs_its_e2e_check(self):
        self.applied('web')
        self.assertEqual(rs.drift(REPO), ['web app: no main-flows e2e check is required'])

    def test_required_check_never_reported(self):
        self.gh.rulesets[1] = dict(rs.ruleset_body(['check', 'e2e'], False), id=1)
        self.gh.report('check')
        lines = rs.drift(REPO)
        self.assertIn('ruleset requires "e2e" but recent PRs did not all report it: such PRs wait forever', lines)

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

    def test_a_broken_gate_file_never_stops_the_run(self):
        self.gh.files[f'repos/{REPO}/contents/.agent/automerge.json'] = '{not json'
        out = []
        rs.check([REPO, REPO], as_json=True, say=out.append)
        self.assertIn('not checked: JSONDecodeError', out[0])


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
