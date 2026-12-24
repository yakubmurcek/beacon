"""scripts/fail_first.py: a change to code and tests is green only if its tests fail on the old code (2026-12-12)."""
# pyright: strict
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, 'scripts', 'fail_first.py')
HELPER = 'def two():\n    return 2\n'  # a sibling module the tests import, the way 23 of Beacon's test files do


class FailFirst(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.repo, True)
        os.makedirs(os.path.join(self.repo, 'scripts'))
        shutil.copy(SCRIPT, os.path.join(self.repo, 'scripts', 'fail_first.py'))
        self.write('lib.py', 'def add(a, b):\n    return a - b\n')
        self.write('tests/helper.py', HELPER)
        self.git('init', '-q', '-b', 'main')
        self.commit('base')

    def git(self, *args: str) -> str:
        return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args], cwd=self.repo,
                              capture_output=True, text=True, check=True).stdout

    def write(self, path: str, text: str):
        full = os.path.join(self.repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'w') as f:
            f.write(text)

    def commit(self, msg: str):
        self.git('add', '-A')
        self.git('commit', '-qm', msg)

    def change(self, test_body: str, fix: bool = True, msg: str = 'fix add'):
        """A branch off main: fixes add() (or not) and adds tests/test_add.py with `test_body`."""
        self.git('checkout', '-q', '-b', 'pr')
        if fix:
            self.write('lib.py', 'def add(a, b):\n    return a + b\n')
        self.write('tests/test_add.py', 'import sys, os, unittest\nsys.path.insert(0, os.path.dirname(os.path.dirname('
                   'os.path.abspath(__file__))))\nimport lib\nfrom helper import two\n\n\nclass T(unittest.TestCase):\n'
                   f'    def test_add(self):\n        {test_body}\n')
        self.commit(msg)

    def run_check(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, 'scripts/fail_first.py', 'main'], cwd=self.repo, capture_output=True,
                              text=True, check=False)

    def test_a_test_that_catches_the_bug_is_green(self):
        self.change('self.assertEqual(lib.add(1, two()), 3)')
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_test_that_passes_on_the_old_code_too_is_red(self):
        self.change('self.assertTrue(callable(lib.add))')
        r = self.run_check()
        self.assertEqual(r.returncode, 1)
        self.assertIn('none of the changed test files', r.stdout)

    def test_a_test_that_does_not_pass_on_the_change_is_red(self):
        self.change('self.assertEqual(lib.add(1, two()), 3)', fix=False)
        self.write('lib.py', 'def add(a, b):\n    return a - b  # touched\n')  # code changed, still wrong
        self.commit('touch')
        r = self.run_check()
        self.assertEqual(r.returncode, 1)
        self.assertIn('none of the changed test files', r.stdout)

    def test_one_real_failing_test_is_enough_next_to_a_helper_or_an_old_test_tweak(self):
        self.write('tests/test_old.py', 'import unittest\n\n\nclass O(unittest.TestCase):\n'
                   '    def test_o(self):\n        self.assertTrue(True)\n')
        self.commit('old test')
        self.change('self.assertEqual(lib.add(1, two()), 3)')
        self.write('tests/test_old.py', 'import unittest\n\n\nclass O(unittest.TestCase):\n'
                   '    def test_o(self):\n        self.assertEqual(1, 1)\n')
        self.write('tests/helper.py', HELPER + '\n\ndef three():\n    return 3\n')
        self.commit('tweak the old test and the helper')
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_pure_rename_of_a_test_is_not_a_changed_test(self):
        self.write('tests/test_old.py', 'import unittest\n\n\nclass O(unittest.TestCase):\n'
                   '    def test_o(self):\n        self.assertTrue(True)\n')
        self.commit('old test')
        self.git('checkout', '-q', '-b', 'pr')
        self.git('mv', 'tests/test_old.py', 'tests/test_moved.py')
        self.write('lib.py', 'def add(a, b):\n    return a + b\n')
        self.commit('move a test, fix add')
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('nothing to check', r.stdout)

    def test_an_exception_line_skips_it_for_a_person_to_judge(self):
        self.change('self.assertTrue(callable(lib.add))', msg='rename\n\nFail-first-exception: pure rename')
        self.assertEqual(self.run_check().returncode, 0)

    def test_tests_without_code_or_code_without_tests_are_not_its_business(self):
        self.git('checkout', '-q', '-b', 'pr')
        self.write('lib.py', 'def add(a, b):\n    return a + b\n')
        self.commit('code only')
        self.assertEqual(self.run_check().returncode, 0)


if __name__ == '__main__':
    unittest.main()
