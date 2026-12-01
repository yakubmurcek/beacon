"""The desk (task 2205): 21 feature switches, one queue of what waits on his hands, and answers tagged desk."""
import os

# the example settings, never the box's own
os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'hub'))
import desk as desk_mod
from desk import Desk
from endings import Endings
from questions import APPROVAL_VIA, Questions
from store import Store
from tasks import Tasks
from test_tasks import LiveHub

AGENT = {'Authorization': 'Bearer tok'}


def waiting(sid, title, doing, ago, state='waiting'):
    return {'id': sid, 'agent': 'Claude Code', 'title': title, 'project': 'beacon', 'doing': doing,
            'state': state, 'last': time.time() - ago}


class DeskTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, 'u.db'))
        self.tasks = Tasks(self.store)
        self.qs = Questions(self.store, self.tasks)
        self.desk = Desk(self.store, self.qs, Endings(self.store, self.qs))

    def tearDown(self):
        self.tmp.cleanup()

    def live(self, machine, sessions):
        self.store.ingest(machine, [], live={'sessions': sessions})

    def test_21_features_in_three_bundles_with_their_defaults(self):
        feats = self.desk.features()
        self.assertEqual(len(feats), 21)
        self.assertEqual(len({f['key'] for f in feats}), 21)
        self.assertEqual({f['bundle'] for f in feats}, {'hands', 'talk', 'focus'})
        self.assertTrue(all(f['on'] for f in feats if f['bundle'] == 'hands'))
        self.assertFalse(any(f['on'] for f in feats if f['bundle'] != 'hands'))
        self.assertEqual(self.desk.view()['version'], 0)

    def test_a_flip_sticks_and_moves_the_version(self):
        f = self.desk.flip('focus_block', True)
        self.assertTrue(f['on'])
        self.assertFalse(f['default'])
        v = self.desk.view()
        self.assertGreater(v['version'], 0)
        self.assertTrue(next(x for x in v['features'] if x['key'] == 'focus_block')['on'])
        self.assertTrue(self.desk.enabled('focus_block'))
        self.assertTrue(self.desk.enabled('one_step'))  # never flipped: its bundle's default
        self.desk.flip('focus_block', False)
        self.assertFalse(next(x for x in self.desk.features() if x['key'] == 'focus_block')['on'])
        with self.assertRaises(ValueError):
            self.desk.flip('nope', True)
        with self.assertRaises(ValueError):
            self.desk.flip('one_step', 'yes')

    def test_queue_joins_cards_and_waiting_sessions_oldest_first(self):
        card = self.qs.create({'question': 'Ship the wall?', 'options': [{'label': 'Ship'}, {'label': 'Wait'}],
                               'default': 'Ship', 'kind': 'ship', 'project': 'beacon',
                               'session_id': 'Claude Code:has-card', 'created_at': time.time() - 600})
        self.live('devbox', [waiting('old', 'Old fix', '⚠️ Needs you to stop Play', 3600),
                             waiting('has-card', 'Carded', '❓ Ship?', 60),
                             waiting('busy', 'Busy one', 'working', 30, state='working'),
                             waiting('zombie', 'Long gone', 'x', 30 * 86400)])
        self.live('laptop', [waiting('mac', 'Mac chat', '❓ yes?', 120)])  # manual machine: outside the loop
        items = self.desk.queue()
        self.assertEqual([i['id'] for i in items], ['s:Claude Code:old', f"q:{card['id']}"])
        s, c = items
        self.assertEqual((s['kind'], s['machine'], s['say']), ('session', 'devbox', 'Old fix: Needs you to stop Play'))
        self.assertEqual((c['kind'], c['options'], c['default']), ('card', ['Ship', 'Wait'], 'Ship'))
        self.qs.later(card['id'])  # put off: out of the queue
        self.assertEqual([i['id'] for i in self.desk.queue()], ['s:Claude Code:old'])

    def test_yes_on_a_card_takes_its_pick_and_is_tagged_desk(self):
        card = self.qs.create({'question': 'Ship the wall?', 'options': [{'label': 'Ship'}, {'label': 'Wait'}],
                               'default': 'Ship', 'kind': 'ship', 'project': 'beacon'})
        q = self.desk.answer(f"q:{card['id']}", 'yes')
        self.assertEqual((q['status'], q['answer'], q['answered_via']), ('answered', 'Ship', 'desk'))
        other = self.qs.create({'question': 'Which colour?', 'options': [{'label': 'Red'}, {'label': 'Blue'}],
                                'default': 'Red', 'kind': 'pick', 'project': 'beacon'})
        self.assertEqual(self.desk.answer(f"q:{other['id']}", 'Blue')['answer'], 'Blue')
        self.assertEqual(self.desk.answers()['total'], 2)
        self.assertEqual(self.desk.answers()['days'][-1]['n'], 2)
        self.assertNotIn('desk', APPROVAL_VIA)  # the box writes with the agents' token: never his approval

    def test_done_on_a_waiting_session_files_an_answered_card_on_it(self):
        self.live('devbox', [waiting('s1', 'Play test', '⚠️ Stop Play in Studio', 300)])
        q = self.desk.answer('s:Claude Code:s1', 'done')
        self.assertEqual((q['kind'], q['session_id'], q['answer'], q['answered_via'], q['status']),
                         ('ending', 'Claude Code:s1', 'done', 'desk', 'answered'))
        self.assertIn('desk', q['context'])
        self.assertIsNone(q['applied_at'])  # answer-dispatcher still has to carry it into the session
        self.assertEqual(self.desk.answer('s:Claude Code:s1', 'done')['id'], q['id'])  # a double tap: once
        self.assertEqual(self.desk.queue(), [])  # answered: off the queue until the session carries it on
        self.assertIsNone(self.desk.answer('s:Claude Code:gone', 'done'))
        with self.assertRaises(ValueError):
            self.desk.answer('x:1', 'done')
        with self.assertRaises(ValueError):
            self.desk.answer('s:Claude Code:s1', '  ')

    def test_answers_count_per_day_for_the_week(self):
        out = self.desk.answers(7)
        self.assertEqual((len(out['days']), out['total']), (7, 0))
        self.assertEqual(len(desk_mod.FEATURES), 21)

    def test_focus_block_needs_its_switch_runs_45_min_and_ends(self):
        with self.assertRaises(PermissionError):  # switched off: the old desk, no block
            self.desk.start_focus()
        self.assertIsNone(self.desk.focus())
        self.assertEqual(self.desk.focus_until(), 0)
        self.desk.flip('focus_block', True)
        now = time.time()
        f = self.desk.start_focus(now=now)
        self.assertEqual((f['until'] - now, f['project'], f['left_s']), (45 * 60, None, 45 * 60))
        self.assertEqual(self.desk.view()['focus']['until'], f['until'])
        self.assertEqual(self.desk.focus_until(), f['until'])
        self.assertIsNone(self.desk.focus(now + 45 * 60))  # over by itself
        for bad in (0, 500, 'x', True):
            with self.assertRaises(ValueError):
                self.desk.start_focus(bad)
        self.assertEqual(self.desk.end_focus()['until'], f['until'])
        self.assertIsNone(self.desk.focus())
        self.assertIsNone(self.desk.end_focus())  # nothing left to end
        self.desk.start_focus(25)
        self.desk.flip('focus_block', False)  # switched off mid-block: no block anywhere
        self.assertIsNone(self.desk.focus())
        self.assertNotIn('focus', self.desk.view())  # off: the view as before
        self.desk.flip('focus_block', True)  # back on: the old block stays ended
        self.assertIsNone(self.desk.focus())
        with self.assertRaises(ValueError):
            self.desk.start_focus(45, 'x' * 201)

    def test_a_focus_block_keeps_only_its_project_on_the_desk(self):
        self.qs.create({'question': 'Beacon step?', 'kind': 'go', 'project': 'beacon'})
        self.qs.create({'question': 'Other step?', 'kind': 'go', 'project': 'shop'})
        self.assertEqual(len(self.desk.queue()), 2)
        self.desk.flip('focus_block', True)
        self.desk.start_focus(45, 'beacon')
        self.assertEqual([i['title'] for i in self.desk.queue()], ['Beacon step?'])
        self.desk.start_focus(45)  # a block on nothing in particular: the desk stays quiet
        self.assertEqual(self.desk.queue(), [])
        self.desk.end_focus()
        self.assertEqual(len(self.desk.queue()), 2)


