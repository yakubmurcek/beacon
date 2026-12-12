"""`tasks ready`: a session hands its checked PR to the merge gate; it never merges it itself (2026-12-12)."""
# pyright: strict
import argparse
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')
URL = 'https://github.com/o/app/pull/4'
HEAD = 'c' * 40


def load_cli():
    loader = importlib.machinery.SourceFileLoader('tasks_cli_ready', os.path.join(ROOT, 'client', 'tasks'))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader('tasks_cli_ready', loader))
    loader.exec_module(module)
    return module


class Ready(unittest.TestCase):
    def ready(self, url=URL, pr=None, label_rc=0):
        cli = load_cli()
        ran, noted = [], []
        view = {'state': 'OPEN', 'isDraft': False, 'headRefOid': HEAD} if pr is None else pr

        def run(cmd, *a, **k):
            ran.append(cmd)
            if cmd[:3] == ['gh', 'pr', 'view']:
                return subprocess.CompletedProcess(cmd, 0, json.dumps(view), '')
            return subprocess.CompletedProcess(cmd, label_rc, '', 'no access' if label_rc else '')

        with mock.patch.object(cli.subprocess, 'run', run), \
                mock.patch.object(cli, 'call', lambda path, body=None, **k: noted.append((path, body))), \
                mock.patch.object(cli, 'author', return_value='Claude Code abcdef12'):
            cli.cmd_ready(argparse.Namespace(id=7, url=url))
        return ran, noted

    def test_an_open_pr_is_labelled_and_its_checked_head_noted(self):
        ran, noted = self.ready()
        self.assertIn(['gh', 'api', '-X', 'POST', 'repos/o/app/issues/4/labels', '-f', 'labels[]=agent-run'], ran)
        self.assertEqual(noted, [('/api/tasks/7/comments', {'text': f'🟢 Ready for the merge gate: {URL} at {HEAD}',
                                                            'author': 'Claude Code abcdef12'})])
        self.assertFalse(any(c[:3] == ['gh', 'pr', 'merge'] for c in ran))  # it hands over, never merges

    def test_the_note_is_what_the_gate_reads(self):
        loader = importlib.machinery.SourceFileLoader('task_agent_ready_rx', os.path.join(ROOT, 'client', 'task-agent'))
        agent = importlib.util.module_from_spec(importlib.util.spec_from_loader('task_agent_ready_rx', loader))
        loader.exec_module(agent)
        _, noted = self.ready()
        self.assertEqual(agent.READY.search(noted[0][1]['text']).groups(), (URL, HEAD))

    def test_nothing_is_handed_over_for_a_bad_link_a_closed_or_draft_pr_or_a_failed_label(self):
        for kw in ({'url': 'https://github.com/o/app/issues/4'}, {'url': URL + '/files'},
                   {'pr': {'state': 'MERGED', 'isDraft': False, 'headRefOid': HEAD}},
                   {'pr': {'state': 'OPEN', 'isDraft': True, 'headRefOid': HEAD}}, {'label_rc': 1}):
            with self.subTest(**kw), self.assertRaises(SystemExit):
                self.ready(**kw)


if __name__ == '__main__':
    unittest.main()
