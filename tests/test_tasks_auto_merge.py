"""`tasks ready` in a repo GitHub merges by itself (Beacon since 2026-12-15): auto-merge on, no merge gate hand-off."""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')  # the example settings, never the box's own


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, os.path.join(ROOT, *path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


RULES = [{'type': 'pull_request'},
         {'type': 'required_status_checks', 'parameters': {'required_status_checks': [{'context': 'check (x)'},
                                                                                      {'context': 'ai-review'}]}}]
PR = {'url': 'https://github.com/o/app/pull/4', 'state': 'OPEN', 'isDraft': False, 'headRefOid': 'a' * 40}
TASK = {'id': 7, 'status': 'doing', 'project': 'app', 'comments': [{'text': f"PR {PR['url']}: does x"}]}


class Ready(unittest.TestCase):
    def setUp(self):
        self.cli = load('tasks_auto_merge_cli', ('client', 'tasks'))
        self.ran, self.posted, self.rules = [], [], RULES

    def run_gh(self, cmd, **_kw):
        self.ran.append(cmd)
        if cmd[:3] == ['gh', 'pr', 'view']:
            return subprocess.CompletedProcess(cmd, 0, json.dumps(PR), '')
        if cmd[:2] == ['gh', 'api'] and cmd[2].endswith('/rules/branches/main'):
            return subprocess.CompletedProcess(cmd, 0, json.dumps(self.rules), '')
        return subprocess.CompletedProcess(cmd, 0, '', '')

    def call(self, path, body=None, *_a, **_k):
        if body is not None:
            self.posted.append((path, body['text']))
            return {}
        return TASK

    def ready(self):
        out = io.StringIO()
        with mock.patch.object(self.cli.subprocess, 'run', self.run_gh), \
                mock.patch.object(self.cli, 'call', self.call), \
                mock.patch.object(self.cli, 'author', lambda: 'Claude Code abcdef12'), \
                mock.patch.object(self.cli, 'wake_gate', lambda: False), contextlib.redirect_stdout(out):
            self.cli.cmd_ready(SimpleNamespace(id=7, url=PR['url'], head=PR['headRefOid']))
        return out.getvalue()

    def test_a_repo_whose_rules_require_the_ai_review_turns_on_githubs_auto_merge(self):
        said = self.ready()
        merge = [c for c in self.ran if c[:3] == ['gh', 'pr', 'merge']]
        self.assertEqual(merge, [['gh', 'pr', 'merge', PR['url'], '--auto', '--squash', '--match-head-commit',
                                  PR['headRefOid']]])
        self.assertEqual(self.posted, [('/api/tasks/7/comments', f"🟢 Auto-merge on: {PR['url']} at {PR['headRefOid']}")])
        self.assertIn('merges by itself once its required checks are green', said)

    def test_a_repo_without_it_is_handed_to_the_merge_gate_as_before(self):
        self.rules = RULES[:1]
        said = self.ready()
        self.assertFalse([c for c in self.ran if c[:3] == ['gh', 'pr', 'merge']])
        self.assertTrue(self.posted[0][1].startswith('🟢 Ready for the merge gate: '))
        self.assertIn('handed to the merge gate', said)

    def test_a_refused_auto_merge_says_why_and_notes_nothing(self):
        plain = self.run_gh

        def refuse(cmd, **kw):
            if cmd[:3] == ['gh', 'pr', 'merge']:
                return subprocess.CompletedProcess(cmd, 1, '', 'auto-merge is not allowed for this repository')
            return plain(cmd, **kw)
        self.run_gh = refuse
        with self.assertRaises(SystemExit) as e:
            self.ready()
        self.assertIn('auto-merge is not allowed', str(e.exception))
        self.assertEqual(self.posted, [])


class TaskAgentLabel(unittest.TestCase):
    def test_the_task_agent_reads_the_same_rule(self):
        agent = load('task_agent_auto_merge', ('client', 'task-agent'))
        with mock.patch.object(agent, 'gh_json', lambda args, env: RULES):
            self.assertTrue(agent.github_merges('o/app', {}))
        with mock.patch.object(agent, 'gh_json', lambda args, env: RULES[:1]):
            self.assertFalse(agent.github_merges('o/app', {}))


if __name__ == '__main__':
    unittest.main()
