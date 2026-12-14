"""Loose ends (task 2480): open PRs read from GitHub, done means merged, the four counts on top of Team."""
import json
import os
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace

os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'hub'))
import loose
from questions import Questions
from store import Store
from tasks import HOLD_TAG, Tasks

GH = 'https://github.com/example-user'


def node(repo, n, **kw):
    """One PR as GitHub's search returns it; kw: body, branch, gate (repo has a merge path), checks, days (age)."""
    days, gate, checks = kw.get('days', 1), kw.get('gate', True), kw.get('checks', 'SUCCESS')
    created = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() - days * 86400))
    return {'number': n, 'title': f'{repo} change {n}', 'url': f'{GH}/{repo}/pull/{n}', 'createdAt': created,
            'updatedAt': created, 'isDraft': False, 'headRefName': kw.get('branch', 'feature'), 'bodyText': kw.get('body', ''),
            'repository': {'name': repo, 'automerge': {'id': 'x'} if gate else None, 'ci': {'id': 'y'} if gate else None},
            'commits': {'nodes': [{'commit': {'statusCheckRollup': {'state': checks} if checks else None}}]}}


class FakeGh:
    """gh api graphql in pages, gh pr view for one PR's state."""

    def __init__(self, nodes, states=None, fail=False):
        self.nodes, self.states, self.fail, self.calls = nodes, states or {}, fail, []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        if self.fail:
            raise OSError('gh down')
        if cmd[1:3] == ['pr', 'view']:
            return SimpleNamespace(returncode=0, stdout=self.states.get(cmd[3], 'OPEN') + '\n')
        start = int(cmd[cmd.index('-F', 5) + 1].split('=', 1)[1]) if '-F' in cmd[5:] else 0
        page = self.nodes[start:start + 2]
        more = start + 2 < len(self.nodes)
        return SimpleNamespace(returncode=0, stdout=json.dumps({'data': {'search': {
            'issueCount': len(self.nodes), 'nodes': page,
            'pageInfo': {'hasNextPage': more, 'endCursor': str(start + 2)}}}}))


class LooseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, 'u.db'))
        self.tasks = Tasks(self.store)
        self.questions = Questions(self.store, self.tasks)

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, nodes, **kw):
        gh = FakeGh(nodes, **kw)
        lo = loose.Loose(self.store, self.tasks, self.questions, run=gh, owner='example-user')
        self.tasks.hold = lo.held
        return lo, gh

    def test_reads_every_page_and_marks_path_task_and_red(self):
        t = self.tasks.create({'title': 'Linked by a note', 'project': 'beacon'})
        self.tasks.comment(t['id'], f'PR: {GH}/site/pull/3')
        lo, gh = self.make([node('beacon', 1, body='Task #2480: strip'),
                            node('beacon', 2, branch='task-2481-x', checks='FAILURE'),
                            node('site', 3, gate=False, days=9), node('site', 4, gate=False, checks=None)])
        lo.refresh()
        self.assertEqual(len([c for c in gh.calls if 'graphql' in c]), 2)  # two pages of two
        by = {p['number']: p for p in lo.prs}
        self.assertEqual(by[1]['tasks'], [2480])
        self.assertEqual(by[2]['tasks'], [2481])
        self.assertEqual(by[3]['tasks'], [t['id']])
        self.assertEqual(by[4]['tasks'], [])
        self.assertTrue(by[2]['red'] and not by[1]['red'] and not by[4]['red'])
        self.assertEqual((by[1]['path'], by[3]['path']), ('gate', 'none'))
        v = lo.view()
        self.assertEqual(v['counts'], {'unmerged': 4, 'no_path': 2, 'no_task': 1, 'old': 1, 'red': 1,
                                       'stalled': 0, 'waiting': 0})
        self.assertEqual(v['no_path_repos'], [('site', 2)])

    def test_a_task_with_its_pr_open_stays_doing_until_github_shows_the_merge(self):
        t = self.tasks.create({'title': 'Ship the strip', 'project': 'beacon', 'status': 'doing'})
        lo, gh = self.make([node('beacon', 7, body=f'http://beacon/#/task/{t["id"]}')])
        lo.refresh()
        got = self.tasks.update(t['id'], {'status': 'done'})
        self.assertEqual(got['status'], 'doing')
        self.assertIn(HOLD_TAG, got['tags'])
        self.assertIn('/beacon/pull/7 is still open', self.tasks.get(t['id'])['comments'][-1]['text'])
        # merged: it leaves the open list, the next read closes the task
        gh.nodes, gh.states = [], {f'{GH}/beacon/pull/7': 'MERGED'}
        self.tasks.comment(t['id'], f'{GH}/beacon/pull/7')  # the link the hold found it by lives on in a note
        lo.refresh()
        got = self.tasks.get(t['id'])
        self.assertEqual(got['status'], 'done')
        self.assertNotIn(HOLD_TAG, got['tags'])

    def test_a_pr_closed_unmerged_puts_the_task_back_on_his_list(self):
        t = self.tasks.create({'title': 'Try a thing', 'project': 'beacon', 'status': 'doing'})
        url = f'{GH}/beacon/pull/8'
        self.tasks.comment(t['id'], url)
        lo, gh = self.make([node('beacon', 8)])
        lo.refresh()
        self.assertEqual(self.tasks.update(t['id'], {'status': 'done'})['status'], 'doing')
        gh.nodes, gh.states = [], {url: 'CLOSED'}
        lo.refresh()
        self.assertEqual(self.tasks.get(t['id'])['status'], 'todo')

    def test_github_unread_never_blocks_done_and_the_page_says_so(self):
        t = self.tasks.create({'title': 'Anything', 'project': 'beacon', 'status': 'doing'})
        lo, _ = self.make([], fail=True)
        lo.refresh()
        self.assertEqual(self.tasks.update(t['id'], {'status': 'done'})['status'], 'done')
        v = lo.view()
        self.assertIsNone(v['counts']['unmerged'])
        self.assertEqual(v['error'], 'GitHub not read')

    def test_stalled_is_doing_untouched_for_two_days_and_waiting_is_the_open_deck(self):
        old = self.tasks.create({'title': 'Forgotten ask', 'project': 'beacon', 'status': 'doing'})
        self.tasks.create({'title': 'Fresh ask', 'project': 'beacon', 'status': 'doing'})
        with self.store.connect() as con:
            con.execute('UPDATE tasks SET updated_at = ? WHERE id = ?', (time.time() - 3 * 86400, old['id']))
        self.questions.create({'question': 'Pick one?', 'project': 'beacon', 'options': ['a', 'b'], 'kind': 'choice',
                               'context': 'x'})
        lo, _ = self.make([])
        lo.refresh()
        v = lo.view()
        self.assertEqual([s['title'] for s in v['stalled']], ['Forgotten ask'])
        self.assertEqual(v['stalled'][0]['idle_days'], 3)
        self.assertEqual(v['counts']['waiting'], 1)


if __name__ == '__main__':
    unittest.main()
