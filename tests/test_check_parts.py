"""scripts/check in parts: what the fast one remembers, and that CI runs every part, once."""
import os
import re
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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
            for edit in ('echo 3 > a', 'echo new > d', 'mv d e', 'rm b', 'chmod +x a'):
                sh(edit)
                hashes.add(seen())
            self.assertEqual(len(hashes), 6)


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
