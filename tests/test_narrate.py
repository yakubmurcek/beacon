import os
os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')  # the example settings, never the box's own
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'hub'))
from narrate import Narrator  # noqa: E402


def snap(*sessions):
    return [{'machine': 'devbox', 'sessions': [dict({'state': 'working', 'idle_s': 3, 'project': 'p'}, **s) for s in sessions]}]


class NarratorTest(unittest.TestCase):
    def setUp(self):
        self.asked = []
        self.n = Narrator(None, model=lambda p: (self.asked.append(p), {'1': {'now': 'Putting the new Team page live.', 'role': 'deploy'}})[1], background=False)

    def test_a_working_session_gets_one_plain_sentence(self):
        self.n.observe(snap({'id': 'a', 'doing': '$ git push origin main', 'title': 'Team page'}))
        self.assertEqual(self.n.run_once(), 1)
        self.assertIn('$ git push origin main', self.asked[0])
        live = {'machines': snap({'id': 'a', 'doing': 'x'})}
        self.n.annotate(live)
        self.assertEqual(live['machines'][0]['sessions'][0]['now'], 'Putting the new Team page live')
        self.assertEqual(live['machines'][0]['sessions'][0]['role'], 'deploy')

    def test_nothing_new_asks_nothing(self):
        self.n.observe(snap({'id': 'a', 'doing': 'Editing a.py'}))
        self.n.run_once()
        self.n.observe(snap({'id': 'a', 'doing': 'Editing a.py'}))
        self.assertEqual(self.n.run_once(), 0)
        self.assertEqual(len(self.asked), 1)

    def test_waiting_and_quiet_sessions_are_not_narrated(self):
        self.n.observe(snap({'id': 'w', 'state': 'waiting', 'doing': '✅ done'}, {'id': 'q', 'idle_s': 900, 'doing': 'x'}))
        self.assertEqual(self.n.run_once(), 0)
        live = {'machines': snap({'id': 'w', 'state': 'waiting'})}
        self.n.annotate(live)
        self.assertNotIn('now', live['machines'][0]['sessions'][0])

    def test_with_more_at_work_than_one_call_holds_each_gets_its_turn(self):
        self.n.model = lambda p: {str(i): {'now': f'Doing thing {i}'} for i in range(1, 13)}
        for turn in range(2):
            self.n.observe(snap(*({'id': f's{i}', 'doing': f'step {turn}'} for i in range(20))))
            self.n.run_once()
        self.assertEqual(len(self.n.said), 20)

    def test_a_sentence_goes_once_the_work_moved_on_and_no_new_one_came(self):
        def now():
            live = {'machines': snap({'id': 'a'})}
            return self.n.annotate(live)['machines'][0]['sessions'][0].get('now')
        self.n.observe(snap({'id': 'a', 'doing': 'Editing a.py'}))
        self.n.run_once()
        self.n.said['a'] = (self.n.said['a'][0], 0, *self.n.said['a'][2:])
        self.assertTrue(now())  # one long command: still what it does
        self.n.model = lambda p: None  # no model answers any more
        self.n.observe(snap({'id': 'a', 'doing': 'Reading b.py'}))
        self.n.run_once()
        self.assertIsNone(now())

    def test_the_daily_cap_holds(self):
        self.n.calls = [__import__('time').time()] * 400
        self.n.observe(snap({'id': 'a', 'doing': 'Editing a.py'}))
        self.assertEqual(self.n.run_once(), 0)


if __name__ == '__main__':
    unittest.main()
