"""tasks-sweep: what it may close."""
import importlib.machinery
import importlib.util
import os
os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')  # the example settings, never the box's own
import unittest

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


class ClosedLineTest(unittest.TestCase):
    def test_the_nightly_line_starts_with_its_emoji_and_names_no_command(self):
        for n, head in ((1, '🧹 1 úkol zavřen jako hotový podle důkazů'), (3, '🧹 3 úkoly zavřeny jako hotové podle důkazů'),
                        (7, '🧹 7 úkolů zavřeno jako hotové podle důkazů')):
            with self.subTest(n=n):
                line = sweep.closed_line(n)
                self.assertEqual(line.split('\n', 1)[0], head)
                self.assertNotIn('tasks ', line)
                self.assertLessEqual(len(head), 70)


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


if __name__ == '__main__':
    unittest.main()
