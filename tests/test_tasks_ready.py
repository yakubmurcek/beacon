"""`tasks ready`: a session hands its checked PR to the merge gate; it never merges it itself (2026-12-12)."""
# pyright: strict
import argparse
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')
URL = 'https://github.com/o/app/pull/4'
HEAD = 'c' * 40


def load(name: str, path: str) -> types.ModuleType:
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    if spec is None:
        raise ImportError(path)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def load_cli() -> types.ModuleType:
    return load('tasks_cli_ready', os.path.join(ROOT, 'client', 'tasks'))


TASK: dict[str, object] = {'id': 7, 'status': 'doing', 'project': 'app',
                           'comments': [{'text': f'👉 PR {URL}: fixes x, tests pass'}]}


class Ready(unittest.TestCase):
    def ready(self, url: str = URL, pr: dict[str, object] | None = None, label_rc: int = 0,
              task: dict[str, object] | None = None, head: str | None = HEAD, me: str = 'Claude Code abcdef12'):
        cli = load_cli()
        ran: list[list[str]] = []
        noted: list[tuple[str, object]] = []
        view = {'url': URL, 'state': 'OPEN', 'isDraft': False, 'headRefOid': HEAD} if pr is None else pr

        def run(cmd: list[str], *a: object, **k: object):
            ran.append(cmd)
            if cmd[:3] == ['gh', 'pr', 'view']:
                return subprocess.CompletedProcess(cmd, 0, json.dumps(view), '')
            return subprocess.CompletedProcess(cmd, label_rc, '', 'no access' if label_rc else '')

        def call(path: str, body: object = None, **k: object) -> dict[str, object]:
            if body is None:
                return TASK if task is None else task
            noted.append((path, body))
            return {}

        def connect(where: tuple[str, int], timeout: float = 0):
            self.woke.append(where)
            if self.wake_fails:
                raise ConnectionRefusedError(where)
            if self.wake_error:
                raise self.wake_error
            return mock.MagicMock()

        with mock.patch.object(cli.subprocess, 'run', run), mock.patch.object(cli, 'call', call), \
                mock.patch.object(cli, 'author', return_value=me), \
                mock.patch.object(cli, 'local_head', return_value=None), \
                mock.patch.object(cli.socket, 'create_connection', connect):
            cli.cmd_ready(argparse.Namespace(id=7, url=url, head=head))
        return ran, noted

    def setUp(self):
        self.woke: list[tuple[str, int]] = []
        self.wake_fails = False
        self.wake_error: Exception | None = None

    def test_a_bad_wake_setting_still_leaves_the_hand_off_done(self):
        self.wake_error = ValueError('bad host')  # e.g. an empty label in the name: not an OSError
        _, noted = self.ready()  # no traceback after the note: the hand-off stands
        self.assertEqual(len(noted), 1)

    def test_a_hand_off_wakes_the_gate_at_once(self):
        self.ready()
        self.assertEqual(self.woke, [('devbox', 7655)])  # the example settings' agent.gate_wake

    def test_a_gate_that_does_not_answer_still_leaves_the_hand_off_done(self):
        self.wake_fails = True
        _, noted = self.ready()  # no SystemExit: the 10-minute pass picks it up
        self.assertEqual(len(noted), 1)
        self.assertEqual(self.woke, [('devbox', 7655)])

    def test_an_open_pr_is_labelled_and_its_checked_head_noted(self):
        ran, noted = self.ready()
        self.assertIn(['gh', 'api', '-X', 'POST', 'repos/o/app/issues/4/labels', '-f', 'labels[]=agent-run'], ran)
        self.assertEqual(noted, [('/api/tasks/7/comments', {'text': f'🟢 Ready for the merge gate: {URL} at {HEAD}',
                                                            'author': 'Claude Code abcdef12'})])

    def test_a_pr_in_a_repo_of_his_own_without_a_rules_file_is_handed_over_too(self):
        """`snow-game` is in the example settings' `agent.merge_default.own`. The gate decides by its built-in rule; the
        hand-off itself asks GitHub for no rules file."""
        url = 'https://github.com/example-user/snow-game/pull/9'
        ran, noted = self.ready(url, {'url': url, 'state': 'OPEN', 'isDraft': False, 'headRefOid': HEAD},
                                task=dict(TASK, project='snow-game', comments=[{'text': f'👉 PR {url}: a level'}]))
        self.assertEqual(ran[1:], [['gh', 'api', '-X', 'POST', 'repos/example-user/snow-game/issues/9/labels',
                                    '-f', 'labels[]=agent-run']])
        self.assertEqual(ran[0][:3], ['gh', 'pr', 'view'])
        self.assertIn(f'🟢 Ready for the merge gate: {url} at {HEAD}', str(noted))

    def test_the_note_carries_githubs_own_spelling_of_the_pr(self):
        _, noted = self.ready(url='https://github.com/O/App/pull/4')  # typed in other case: GitHub's url is noted
        self.assertIn(URL, str(noted))

    def test_the_note_is_what_the_gate_reads(self):
        agent = load('task_agent_ready_rx', os.path.join(ROOT, 'client', 'task-agent'))
        _, noted = self.ready()
        found = agent.READY.search(str(noted[0][1]))
        self.assertIsNotNone(found)
        self.assertEqual(found.groups() if found else None, (URL, HEAD))

    def test_nothing_is_handed_over_unless_it_is_the_right_task_pr_and_head(self):
        cases = {
            'an issue link': lambda: self.ready(url='https://github.com/o/app/issues/4'),
            'merged': lambda: self.ready(pr={'url': URL, 'state': 'MERGED', 'isDraft': False, 'headRefOid': HEAD}),
            'draft': lambda: self.ready(pr={'url': URL, 'state': 'OPEN', 'isDraft': True, 'headRefOid': HEAD}),
            'label failed': lambda: self.ready(label_rc=1),
            'task done': lambda: self.ready(task=dict(TASK, status='done')),  # the gate reads only doing tasks
            "another repo's task": lambda: self.ready(task=dict(TASK, project='web')),
            'PR never noted': lambda: self.ready(task=dict(TASK, comments=[])),
            'only /pull/42 noted': lambda: self.ready(task=dict(TASK, comments=[{'text': f'see {URL}2'}])),
            'pushed after the checks': lambda: self.ready(head='d' * 40),
            'no head known': lambda: self.ready(head=None),  # no checkout and no --head
            'not a session': lambda: self.ready(me='agent'),
        }
        for name, attempt in cases.items():
            with self.subTest(name), self.assertRaises(SystemExit):
                attempt()
        self.assertEqual(self.woke, [])  # a refused hand-off never wakes the gate


if __name__ == '__main__':
    unittest.main()
