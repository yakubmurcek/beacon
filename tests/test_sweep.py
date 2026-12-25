"""tasks-sweep: what it may close."""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')  # the example settings, never the box's own
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
loader = importlib.machinery.SourceFileLoader('tasks_sweep', os.path.join(ROOT, 'client', 'tasks-sweep'))
spec = importlib.util.spec_from_loader('tasks_sweep', loader)
sweep = importlib.util.module_from_spec(spec)
loader.exec_module(sweep)


def task(i, status='todo', tags=()):
    return {'id': i, 'status': status, 'tags': list(tags)}


class SettleTest(unittest.TestCase):
    def verdicts(self, decisions, tasks):
        return {d['id']: d['verdict'] for d in sweep.settle(decisions, tasks)}

    def test_ideas_and_live_sessions_are_never_judged(self):
        ts = [{'id': 1, 'status': 'todo', 'tags': ['auto'], 'created_at': 2},
              {'id': 2, 'status': 'todo', 'tags': ['auto', 'claude'], 'created_at': 3},
              {'id': 3, 'status': 'doing', 'tags': [], 'created_at': 1},
              {'id': 4, 'status': 'todo', 'tags': [], 'created_at': 1}]
        self.assertEqual([t['id'] for t in sweep.judgeable(ts)], [4, 2])

    def test_of_two_tasks_pointing_at_each_other_one_stays(self):
        d = [{'id': 1, 'verdict': 'duplicate', 'duplicate_of': 2, 'evidence': ''},
             {'id': 2, 'verdict': 'duplicate', 'duplicate_of': 1, 'evidence': ''}]
        self.assertEqual(sorted(self.verdicts(d, [task(1), task(2)]).values()), ['duplicate', 'open'])

    def test_a_duplicate_of_a_kept_or_done_task_closes(self):
        d = [{'id': 1, 'verdict': 'duplicate', 'duplicate_of': 2, 'evidence': ''},
             {'id': 3, 'verdict': 'duplicate', 'duplicate_of': 4, 'evidence': ''}]
        self.assertEqual(self.verdicts(d, [task(1), task(2), task(3), task(4, 'done')]), {1: 'duplicate', 3: 'duplicate'})

    def test_a_duplicate_of_a_missing_parked_or_dropped_task_stays(self):
        d = [{'id': 1, 'verdict': 'duplicate', 'duplicate_of': 9, 'evidence': ''},
             {'id': 2, 'verdict': 'duplicate', 'duplicate_of': 5, 'evidence': ''},
             {'id': 3, 'verdict': 'duplicate', 'duplicate_of': 6, 'evidence': ''}]
        tasks = [task(1), task(2), task(3), task(5, tags=['parked']), task(6, 'dropped')]
        self.assertEqual(self.verdicts(d, tasks), {1: 'open', 2: 'open', 3: 'open'})


class GetTest(unittest.TestCase):
    """The hub read waits out a network that is not up yet (the catch-up run right after a boot)."""

    def setUp(self):
        self.real = sweep.urllib.request.urlopen
        self.addCleanup(setattr, sweep.urllib.request, 'urlopen', self.real)

    def fake(self, failures):
        import io
        calls = []

        def urlopen(url, timeout=None):
            calls.append(url)
            if len(calls) <= len(failures):
                raise failures[len(calls) - 1]
            return io.BytesIO(b'{"tasks": [{"id": 1}]}')
        sweep.urllib.request.urlopen = urlopen
        return calls

    def test_name_resolution_failure_is_retried(self):
        calls = self.fake([sweep.urllib.error.URLError('Temporary failure in name resolution')] * 2)
        self.assertEqual(sweep.get('/api/tasks', wait=1, pause=0), [{'id': 1}])
        self.assertEqual(len(calls), 3)

    def test_gives_up_after_the_wait(self):
        self.fake([sweep.urllib.error.URLError('down')] * 1000)
        with self.assertRaises(sweep.urllib.error.URLError):
            sweep.get('/api/tasks', wait=0, pause=0.01)

    def test_http_error_raises_at_once(self):
        calls = self.fake([sweep.urllib.error.HTTPError('u', 500, 'boom', {}, None)])
        with self.assertRaises(sweep.urllib.error.HTTPError):
            sweep.get('/api/tasks', wait=60, pause=0)
        self.assertEqual(len(calls), 1)


