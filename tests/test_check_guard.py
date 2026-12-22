"""scripts/check on a pull request: the reason for a changed check must stand in the PR description, which is all the
squash commit keeps. Runs that block of the script with a stand-in `gh`."""
import os
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def block():
    with open(os.path.join(ROOT, 'scripts', 'check'), encoding='utf-8') as f:
        text = f.read()
    start = text.index("  # The squash commit keeps the PR's description")
    return text[start:text.index('\nfi\n', start)]


class DescriptionGuard(unittest.TestCase):
    def run_guard(self, body, pr='5', problems='"changes a check"', gh_exit=0):
        with tempfile.TemporaryDirectory() as tmp:
            gh = os.path.join(tmp, 'gh')
            with open(gh, 'w', encoding='utf-8') as f:
                f.write(f'#!/bin/sh\nprintf "%s" "$BODY"\nexit {gh_exit}\n')
            os.chmod(gh, 0o700)
            env = {**os.environ, 'PATH': tmp + os.pathsep + os.environ['PATH'], 'BODY': body, 'CHECK_PR': pr,
                   'GITHUB_REPOSITORY': 'o/r'}
            script = f'set -euo pipefail\nproblems=({problems})\n{block()}\n'
            return subprocess.run(['bash', '-c', script], env=env, capture_output=True, text=True, check=False)

    def test_the_reason_in_the_description_passes(self):
        self.assertEqual(self.run_guard('Hi\r\nQuality-exception: adds a check\r\n').returncode, 0)

    def test_a_reason_only_in_a_commit_is_red_and_says_what_to_do(self):
        r = self.run_guard('Hi')
        self.assertEqual(r.returncode, 1)
        self.assertIn('PR description', r.stdout)

    def test_a_push_or_an_unchanged_check_needs_nothing(self):
        self.assertEqual(self.run_guard('', pr='').returncode, 0)
        self.assertEqual(self.run_guard('Hi', problems='').returncode, 0)

    def test_an_unreadable_description_is_red(self):
        self.assertNotEqual(self.run_guard('Quality-exception: x', gh_exit=1).returncode, 0)


if __name__ == '__main__':
    unittest.main()
