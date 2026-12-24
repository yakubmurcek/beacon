"""The parallel test runner (scripts/run_tests.py) on a small suite of its own, and the shape of CI around it."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOOD = f'''import os, unittest
class Many(unittest.TestCase):
    pass
for i in range(30):
    setattr(Many, f'test_{{i}}', lambda self: print('a test may print'))
class Few(unittest.TestCase):
    def test_one(self): pass
    @unittest.{'sk' 'ip'}('not here')
    def test_left_out(self): pass
'''  # the word is split: scripts/check reads it in tests


class RunTests(unittest.TestCase):
    def suite(self, **files):
        with tempfile.TemporaryDirectory() as tmp:
            for d in ('scripts', 'tests'):
                os.mkdir(os.path.join(tmp, d))
            shutil.copy(os.path.join(ROOT, 'scripts', 'run_tests.py'), os.path.join(tmp, 'scripts'))
            for name, text in {'test_good': GOOD, **files}.items():
                with open(os.path.join(tmp, 'tests', name + '.py'), 'w', encoding='utf-8') as f:
                    f.write(text)
            r = subprocess.run([sys.executable, os.path.join(tmp, 'scripts', 'run_tests.py')], capture_output=True,
                               text=True, timeout=60, env={**os.environ, 'TEST_JOBS': '2'}, check=False)
            return r.returncode, r.stdout + r.stderr

    def test_every_test_runs_once(self):
        code, said = self.suite()
        self.assertIn('Ran 32 of 32 tests', said)
        self.assertEqual(code, 0, said)

    def test_a_failure_is_red_and_shown(self):
        code, said = self.suite(test_bad='import unittest\nclass Bad(unittest.TestCase):\n'
                                         '    def test_sum(self): self.assertEqual(1 + 1, 3)\n')
        self.assertEqual(code, 1)
        self.assertIn('2 != 3', said)
        self.assertIn('Ran 33 of 33 tests', said)

    def test_a_process_that_dies_is_red_and_names_its_tests(self):
        code, said = self.suite(test_dies='import os, unittest\nclass Dies(unittest.TestCase):\n'
                                          '    def test_gone(self): os._exit(0)\n')
        self.assertEqual(code, 1)
        self.assertIn('test_dies.Dies.test_gone', said)

    def test_a_file_that_does_not_import_is_red(self):
        code, said = self.suite(test_broken='import nothing_like_this\n')
        self.assertEqual(code, 1)
        self.assertIn('nothing_like_this', said)


class PassedAlready(unittest.TestCase):
    """The fast check's memory of the files it passed on (scripts/check files_hash)."""

    def test_a_commit_keeps_the_hash_and_any_edit_changes_it(self):
        with open(os.path.join(ROOT, 'scripts', 'check'), encoding='utf-8') as f:
            function = re.search(r'^files_hash\(\) \{.*?^\}', f.read(), re.S | re.M).group(0)
        with tempfile.TemporaryDirectory() as tmp:
            def sh(script):
                return subprocess.run(['bash', '-c', 'set -euo pipefail\n' + script], cwd=tmp, capture_output=True,
                                      text=True, check=True).stdout.strip()

            def seen():
                return sh(f'{function}\nfiles_hash')
            commit = 'git add a b && git -c user.name=t -c user.email=t@example.com commit -qm x'
            sh(f'git init -q; echo 1 > a; echo 1 > b; {commit}; echo 2 > a; echo new > c')
            before = seen()
            sh(commit.replace('a b', 'a b c'))
            self.assertEqual(seen(), before)
            hashes = {before}
            for edit in ('echo 3 > a', 'echo new > d', 'mv d e', 'rm b'):
                sh(edit)
                hashes.add(seen())
            self.assertEqual(len(hashes), 5)


class Workflow(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, '.github', 'workflows', 'ci.yml'), encoding='utf-8') as f:
            self.ci = f.read()

    def test_a_pull_request_is_checked_once(self):
        # push on every branch ran the whole check twice per change; its fix was closed unmerged once (#133)
        self.assertRegex(self.ci, r'on:\n  push:\n    branches: \[main\].*\n  pull_request:\n')

    def test_ci_runs_every_part_and_the_required_check_waits_for_them(self):
        with open(os.path.join(ROOT, 'scripts', 'check'), encoding='utf-8') as f:
            parts = re.search(r'case "\$PART" in ""\|(\S+)\) ;;', f.read()).group(1)
        ran = re.search(r'part: \[(.*)\]', self.ci).group(1).split(', ')
        self.assertEqual(['--' + p for p in ran], parts.split('|'))
        required = self.ci[self.ci.index('\n  check:\n'):self.ci.index('\n  check-ts:\n')]
        self.assertIn('needs: part\n    if: always()\n', required)
        self.assertIn('[ "$RESULT" = success ]', required)


if __name__ == '__main__':
    unittest.main()
