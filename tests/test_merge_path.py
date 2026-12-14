"""A new repo's merge path (client/merge_path.py, `tasks merge-path`): the files it writes are ones the merge gate
(client/task-agent) reads and obeys, so a repo set up this way lands its handed-over PRs from day one (task 2483)."""
import importlib.machinery
import importlib.util
import json
import os
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('BEACON_CONFIG', os.path.join(ROOT, 'config.example.json'))


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


merge_path = load('merge_path', os.path.join(ROOT, 'client', 'merge_path.py'))


def gate():
    return load('task_agent_mp', os.path.join(ROOT, 'client', 'task-agent'))


class MergePathTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = self.tmp.name

    def put(self, name, text=''):
        path = os.path.join(self.repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)

    def read(self, name):
        with open(os.path.join(self.repo, name)) as f:
            return f.read()

    def put_check(self):
        self.put('scripts/check', '#!/bin/sh\n')
        os.chmod(os.path.join(self.repo, 'scripts', 'check'), 0o700)

    def test_the_gate_reads_and_obeys_the_rules_it_writes(self):
        self.put_check()
        written, kept = merge_path.write_files(self.repo, 'o/new', 'bot')
        self.assertEqual((sorted(written), kept), (sorted([merge_path.RULES_FILE, merge_path.WORKFLOW_FILE]), []))
        agent = gate()
        rules = agent.automerge_rules(self.repo)
        self.assertEqual((rules['repo'], rules['base'], rules['authors']), ('o/new', 'main', ['bot']))
        pr = {'title': 'Docs: how to run it', 'body': '', 'isDraft': False, 'baseRefName': 'main',
              'author': {'login': 'bot'}, 'isCrossRepository': False, 'labels': [{'name': 'agent-run'}]}
        self.assertEqual(agent.below_line(pr, rules), '')  # a plain-words title from the agents qualifies
        self.assertIn('own', agent.below_line(dict(pr, author={'login': 'stranger'}), rules))
        def touches(name, patch='+x'):
            return agent.files_problem([{'filename': name, 'additions': 1, 'deletions': 0, 'status': 'modified',
                                         'patch': patch}], rules)
        self.assertEqual(touches('README.md'), '')
        for held in ('.agent/automerge.json', '.github/workflows/check.yml', 'scripts/check', 'CLAUDE.md',
                     'package.json', 'pyproject.toml', 'lib/auth.ts', 'migrations/001.sql', '.env.example'):
            self.assertIn('touches', touches(held), held)
        self.assertTrue(touches('src/db.py', '+cur.execute("DROP TABLE users")'))
        self.assertTrue(touches('src/x.ts', '+// eslint-disable-next-line'))
        self.assertTrue(touches('src/x.py', '+# ruff: noqa'))
        self.assertIn('touches', touches('vite.config.ts'))

    def test_ci_runs_the_one_check_as_the_job_the_gate_counts(self):
        self.put('package.json', json.dumps({'scripts': {'check': 'vitest run'}}))
        self.put('pnpm-lock.yaml')
        merge_path.write_files(self.repo, 'o/new', 'bot')
        ci = self.read(merge_path.WORKFLOW_FILE)
        self.assertIn(f'\n  {merge_path.JOB}:\n', ci)  # one job: min_checks 1 is reachable
        self.assertIn('pnpm install --frozen-lockfile', ci)
        self.assertTrue(ci.rstrip().endswith('- run: pnpm run check'))
        self.assertIn('permissions:\n  contents: read', ci)
        self.assertEqual(json.loads(self.read(merge_path.RULES_FILE))['min_checks'], 1)
        for line in ci.splitlines():
            if 'uses:' in line:
                self.assertRegex(line, r'@[0-9a-f]{40}\b')  # pinned to a commit

    def test_a_makefile_check_and_python_setup(self):
        self.put('Makefile', 'check:\n\truff check\n')
        self.put('pyproject.toml')
        self.put('requirements-dev.txt', 'ruff==0.8.0\n')
        merge_path.write_files(self.repo, 'o/new', 'bot', base='dev')
        ci = self.read(merge_path.WORKFLOW_FILE)
        self.assertIn('setup-python', ci)
        self.assertNotIn('setup-node', ci)
        self.assertTrue(ci.rstrip().endswith('- run: make check'))
        self.assertIn('pip install -r requirements-dev.txt', ci)  # the check's tools, before the check
        self.assertIn('branches: [dev]', ci)
        self.assertEqual(json.loads(self.read(merge_path.RULES_FILE))['base'], 'dev')

    def test_no_check_yet_writes_nothing(self):
        with self.assertRaises(ValueError):
            merge_path.write_files(self.repo, 'o/new', 'bot')
        self.assertEqual(os.listdir(self.repo), [])

    def test_a_check_script_that_cannot_run_is_refused(self):
        self.put('scripts/check', '#!/bin/sh\n')
        with self.assertRaisesRegex(ValueError, 'chmod'):
            merge_path.write_files(self.repo, 'o/new', 'bot')

    def test_existing_files_are_kept_unless_forced(self):
        self.put_check()
        self.put(merge_path.WORKFLOW_FILE, 'name: theirs\n')
        written, kept = merge_path.write_files(self.repo, 'o/new', 'bot')
        self.assertEqual(written, [merge_path.RULES_FILE])
        self.assertIn('kept', kept[0])
        self.assertEqual(self.read(merge_path.WORKFLOW_FILE), 'name: theirs\n')
        written, _ = merge_path.write_files(self.repo, 'o/new', 'bot', force=True)
        self.assertIn(merge_path.WORKFLOW_FILE, written)
        self.assertNotEqual(self.read(merge_path.WORKFLOW_FILE), 'name: theirs\n')

    def test_a_login_without_the_workflow_scope_is_named_before_the_push_fails(self):
        from unittest import mock
        def gh(scopes):
            out = f'HTTP/2.0 200 OK\r\nX-Oauth-Scopes: {scopes}\r\n\r\n{{}}' if scopes is not None else '{}'
            return mock.patch.object(merge_path.subprocess, 'run',
                                     return_value=merge_path.subprocess.CompletedProcess([], 0, out, ''))
        with gh('gist, read:org, repo'):
            self.assertIn('workflow', merge_path.push_problem())
        with gh('repo, workflow'):
            self.assertEqual(merge_path.push_problem(), '')
        with gh(None):  # a fine-grained token lists no scopes
            self.assertEqual(merge_path.push_problem(), '')

    def test_branch_rules_ask_for_the_check_and_report_a_refusal(self):
        from unittest import mock
        sent = []
        def gh(out, code):
            def run(cmd, **k):
                sent.append((cmd, json.loads(k['input'])))
                return merge_path.subprocess.CompletedProcess(cmd, code, out, '')
            return mock.patch.object(merge_path.subprocess, 'run', run)
        with gh('{}', 0):
            self.assertEqual(merge_path.protect('o/new', 'dev'), '')
        cmd, body = sent[0]
        self.assertIn('repos/o/new/branches/dev/protection', cmd)
        self.assertEqual(body['required_status_checks']['contexts'], [merge_path.JOB])
        with gh('{"message": "Upgrade to GitHub Pro"}', 1):
            self.assertEqual(merge_path.protect('o/new'), 'Upgrade to GitHub Pro')
        with gh('not json', 1):
            self.assertEqual(merge_path.protect('o/new'), 'not json')

    def test_the_command_sets_up_a_fresh_repo(self):
        import contextlib
        import io
        import subprocess
        from unittest import mock
        subprocess.run(['git', 'init', '-q', self.repo], check=True)
        subprocess.run(['git', '-C', self.repo, 'remote', 'add', 'origin', 'https://github.com/o/new.git'], check=True)
        self.put_check()
        real = subprocess.run
        def run(cmd, *a, **k):
            if cmd[:2] == ['gh', 'api'] and cmd[2:] == ['user', '--jq', '.login']:
                return subprocess.CompletedProcess(cmd, 0, 'bot\n', '')
            if cmd[:3] == ['gh', 'api', '-i']:
                return subprocess.CompletedProcess(cmd, 0, 'X-Oauth-Scopes: repo, workflow\r\n\r\n{}', '')
            if cmd[:2] == ['gh', 'api']:
                return subprocess.CompletedProcess(cmd, 1, '{"message": "Branch not found"}', '')
            return real(cmd, *a, **k)
        cli = load('tasks_cli_mp', os.path.join(ROOT, 'client', 'tasks'))
        out = io.StringIO()
        with mock.patch('subprocess.run', run), contextlib.redirect_stdout(out):
            cli.main(['merge-path', self.repo])
        self.assertEqual(json.loads(self.read(merge_path.RULES_FILE))['repo'], 'o/new')
        self.assertIn('wrote .github/workflows/check.yml', out.getvalue())
        self.assertIn('not set (Branch not found)', out.getvalue())
        with mock.patch('subprocess.run', run), contextlib.redirect_stdout(io.StringIO()), \
                self.assertRaisesRegex(SystemExit, 'no `check` command yet'):
            cli.main(['merge-path', os.path.join(self.repo, 'scripts')])  # no check there: refused

    def test_origin_slug(self):
        import subprocess
        subprocess.run(['git', 'init', '-q', self.repo], check=True)
        self.assertIsNone(merge_path.origin_slug(self.repo))
        subprocess.run(['git', '-C', self.repo, 'remote', 'add', 'origin', 'git@github.com:o/new.git'], check=True)
        self.assertEqual(merge_path.origin_slug(self.repo), 'o/new')


if __name__ == '__main__':
    unittest.main()
