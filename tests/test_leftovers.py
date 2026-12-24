"""Leftovers (task 2763): one old output offered in a new chat, capped, logged, and a trial that ends itself."""
import os

os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'hub'))
import week
from cardrules import CardRules
from endings import Endings
from leftovers import DAY, Leftovers, pitches
from test_endings import cli
from test_tasks import LiveHub

NOW = time.time()


def lead(name, days=10, **more):
    day = time.strftime('%Y-%m-%d', time.localtime(NOW - days * DAY))
    return {'name': name, 'project': 'sites', 'status': 'drafted', 'touched': day, 'next': 'Send it', **more}


class Pitches(unittest.TestCase):
    def test_only_open_finished_client_pitches_longest_wait_first(self):
        got = pitches([lead('New', 3), lead('Old', 30), lead('Sent', status='sent'), lead('Job', project='job-search'),
                       lead('Held', next='Do not send yet: redesign'),
                       lead('Curly', next='Don\u2019t send'), lead('No day', touched='')], NOW)
        self.assertEqual([i['title'] for i in got], ['Pitch for Old', 'Pitch for New'])


class Hub(LiveHub):
    """A live hub with two unsent pitches; tests/test_leftover_chat.py shares it."""
    def setUp(self):
        super().setUp()
        h = self.server.Handler
        self.rules = CardRules(h.store, h.questions.get, None, os.path.join(self.tmp.name, 'none.md'))
        self.endings = Endings(h.store, h.questions)
        self.leads = [lead('Gym', 30), lead('Bakery', 5)]
        self.left = h.leftovers = Leftovers(h.store, mock.Mock(page=lambda: {'leads': self.leads}), self.endings,
                                            {'on': True, 'daily': 3, 'trial_days': 14}, 'none.db')
        self.threads = []
        for p in (mock.patch.object(week, 'read_corpus', lambda *a: self.threads),
                  mock.patch.dict(os.environ, {'HOME': tempfile.mkdtemp(), 'TASKS_TOKEN': 'tok',
                                               'TASKS_HOOKS': '1', 'TASKS_NAMES': '0'}),
                  mock.patch.object(cli, 'URL', self.base), mock.patch.object(cli, 'manual_here', lambda: False)):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop('BEACON_AGENT', None)

    def tearDown(self):
        del self.server.Handler.leftovers
        super().tearDown()

    def session(self, sid, days=3, typed=5, auto=False, **f):
        e = self.endings.post({'session_id': sid, 'line': '⚠️ Not live yet', 'next': 'Tap Merge', 'title': sid, **f})
        with self.server.Handler.store.connect() as con:
            con.execute('UPDATE endings SET updated_at = ? WHERE id = ?', (NOW - days * DAY, e['id']))
        self.threads.append({'id': sid, 'typed': typed, 'auto': auto})

    def shift(self, days):
        with self.server.Handler.store.connect() as con:
            con.execute('UPDATE card_checks SET ts = ts - ?', (days * DAY,))

    def titles(self):
        self.left.read_his()
        return [i['title'] for i in self.left.pool(time.time())]


class Offers(Hub, unittest.TestCase):
    def test_only_his_own_unfinished_sessions_with_a_next_step(self):
        self.leads = []
        self.session('his')
        self.session('job', auto=True)
        self.session('one-liner', typed=1)
        self.session('fresh', days=0)
        self.session('old', days=30)
        self.session('no-step', next='')
        self.session('settled', next='Nothing for you to do')
        tasks = self.server.Handler.tasks
        for sid, change in (('closed', {'status': 'done'}), ('moving', {'status': 'doing'}), ('planned', {'due': '2099-01-07'})):
            self.session(sid)
            t = tasks.create({'title': sid, 'project': 'web'})
            tasks.link(t['id'], f'Claude Code:{sid}')
            tasks.update(t['id'], change)
        self.session('card-gone', line='❓ Which one?', actions=['A', 'B'])  # its card left the deck unanswered
        self.server.Handler.questions.withdraw(self.server.Handler.questions.list('open')[-1]['id'], 'stale')
        self.assertEqual(sorted(self.titles()), ['card-gone', 'his'])

    def test_taken_in_turn_three_a_day_and_a_settled_one_gives_its_slot_back(self):
        self.session('his')
        self.titles()
        first, second = self.left.offer('a'), self.left.offer('b')
        self.assertEqual((first['title'], second['title']), ('Pitch for Gym', 'his'))
        self.left.answer(second['id'], 'gone', '', None)
        self.assertEqual(self.left.offer('c')['title'], 'Pitch for Bakery')
        self.leads += [lead('A'), lead('B')]
        self.titles()
        self.assertIsNotNone(self.left.offer('d'))
        self.assertIsNone(self.left.offer('e'))

    def test_writing_needs_the_token(self):
        self.assertIn(self.call('/api/leftovers/next', {'session_id': 'x'}, {'X-Forwarded-For': self.SERVER_IP})[0], (401, 403))


if __name__ == '__main__':
    unittest.main()
