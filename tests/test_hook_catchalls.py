"""The session hooks' catch-alls (client/tasks): a helper that breaks never holds the session, and it never breaks
silently either: each catch writes one stderr line and the hook goes on as if the helper had found nothing."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from test_tasks_cli import load_cli


class HookCatchAlls(unittest.TestCase):
    def setUp(self):
        self.cli = load_cli()
        self.cli.NAMES_DIR = tempfile.mkdtemp()
        home = tempfile.TemporaryDirectory()  # the hooks' cache files never touch the real home
        self.addCleanup(home.cleanup)
        patch = mock.patch.dict(os.environ, {'HOME': home.name, 'USERPROFILE': home.name})
        patch.start()
        self.addCleanup(patch.stop)

    def run_quiet(self, fn, *a, **k):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = fn(*a, **k)
        return got, out.getvalue(), err.getvalue()

    def test_a_broken_answered_box_check_logs_and_the_other_checks_go_on(self):
        check = self.cli._StopCheck({'transcript_path': None}, 's1', 'Plain reply.')
        with mock.patch.object(self.cli, 'stale_box', side_effect=RuntimeError('boom')), \
                mock.patch.object(self.cli, 'unshown_question', return_value=None), \
                mock.patch.object(check, 'plan_block', return_value=False) as plan, \
                mock.patch.object(check, 'offer_block', return_value=False):
            _, out, err = self.run_quiet(check.run)
        self.assertEqual(out, '')  # nothing blocked
        plan.assert_called_once()  # the checks after it still ran
        self.assertIn('tasks hook-stop: answered-box check skipped: boom', err)

    def test_a_broken_unshown_question_check_logs_and_adds_no_note(self):
        check = self.cli._StopCheck({'transcript_path': None}, 's1', 'Plain reply.')
        with mock.patch.object(self.cli, 'unshown_question', side_effect=RuntimeError('boom')):
            note, out, err = self.run_quiet(check.unshown_note)
        self.assertEqual((note, out), ('', ''))
        self.assertIn('tasks hook-stop: unshown-question check skipped: boom', err)

    def test_a_broken_task_title_logs_and_the_name_comes_from_the_prompts(self):
        with tempfile.NamedTemporaryFile('w', suffix='.jsonl', delete=False, encoding='utf-8') as f:
            f.write(json.dumps({'type': 'user', 'cwd': '/x/beacon', 'message': {'content': 'Fix the login'}}) + '\n')
        self.addCleanup(os.unlink, f.name)
        with mock.patch.object(self.cli, 'task_name', side_effect=RuntimeError('boom')), \
                mock.patch.object(self.cli, 'name_budget', return_value=True), \
                mock.patch.object(self.cli, 'ask_haiku_name', return_value='Login fix'):
            _, _, err = self.run_quiet(self.cli.name_session, 's1', f.name)
        self.assertEqual(self.cli.log_titles(f.name), ['Login fix'])
        self.assertIn('tasks hook-name: task title not read: boom', err)

    def test_an_unreadable_log_still_posts_the_card_without_a_title(self):
        sent = []
        ev = {'session_id': 's1', 'transcript_path': '/nowhere.jsonl', 'cwd': '/x/beacon'}
        with mock.patch.object(self.cli, '_ending_wanted', return_value=True), \
                mock.patch.object(self.cli, 'last_box', return_value=None), \
                mock.patch.object(self.cli, 'ending_of', return_value=('✅ Done', '', [])), \
                mock.patch.object(self.cli, 'log_titles', side_effect=RuntimeError('boom')), \
                mock.patch.object(self.cli, 'retry_ending_later') as later, \
                mock.patch.object(self.cli, 'quick', side_effect=lambda path, body, **k: sent.append(body)):
            _, _, err = self.run_quiet(self.cli.post_ending, ev, '✅ Done')
        self.assertEqual(len(sent), 1)
        self.assertIsNone(sent[0]['title'])
        later.assert_not_called()
        self.assertIn('tasks hook-stop: session title not read: boom', err)

    def test_background_naming_writes_its_errors_to_a_log_not_nowhere(self):
        started = []
        with mock.patch.object(self.cli.subprocess, 'Popen', side_effect=lambda *a, **k: started.append(k)):
            self.cli._start_naming('s1', '/x.jsonl')
        self.assertEqual(started[0]['stderr'].name, os.path.join(self.cli.NAMES_DIR, '.naming.log'))
        self.assertTrue(started[0]['stderr'].closed)  # the child holds its own copy; ours is not leaked

    def test_an_unopenable_naming_log_still_starts_the_naming(self):
        os.mkdir(os.path.join(self.cli.NAMES_DIR, '.naming.log'))  # a directory: open() fails
        started = []
        with mock.patch.object(self.cli.subprocess, 'Popen', side_effect=lambda *a, **k: started.append(k)):
            self.cli._start_naming('s1', '/x.jsonl')
        self.assertEqual(started[0]['stderr'], self.cli.subprocess.DEVNULL)

    def test_the_naming_log_starts_over_once_it_is_big(self):
        log = os.path.join(self.cli.NAMES_DIR, '.naming.log')
        with open(log, 'w', encoding='utf-8') as f:
            f.write('x' * (self.cli.NAMING_LOG_MAX + 1))
        with self.cli._naming_log() as f:
            f.write('new\n')
        with open(log, encoding='utf-8') as f:
            self.assertEqual(f.read(), 'new\n')


if __name__ == '__main__':
    unittest.main()
