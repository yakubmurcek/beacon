"""The repo's own Stop check (.claude/settings.json, .claude/hooks/on-stop.sh) in a session without ~/.claude."""
import json
import os
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class OnStopTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home, self.repo = os.path.join(tmp.name, 'home'), os.path.join(tmp.name, 'repo')
        for d in (self.home, os.path.join(self.repo, 'scripts'), os.path.join(self.repo, '.claude', 'hooks')):
            os.makedirs(d)
        with open(os.path.join(ROOT, '.claude', 'hooks', 'on-stop.sh')) as src, \
                open(os.path.join(self.repo, '.claude', 'hooks', 'on-stop.sh'), 'w') as dst:
            dst.write(src.read())
        self.check('echo broken here; exit 1')
        self.git('init', '-q')
        self.git('add', '.')
        self.git('-c', 'user.name=t', '-c', 'user.email=t@example.com', 'commit', '-qm', 'x')
        with open(os.path.join(ROOT, '.claude', 'settings.json')) as f:
            self.settings = json.load(f)

    def git(self, *args):
        subprocess.run(['git', *args], cwd=self.repo, check=True, capture_output=True)

    def check(self, body):
        with open(os.path.join(self.repo, 'scripts', 'check'), 'w') as f:
            f.write(body + '\n')

    def stop(self, remote='true'):
        env = {'PATH': os.environ['PATH'], 'HOME': self.home, 'CLAUDE_PROJECT_DIR': self.repo, 'CLAUDE_CODE_REMOTE': remote}
        return subprocess.run(['bash', '-c', self.settings['hooks']['Stop'][0]['hooks'][0]['command']], cwd=self.repo,
                              env=env, input='{}', capture_output=True, text=True, timeout=60, check=False)

    def test_a_red_check_sends_claude_back_three_times_then_lets_go(self):
        self.assertEqual(self.stop().returncode, 0)  # nothing uncommitted: not run
        self.check('echo broken again; exit 1')
        for _ in range(3):
            got = self.stop()
            self.assertEqual(got.returncode, 2)
            self.assertIn('broken again', got.stderr)
        self.assertEqual(self.stop().returncode, 0)
        self.assertEqual(self.stop().returncode, 0)  # given up on this change for good
        self.check('echo another change; exit 1')
        self.assertIn('another change', self.stop().stderr)  # the next change gets its own tries

    def test_a_green_check_or_a_session_on_the_owners_machine_ends(self):
        self.check('exit 0')
        self.assertEqual(self.stop().returncode, 0)
        self.check('exit 1 # changed')
        self.assertEqual(self.stop(remote='').returncode, 0)

    def test_the_repo_itself_refuses_a_merge_and_what_cannot_be_undone(self):
        deny = self.settings['permissions']['deny']
        for rule in ('Bash(gh pr merge*)', 'Bash(git push --force *)', 'Bash(git reset --hard*)', 'Read(**/.env)'):
            self.assertIn(rule, deny)


if __name__ == '__main__':
    unittest.main()
