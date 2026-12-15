"""Two live sessions on one task hear each other (task 2537).

Replays 2026-12-15: sessions A and B both held the RWBY task. He answered A's card ("too niche, not on my
portfolio") and A closed the PR; B never heard, kept noting "left: he merges it" and asked him to merge it. Its
skipped dialog was then logged as his decision.
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')

A, B = 'aaaaaaaa-1111', 'bbbbbbbb-2222'
SKIP = '[User did not answer this question — they sent a message instead. Treat that message as their response; do not re-ask.]'


def load_cli():
    loader = importlib.machinery.SourceFileLoader('tasks_cli_news', os.path.join(ROOT, 'client', 'tasks'))
    spec = importlib.util.spec_from_loader('tasks_cli_news', loader)
    if spec is None:
        raise ImportError('client/tasks')
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class Hub:
    """The hub as both sessions saw it: task 7 linked to A (waiting) and B (working)."""

    def __init__(self):
        self.task = {'id': 7, 'title': 'RWBY Lab', 'status': 'doing', 'comments': [
            {'id': 1, 'at': 100, 'author': 'Claude Code bbbbbbbb', 'text': 'Left: he merges the card PR'}],
            'sessions': [{'session_id': f'Claude Code:{A}', 'linked_at': 10, 'state': 'waiting', 'machine': 'atlas',
                          'doing': 'waiting for his pick of the card line'},
                         {'session_id': f'Claude Code:{B}', 'linked_at': 50, 'state': 'working', 'machine': 'atlas'}]}
        self.open = [{'id': 1251, 'question': 'Which Czech line should the card use?', 'asked_by': 'Claude Code aaaaaaaa',
                      'session_id': f'Claude Code:{A}', 'task_id': 7}]
        self.posts = []

    def __call__(self, path, body=None, **k):
        if body is not None:
            self.posts.append((path, body))
            return {}
        if path.startswith('/api/tasks?'):
            return {'tasks': [self.task]}
        if path == '/api/tasks/7':
            return self.task
        if path.startswith('/api/questions?'):
            return {'questions': self.open}
        raise AssertionError(path)


class TaskNews(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        patch = mock.patch.dict(os.environ, {'HOME': home.name, 'TASKS_HOOKS': '1'})
        patch.start()
        self.addCleanup(patch.stop)
        self.cli, self.hub = load_cli(), Hub()

    def news(self, sid=B):
        with mock.patch.object(self.cli, 'quick', side_effect=self.hub):
            return self.cli.task_news(sid)

    def test_the_other_sessions_open_question_and_its_note_reach_this_one_once(self):
        first = self.news()
        self.assertIn('?1251', first)  # B is told A already has a question open with him
        self.assertNotIn('Left: he merges', first)  # its own notes are no news
        self.assertEqual(self.news(), '')  # shown once
        self.hub.task['comments'] += [
            {'id': 2, 'at': 200, 'author': 'decisions', 'text': '✅ He decided ?1251: too niche, not on my portfolio'},
            {'id': 3, 'at': 201, 'author': 'Claude Code aaaaaaaa', 'text': 'Card PR closed on his call'}]
        self.hub.open = []
        later = self.news()
        self.assertIn('too niche', later)
        self.assertIn('Card PR closed', later)
        self.assertEqual(self.news(), '')

    def test_a_dialog_waits_until_the_news_was_read(self):
        ev = {'session_id': B, 'cwd': ROOT, 'tool_use_id': 't1', 'hook_event_name': 'PreToolUse',
              'tool_input': {'questions': [{'question': 'Merge the card PR now?', 'options': [{'label': 'Yes'}]}]}}
        out = io.StringIO()
        with mock.patch.object(self.cli, 'quick', side_effect=self.hub), \
                mock.patch.object(self.cli, 'hooks_off', return_value=False), \
                contextlib.redirect_stdout(out):
            self.cli.hook_ask_shown(ev)
        said = json.loads(out.getvalue())['hookSpecificOutput']
        self.assertEqual(said['permissionDecision'], 'deny')
        self.assertIn('?1251', said['permissionDecisionReason'])
        self.assertEqual(self.hub.posts, [])  # no card filed
        with mock.patch.object(self.cli, 'quick', side_effect=self.hub), \
                mock.patch.object(self.cli, 'hooks_off', return_value=False), \
                mock.patch.object(self.cli, 'open_question_for_box', return_value=None), \
                contextlib.redirect_stdout(io.StringIO()):
            self.cli.hook_ask_shown(ev)  # asked again after reading it: it goes through
        self.assertEqual([p for p, _ in self.hub.posts], ['/api/questions'])

    def test_tasks_ask_refuses_once_with_the_news(self):
        a = self.cli.build_parser().parse_args(['ask', 'Merge the card PR now?', '-o', 'Yes', '-o', 'No', '--task', '7'])
        err = io.StringIO()
        with mock.patch.object(self.cli, 'session_id', return_value=f'Claude Code:{B}'), \
                mock.patch.object(self.cli, 'refuse_unfit_ask'), \
                mock.patch.object(self.cli, 'call', side_effect=lambda p, b=None, auth=True: self.hub(p, b)), \
                contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop:
            self.cli.cmd_ask(a)
        self.assertIn('not asked', str(stop.exception))
        self.assertIn('?1251', err.getvalue())
        self.assertEqual(self.hub.posts, [])  # no card filed

    def test_taking_a_task_another_live_session_holds_names_it(self):
        said = self.cli.others_line(self.hub.task, f'Claude Code:{B}')  # as cmd_doing passes it
        self.assertNotIn('bbbbbbbb', said)
        self.assertIn('aaaaaaaa (waiting on atlas)', said)
        self.assertIn('card line', said)
        self.hub.task['sessions'][0]['state'] = None  # that one ended: nothing to say
        self.assertEqual(self.cli.others_line(self.hub.task, B), '')

    def test_a_skipped_dialog_is_withdrawn_never_logged_as_his_answer(self):
        ev = {'session_id': B, 'tool_use_id': 't1', 'cwd': '/nonexistent', 'hook_event_name': 'PostToolUse',
              'tool_input': {'questions': [{'question': 'Merge it?', 'options': [{'label': 'Yes'}]}]},
              'tool_response': {'answers': {'Merge it?': SKIP}}}
        posts = []
        with mock.patch.object(self.cli, 'open_question_for_box', return_value={'id': 1259}), \
                mock.patch.object(self.cli, 'quick', side_effect=lambda p, b=None, **k: posts.append((p, b))), \
                mock.patch.object(self.cli, 'call', side_effect=AssertionError('logged as an answer')):
            self.cli.hook_ask_answered(ev)
        self.assertEqual([p for p, _ in posts], ['/api/questions/1259/withdraw'])


class HubRefusesTheSkip(unittest.TestCase):
    def test_the_placeholder_is_no_answer(self):
        import sys
        sys.path.insert(0, os.path.join(ROOT, 'hub'))
        import questions
        self.assertTrue(questions.SKIPPED.match(SKIP))
        self.assertFalse(questions.SKIPPED.match('Merge it now'))


if __name__ == '__main__':
    unittest.main()