class JudgeTest(unittest.TestCase):
    def setUp(self):
        for seen in (sweep.COST, sweep.FAILED):
            self.addCleanup(seen.clear)

    def judge(self, **answer):
        got = sweep.subprocess.CompletedProcess([], 0, sweep.json.dumps(answer), '')
        with mock.patch.object(sweep.subprocess, 'run', return_value=got), contextlib.redirect_stderr(io.StringIO()):
            return sweep.judge('p', [{'id': 1, 'created_at': 1, 'status': 'todo', 'title': 'T'}], [], [], [], None, 'low')

    def test_a_dead_login_is_a_failed_call_not_an_empty_verdict(self):
        self.assertEqual(self.judge(is_error=True, result='Please run /login', total_cost_usd=0), [])
        self.assertEqual(sweep.FAILED, ['p'])

    def test_no_decisions_is_an_answer(self):
        self.assertEqual(self.judge(structured_output={'decisions': []}, total_cost_usd=0.1), [])
        self.assertEqual(sweep.FAILED, [])


class ApplyTest(unittest.TestCase):
    """A close is for the task as it was judged, and only a real close is counted."""

    def apply(self, tasks, decisions, park=(), out='', code=0):
        self.ran = []

        def helper(cmd, **kw):
            self.ran.append(cmd[1:3])
            return sweep.subprocess.CompletedProcess(cmd, code, out, 'no')
        with mock.patch.object(sweep, 'get', side_effect=lambda path: tasks[int(path.rsplit('/', 1)[1])]), \
                mock.patch.object(sweep, 'helper', helper), contextlib.redirect_stderr(io.StringIO()):
            return sweep.apply(decisions, list(park))

    def test_a_task_taken_or_touched_since_it_was_judged_stays(self):
        tasks = {1: {'status': 'todo', 'updated_at': 5}, 2: {'status': 'doing', 'updated_at': 5},
                 3: {'status': 'todo', 'updated_at': 9}, 4: {'status': 'doing', 'updated_at': 9}}
        d = [{'id': i, 'verdict': 'done', 'evidence': 'e', 'seen': 5} for i in (1, 2, 3)]
        d.append({'id': 4, 'verdict': 'done', 'evidence': 'e'})  # from an --out file that did not say when
        self.assertEqual(self.apply(tasks, d), (1, 0))
        self.assertEqual(self.ran, [['done', '1']])

    def test_a_close_held_for_its_pr_and_a_failed_park_are_not_counted(self):
        tasks = {1: {'status': 'todo', 'updated_at': 5}}
        d = [{'id': 1, 'verdict': 'done', 'evidence': 'e', 'seen': 5}]
        self.assertEqual(self.apply(tasks, d, out='#1  T  [p]  doing  #awaiting-merge'), (0, 0))
        self.assertEqual(self.apply(tasks, [], [{'id': 1, 'tags': [], 'updated_at': 5}], code=1), (0, 0))
        self.assertEqual(self.ran, [['set', '1']])  # no "parked" note on a task that is not


class ReadTest(unittest.TestCase):
    def test_closed_tasks_never_push_the_oldest_open_one_out(self):
        """A hub like the real one: newest change first, 2000 a call at most."""
        rows = [{'id': i, 'project': 'p', 'title': 'T', 'tags': [], 'created_at': 1, 'updated_at': i, 'closed_at': 9e9,
                 'status': 'todo' if i == 1 else 'done'} for i in range(1, 2101)]

        def get(path):
            q = dict(x.split('=') for x in path.split('?')[1].split('&'))
            groups = {'all': ('todo', 'doing', 'done', 'dropped'), 'open': ('todo', 'doing')}
            want = groups.get(q['status'], q['status'].split(','))
            return [t for t in rows[::-1] if t['status'] in want][:min(int(q['limit']), 2000)]
        judged = []
        with mock.patch.object(sweep, 'get', get), mock.patch.object(sweep, 'repo_for', return_value=None), \
                mock.patch.object(sweep, 'judge', side_effect=lambda p, batch, *a: judged.extend(batch) or []), \
                contextlib.redirect_stderr(io.StringIO()):
            sweep.sweep(None, 2)
        self.assertEqual([t['id'] for t in judged], [1])


if __name__ == '__main__':
    unittest.main()