class DeskRoutesTest(LiveHub, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.server.Handler.desk = Desk(self.server.Handler.store, self.server.Handler.questions)
        self.addCleanup(lambda: delattr(self.server.Handler, 'desk'))

    def test_the_box_reads_flips_and_answers_with_the_token(self):
        st, view = self.call('/api/desk')
        self.assertEqual((st, len(view['features'])), (200, 21))
        st, _ = self.call('/api/desk/features', {'key': 'focus_block', 'on': True})
        self.assertEqual(st, 401)  # no token, no login
        st, f = self.call('/api/desk/features', {'key': 'focus_block', 'on': True}, AGENT)
        self.assertEqual((st, f['on']), (200, True))
        st, _ = self.call('/api/desk/features', {'key': 'nope', 'on': True}, AGENT)
        self.assertEqual(st, 400)
        q = self.server.Handler.questions.create({'question': 'Go?', 'options': [{'label': 'Go'}], 'kind': 'go',
                                                  'project': 'beacon'})
        st, got = self.call('/api/desk/queue')
        self.assertEqual((st, [i['id'] for i in got['items']]), (200, [f"q:{q['id']}"]))
        st, got = self.call('/api/desk/answer', {'id': f"q:{q['id']}", 'answer': 'yes'}, AGENT)
        self.assertEqual((st, got['question']['answered_via'], got['question']['answer']), (200, 'desk', 'Go'))
        st, _ = self.call('/api/desk/answer', {'id': 'q:999999', 'answer': 'yes'}, AGENT)
        self.assertEqual(st, 404)
        self.assertEqual(self.call('/api/desk')[1]['answers']['total'], 1)

    def test_a_hold_starts_and_ends_a_focus_block(self):
        st, _ = self.call('/api/desk/focus', {'minutes': 45}, AGENT)
        self.assertEqual(st, 409)  # its switch is off
        self.assertNotIn('focus', self.call('/api/desk')[1])  # off: both answers as before
        self.assertNotIn('focus', self.call('/api/live')[1])
        self.call('/api/desk/features', {'key': 'focus_block', 'on': True}, AGENT)
        st, _ = self.call('/api/desk/focus', {'minutes': 45})
        self.assertEqual(st, 401)
        st, got = self.call('/api/desk/focus', {'minutes': 45, 'project': 'beacon'}, AGENT)
        self.assertEqual((st, got['focus']['project']), (200, 'beacon'))
        self.assertEqual(self.call('/api/desk')[1]['focus']['project'], 'beacon')
        self.assertEqual(self.call('/api/live')[1]['focus']['project'], 'beacon')  # the wall's countdown
        st, _ = self.call('/api/desk/focus', {'minutes': 'soon'}, AGENT)
        self.assertEqual(st, 400)
        st, got = self.call('/api/desk/focus', {'stop': True}, AGENT)
        self.assertEqual((st, got['ended']['project'], got['focus']), (200, 'beacon', None))
        self.assertIsNone(self.call('/api/live')[1]['focus'])


if __name__ == '__main__':
    unittest.main()
