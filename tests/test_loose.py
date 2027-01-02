"""Loose ends (task 2480): open PRs read from GitHub, done means merged, the four counts on top of Team."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock
from zoneinfo import ZoneInfo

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
            'updatedAt': created, 'isDraft': False, 'headRefOid': f'sha{n}',
            'headRefName': kw.get('branch', 'feature'), 'bodyText': kw.get('body', ''),
            'repository': {'name': repo, 'automerge': {'id': 'x'} if gate else None, 'ci': {'id': 'y'} if gate else None},
            'commits': {'nodes': [{'commit': {'statusCheckRollup': {'state': checks} if checks else None}}]}}


class FakeGh:
    """gh api graphql in pages, gh pr view for one PR's state."""

    def __init__(self, nodes, states=None, fail=False, rest=None):
        self.nodes, self.states, self.fail, self.calls = nodes, states or {}, fail, []
        self.rest = rest or {}  # REST path -> answer; any other path fails, as GitHub does

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        if self.fail:
            raise OSError('gh down')
        if cmd[1:3] == ['pr', 'view']:
            return SimpleNamespace(returncode=0, stdout=self.states.get(cmd[3], 'OPEN') + '\n')
        if cmd[1] == 'api' and cmd[2] != 'graphql':
            path = cmd[2].split('?')[0]
            if kw.get('check') and path not in self.rest:
                raise subprocess.CalledProcessError(1, cmd)
            return SimpleNamespace(returncode=0 if path in self.rest else 1, stdout=json.dumps(self.rest.get(path)))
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
        self.assertEqual(v['counts'], {'unmerged': 4, 'no_path': 2, 'path_unread': 0, 'no_task': 1, 'old': 1, 'red': 1,
                                       'stalled': 0, 'waiting': 0})
        self.assertEqual(v['no_path_repos'], [('site', 2)])

    def paths(self, runs, trees=None, repo='snow-game'):
        """The merge path of one PR per entry of `runs` (its head's check runs, None = GitHub did not say), in a repo with
        CI and no rules file. The example settings list `snow-game` as his own, `kovo-web` as a client's."""
        nodes, rest = [], {}
        for n, got in enumerate(runs, 1):
            nodes.append(node(repo, n, gate=False))
            nodes[-1]['repository']['ci'] = {'id': 'y'}
            at = f'repos/example-user/{repo}'
            if got is not None:
                rest[f'{at}/commits/sha{n}/check-runs'] = {'check_runs': got}
            if n in (trees or {}):
                rest[f'{at}/git/trees/sha{n}'] = {'tree': [{'type': 'blob', 'path': p} for p in trees[n]]}
        lo, _ = self.make(nodes, rest=rest)
        lo.refresh()
        self.assertIsNone(lo.error)
        return [p['path'] for p in sorted(lo.prs, key=lambda p: p['number'])]

    def refreshes(self, nodes, rest, n):
        """One Loose over `n` refreshes: how many REST calls each made, and the paths after it."""
        for x in nodes:
            x['repository']['ci'] = {'id': 'y'}
        lo, gh = self.make(nodes, rest=rest)
        out = []
        for _ in range(n):
            gh.calls = []
            lo.refresh()
            out.append((sum(c[1] == 'api' and c[2] != 'graphql' for c in gh.calls),
                        [p['path'] for p in sorted(lo.prs, key=lambda p: p['number'])]))
        return out, lo

    def heads(self, *numbers, **job):
        at, rest = 'repos/example-user/snow-game', {}
        for n in numbers:
            rest[f'{at}/commits/sha{n}/check-runs'] = {'check_runs': [self.job('tests', **job)]}
            rest[f'{at}/git/trees/sha{n}'] = {'tree': [{'type': 'blob', 'path': 'a.test.ts'}]}
        return rest

    def test_a_head_whose_run_is_over_is_read_once(self):
        nodes = [node('snow-game', n, gate=False) for n in (1, 2, 3)]
        nodes[2]['updatedAt'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())  # pushed now: more jobs may come
        rest = self.heads(1, 2, 3)
        rest.update({k: v for k, v in self.heads(2, conclusion=None).items() if 'check-runs' in k})  # still runs
        out, _ = self.refreshes(nodes, rest, 2)
        self.assertEqual(out, [(6, ['gate'] * 3), (4, ['gate'] * 3)])

    def test_a_new_push_is_read_again_and_a_gone_head_is_forgotten(self):
        nodes, rest = [node('snow-game', 1, gate=False)], self.heads(1)
        _, lo = self.refreshes(nodes, rest, 1)
        nodes[0]['headRefOid'] = 'sha2'
        rest['repos/example-user/snow-game/commits/sha2/check-runs'] = {'check_runs': [self.job('lint')]}
        lo.refresh()
        self.assertEqual(lo.prs[0]['path'], 'none')
        self.assertEqual([head for _, head in lo.tested.known], ['sha2'])

    def test_a_refresh_reads_a_few_heads_and_says_the_rest_are_not_read_yet(self):
        nodes = [node('snow-game', n, gate=False) for n in range(1, 6)]
        with mock.patch.object(loose, 'NEW_READS', 2):
            out, lo = self.refreshes(nodes, self.heads(2, 3, 4, 5), 3)  # 1 never answers and must not hold up the others
        self.assertEqual([sum(p == 'unread' for p in paths) for _, paths in out], [4, 2, 1])
        self.assertEqual(out[-1][1], ['unread', 'gate', 'gate', 'gate', 'gate'])
        self.assertTrue(all(calls <= 4 for calls, _ in out))
        counts = lo.view()['counts']
        self.assertEqual((counts['no_path'], counts['path_unread']), (0, 1))

    @staticmethod
    def job(name, conclusion='success', app='github-actions'):
        return {'name': name, 'status': 'completed' if conclusion else 'in_progress', 'conclusion': conclusion,
                'app': {'slug': app}}

    def test_a_repo_of_his_own_without_a_rules_file_has_a_merge_path_only_when_a_job_runs_its_tests(self):
        job = self.job
        def path(*names, files=('a.test.ts',), repo='snow-game', **how):
            return self.paths([[job(n, **how) for n in names]], {1: files}, repo)[0]
        for name in ('unit tests', 'tests', 'unit', 'unit (3.12)', 'CI / e2e', 'build and test', 'check', 'pytest'):
            self.assertEqual(path(name), 'gate', name)
            self.assertEqual(path(name, files=['src/a.ts']), 'none', f'{name}: the PR has no test file')
        self.assertEqual((path('tests', conclusion=None), path('tests', conclusion='failure')), ('gate', 'gate'))
        for name in ('deploy to test', 'check systemd unit', 'lint tests', 'test secrets scan', 'smoke the preview', 'gitleaks'):
            self.assertEqual(path(name), 'none', name)
        self.assertEqual(path('tests', conclusion='skipped'), 'none')
        self.assertEqual(path('tests', app='vercel'), 'none')
        self.assertEqual(path('unit tests', repo='kovo-web'), 'none')
        self.assertEqual(self.paths([[], None]), ['none', 'unread'])

    def test_a_job_named_check_counts_only_when_the_prs_own_files_have_tests(self):
        check = [self.job('check')]
        self.assertEqual(self.paths([check, check, check], {1: ['src/a.test.ts'], 2: ['src/a.ts']}), ['gate', 'none', 'unread'])
        other = ['docs/product.spec.md', 'src/data.test.json', 'a.spec.yml', 'a.test.snap', 'a.test.ts.snap']
        self.assertEqual(self.paths([check, check], {1: other, 2: [*other, 'e2e/a.spec.mjs']}), ['none', 'gate'])

    def held_task(self, title='Ship the strip'):
        t = self.tasks.create({'title': title, 'project': 'beacon', 'status': 'doing'})
        url = f'{GH}/beacon/pull/7'
        self.tasks.comment(t['id'], f'PR opened: {url}', author='agent')
        lo, gh = self.make([node('beacon', 7)])
        lo.refresh()
        return t['id'], url, lo, gh

    def test_a_task_with_its_own_pr_open_stays_doing_until_github_shows_the_merge(self):
        tid, url, lo, gh = self.held_task()
        got = self.tasks.update(tid, {'status': 'done'})
        self.assertEqual(got['status'], 'doing')
        self.assertIn(HOLD_TAG, got['tags'])
        self.assertTrue(got['comments'][-1]['text'].startswith(loose.WAIT_NOTE))
        self.tasks.update(tid, {'status': 'done'})  # a retried done: no second note
        self.assertEqual(sum(c['text'].startswith(loose.WAIT_NOTE) for c in self.tasks.get(tid)['comments']), 1)
        gh.nodes, gh.states = [], {url: 'MERGED'}
        lo.refresh()
        got = self.tasks.get(tid)
        self.assertEqual(got['status'], 'done')
        self.assertNotIn(HOLD_TAG, got['tags'])

    def test_a_tasks_own_open_pr_is_the_one_that_names_it_or_that_it_hands_in(self):
        ids = [self.tasks.create({'title': f'T{n}', 'project': 'site'})['id'] for n in range(5)]
        self.tasks.comment(ids[1], f'👉 PR {GH}/site/pull/2 (a → main): x')
        self.tasks.comment(ids[1], 'his answer: go on')
        self.tasks.comment(ids[2], f"like {GH}/site/pull/3, which is another task's")
        self.tasks.comment(ids[3], f'👉 PR {GH}/site/pull/9 (a → main): merged long ago')
        self.tasks.comment(ids[4], f'🟢 Ready for the merge gate: {GH}/site/pull/3 at {"c" * 40}')
        lo, gh = self.make([node('site', 1, body=f'http://beacon/#/task/{ids[0]}'), node('site', 2), node('site', 3)])
        lo.refresh()
        self.assertEqual(lo.view()['own_pr'], [ids[0], ids[1], ids[4]])
        gh.fail, lo.read_at = True, 0
        lo.refresh()
        self.assertIsNone(lo.view()['own_pr'])  # an old list says nothing about now

    def test_a_merge_with_another_pr_still_open_never_says_done(self):
        tid, url, lo, gh = self.held_task()
        self.tasks.update(tid, {'status': 'done'})
        gh.nodes, gh.states = [node('beacon', 8, body=f'Task #{tid}: part two')], {url: 'MERGED'}
        self.tasks.comment(tid, f'Part two: {GH}/beacon/pull/8', author='agent')
        lo.refresh()
        got = self.tasks.get(tid)
        self.assertEqual(got['status'], 'doing')
        self.assertFalse([c['text'] for c in got['comments'] if c['text'].startswith('✅')])

    def test_a_pr_closed_unmerged_puts_the_task_back_on_his_list_without_the_tag(self):
        tid, url, lo, gh = self.held_task()
        self.assertEqual(self.tasks.update(tid, {'status': 'done'})['status'], 'doing')
        gh.nodes, gh.states = [], {url: 'CLOSED'}
        lo.refresh()
        got = self.tasks.get(tid)
        self.assertEqual(got['status'], 'todo')
        self.assertNotIn(HOLD_TAG, got['tags'])

    def test_the_hold_asks_him_nothing_and_leaves_his_open_question_alone(self):
        tid, _, _, _ = self.held_task()
        self.tasks.comment(tid, '⏳ Blue or green?', author='agent')
        self.tasks.comment(tid, f'Still on {GH}/beacon/pull/7', author='agent')
        before = [q['id'] for q in self.questions.list()]
        self.tasks.update(tid, {'status': 'done'})
        self.assertEqual([q['id'] for q in self.questions.list()], before)
        self.assertEqual(len(before), 1)

    def test_a_pr_merged_a_second_ago_never_holds_the_close(self):
        tid, url, _, gh = self.held_task()
        gh.states = {url: 'MERGED'}  # the cached read still lists it open
        self.assertEqual(self.tasks.update(tid, {'status': 'done'})['status'], 'done')

    def test_only_its_own_pr_holds_a_task(self):
        t = self.tasks.create({'title': 'Unrelated', 'project': 'beacon', 'status': 'doing'})
        self.tasks.comment(t['id'], f'Blocked by {GH}/site/pull/9 for a while', author='agent')
        self.tasks.comment(t['id'], 'Worked around it, no PR needed.', author='agent')
        lo, _ = self.make([node('site', 9, body='Like task 1776 did'), node('beacon', 10, body=f'Task #{t["id"]}x')])
        lo.refresh()
        self.assertEqual(lo.held(t['id']), [])  # an old mention without its marker, a marker never named on the task
        self.assertEqual(self.tasks.update(t['id'], {'status': 'done'})['status'], 'done')

    def test_a_closed_task_is_never_reopened_by_the_hold(self):
        tid, _, _, _ = self.held_task()
        with self.store.connect() as con:
            con.execute("UPDATE tasks SET status = 'done' WHERE id = ?", (tid,))
        self.assertEqual(self.tasks.update(tid, {'status': 'done'})['status'], 'done')

    def test_a_held_task_is_not_also_stalled(self):
        tid, _, lo, _ = self.held_task()
        self.tasks.update(tid, {'status': 'done'})
        with self.store.connect() as con:
            con.execute('UPDATE tasks SET updated_at = ? WHERE id = ?', (time.time() - 5 * 86400, tid))
        self.assertEqual(lo.view()['counts']['stalled'], 0)

    def test_a_read_cut_short_is_an_error_not_a_low_count(self):
        lo, _ = self.make([node('beacon', n) for n in range(5)])
        with mock.patch.object(loose, 'PAGES', 2):
            lo.refresh()
        self.assertEqual(lo.view()['error'], 'GitHub not read')
        self.assertIsNone(lo.view()['counts']['unmerged'])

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
            con.execute('UPDATE tasks SET updated_at = ? WHERE id = ?', (time.time() - 2.5 * 86400, old['id']))
        self.questions.create({'question': 'Pick one?', 'project': 'beacon', 'options': ['a', 'b'], 'kind': 'choice',
                               'context': 'x'})
        lo, _ = self.make([])
        lo.refresh()
        v = lo.view()
        self.assertEqual([s['title'] for s in v['stalled']], ['Forgotten ask'])
        self.assertEqual(v['stalled'][0]['idle_days'], 2)
        self.assertEqual(v['counts']['waiting'], 1)

    def test_doing_idle_three_days_goes_back_to_todo_unless_someone_is_on_it(self):
        def new(title, **kw):
            return self.tasks.create({'title': title, 'project': 'beacon', 'status': 'doing', **kw})['id']
        idle = new('Forgotten', tags=['claude', 'marketing'])
        fresh = new('Two days quiet')
        with_pr = new('PR open')
        pr_closed = new('PR closed')
        live = new('Session at work')
        self.tasks.comment(with_pr, f'👉 PR {GH}/beacon/pull/8 (x → main)', author='agent')
        self.tasks.comment(pr_closed, f'👉 PR {GH}/beacon/pull/9 (x → main)', author='agent')
        with self.store.connect() as con:
            con.execute('UPDATE tasks SET updated_at = ? WHERE id != ?', (time.time() - 4 * 86400, fresh))
            con.execute('UPDATE tasks SET updated_at = ? WHERE id = ?', (time.time() - 2 * 86400, fresh))
            con.execute('INSERT INTO task_sessions (task_id, session_id, linked_at) VALUES (?, ?, 1)', (live, 's-live'))
        lo, _ = self.make([node('beacon', 8)])
        sessions = [{'id': 's-live', 'state': 'working', 'idle_s': 5}]
        with mock.patch.object(self.store, 'live_now', return_value={'machines': [{'sessions': sessions}]}):
            lo.refresh()
        status = {t: self.tasks.get(t)['status'] for t in (idle, fresh, with_pr, pr_closed, live)}
        self.assertEqual(status, {idle: 'todo', fresh: 'doing', with_pr: 'doing', pr_closed: 'todo', live: 'doing'})
        t = self.tasks.get(idle)
        self.assertEqual(t['tags'], ['marketing'])  # no `claude`: the task agent starts nothing by itself
        self.assertEqual(t['comments'][-1]['text'], loose.RELEASE_NOTE + ' Tag taken off: claude.')
        self.assertEqual(self.questions.list(limit=50), [])  # the note asks him nothing

    def test_a_jobs_own_task_and_one_due_later_stay_and_the_log_can_undo_the_rest(self):
        def new(title, **kw):
            return self.tasks.create({'title': title, 'project': 'beacon', 'status': 'doing', **kw})['id']
        job = new('A job filed this', tags=['auto', 'claude'])
        later = new('Due in a while', due='2999-01-02')
        timed = new('Due at an hour', due='2999-01-02T09:00')
        past = new('Was due', due='2020-01-02', tags=['claude', 'marketing'])
        plain = new('No tag', tags=['web'])
        with self.store.connect() as con:
            con.execute('UPDATE tasks SET updated_at = ?', (time.time() - 5 * 86400,))
        lo, _ = self.make([])
        with self.assertLogs('beacon.loose', 'INFO') as logged:
            lo.refresh()
        self.assertEqual({t: self.tasks.get(t)['status'] for t in (job, later, timed, past, plain)},
                         {job: 'doing', later: 'doing', timed: 'doing', past: 'todo', plain: 'todo'})
        self.assertEqual(self.tasks.get(plain)['comments'][-1]['text'], loose.RELEASE_NOTE)  # no tag off: none named
        old = json.loads(next(x for x in logged.output if 'back to todo' in x).split('they had: ')[1])
        self.assertEqual({int(k): sorted(v) for k, v in old.items()}, {past: ['claude', 'marketing'], plain: ['web']})

    def test_a_due_day_counts_as_ahead_until_it_comes(self):
        now = datetime(2026, 5, 4, 12, 0, tzinfo=ZoneInfo(loose.TIMEZONE)).timestamp()
        ahead = [loose.still_ahead(d, now) for d in ('2026-05-05', '2026-05-04T13:00', '2026-05-04', '2026-05-04T11:00', '')]
        self.assertEqual(ahead, [True, True, False, False, False])

    def test_a_held_task_or_a_blind_github_read_releases_nothing(self):
        tid, _, lo, _ = self.held_task()
        self.tasks.update(tid, {'status': 'done'})  # held: stays doing with the merge tag
        other = self.tasks.create({'title': 'Old', 'project': 'beacon', 'status': 'doing'})['id']
        with self.store.connect() as con:
            con.execute('UPDATE tasks SET updated_at = ?', (time.time() - 9 * 86400,))
        self.assertEqual(lo.release(time.time()), [other])
        self.assertEqual(self.tasks.get(tid)['status'], 'doing')
        blind, _ = self.make([], fail=True)
        again = self.tasks.create({'title': 'Old too', 'project': 'beacon', 'status': 'doing'})['id']
        with self.store.connect() as con:
            con.execute('UPDATE tasks SET updated_at = ? WHERE id = ?', (time.time() - 9 * 86400, again))
        blind.refresh()
        self.assertEqual(self.tasks.get(again)['status'], 'doing')

    def test_waits_by_design_his_open_question_and_prs_he_cannot_see_keep_a_task_doing(self):
        def new(title, **kw):
            return self.tasks.create({'title': title, 'project': 'beacon', 'status': 'doing', **kw})['id']
        parked = new('Waits for the publish', tags=['publish-wait'])
        planned = new('Goes on later', tags=['claude'], body='**Not before 2999-01-02T06:00** (hand-off: waits)')
        due = new('Its day came', body='Not before 2020-01-02')
        asked = new('Asked him')
        marked = new('Its PR names it')
        foreign = new('PR in a client repo')
        gone = new('PR in a client repo, closed')
        self.questions.create({'question': 'Pick one?', 'project': 'beacon', 'options': ['a', 'b'], 'kind': 'choice',
                               'context': 'x', 'task_id': asked})
        self.tasks.comment(foreign, 'PR https://github.com/client/app/pull/3', author='agent')
        self.tasks.comment(gone, 'PR https://github.com/client/app/pull/4', author='agent')
        with self.store.connect() as con:
            con.execute('UPDATE tasks SET updated_at = ?', (time.time() - 5 * 86400,))
        lo, _ = self.make([node('beacon', 8, body=f'http://beacon/#/task/{marked}')],
                          states={'https://github.com/client/app/pull/4': 'CLOSED'})
        lo.refresh()
        status = {t: self.tasks.get(t)['status'] for t in (parked, planned, due, asked, marked, foreign, gone)}
        self.assertEqual(status, {parked: 'doing', planned: 'doing', due: 'todo', asked: 'doing',
                                  marked: 'doing', foreign: 'doing', gone: 'todo'})

    def test_your_asks_one_true_state_each_and_jobs_left_out(self):
        def new(title, **kw):
            return self.tasks.create({'title': title, 'project': 'beacon', **kw})['id']
        ask = new('Needs a word', status='doing')
        self.questions.create({'question': 'Pick one?', 'project': 'beacon', 'options': ['a', 'b'], 'kind': 'choice',
                               'context': 'x', 'task_id': ask})
        red, open_pr, live, stuck, fresh = (new(t, status='doing') for t in ('Red PR', 'Open PR', 'Live', 'Stuck', 'Fresh'))
        queued, done = new('Not started'), new('Finished', status='done')
        new('A job filed this', tags=['auto'])
        new('Old ask', status='doing')
        with self.store.connect() as con:
            con.execute('UPDATE tasks SET updated_at = ? WHERE id = ?', (time.time() - 8 * 3600, stuck))
            con.execute("UPDATE tasks SET created_at = ? WHERE title = 'Old ask'", (time.time() - 5 * 86400,))
            con.execute('INSERT INTO task_sessions (task_id, session_id, linked_at) VALUES (?, ?, 1)', (live, 's-live'))
        lo, _ = self.make([node('beacon', 7, body=f'http://beacon/#/task/{red}', checks='FAILURE'), node('beacon', 8, body=f'http://beacon/#/task/{open_pr}')])
        lo.refresh()
        sessions = [{'id': 's-live', 'state': 'working', 'idle_s': 5}]
        with mock.patch.object(self.store, 'live_now', return_value={'machines': [{'sessions': sessions}]}):
            asks = {a['id']: a for a in lo.view()['asks']}
        self.assertEqual({k: a['state'] for k, a in asks.items()},
                         {ask: 'needs_you', red: 'red', stuck: 'stuck', open_pr: 'unmerged', live: 'working',
                          fresh: 'between', queued: 'queued', done: 'done'})  # no job's task, nothing older than 3 days
        self.assertEqual(asks[red]['pr'], f'{GH}/beacon/pull/7')
        self.assertEqual(asks[live]['session'], 's-live')
        self.assertIsNotNone(asks[ask]['question'])
        self.assertEqual(next(iter(asks)), ask)  # what needs him first


if __name__ == '__main__':
    unittest.main()
