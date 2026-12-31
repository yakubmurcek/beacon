"""client/endings-backstop: what the night still posts when its model call fails, and whose turn a verdict is."""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load():
    loader = importlib.machinery.SourceFileLoader('endings_backstop', os.path.join(ROOT, 'client', 'endings-backstop'))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader('endings_backstop', loader))
    loader.exec_module(mod)
    return mod


def turn(sid, line):
    return {'session_id': sid, 'machine': 'box', 'line': line, 'last': 1000}


class BackstopTest(unittest.TestCase):
    def setUp(self):
        self.b = load()
        self.missed, self.posted, self.asked, self.settled = [], [], [], []

    def call(self, path, body=None, auth=True):
        self.asked.append(path)
        if body:
            self.posted.append((body['session_id'], body['line']))
        return {'missed': self.missed, 'questions': self.settled if 'status=answered,withdrawn' in path else []}

    def night(self, **run):
        with mock.patch.object(self.b.cli, 'call', side_effect=self.call), \
                mock.patch.object(self.b.subprocess, 'run', **run), contextlib.redirect_stdout(io.StringIO()):
            return self.b.main([])

    def test_a_failed_model_call_still_posts_the_marked_replies(self):
        self.missed = [turn('a', '\u2705 Shipped'), turn('b', 'something')]
        for out in ('Not logged in', '{"result": "[{oops]"}'):
            self.posted.clear()
            with self.subTest(out=out), self.assertRaises(SystemExit) as e:
                self.night(return_value=mock.Mock(returncode=0, stdout=out, stderr=''))
            self.assertEqual(self.posted, [('a', '\u2705 Shipped')])
            self.assertIn('Haiku', str(e.exception))  # the unit fails and alarms, with why

    def test_a_verdict_lands_on_its_own_turn_once(self):
        rows = [{'i': 0, 'line': 'first'}, {'i': 0, 'line': 'again'}, {'i': -1, 'line': 'nobody'}, {'i': 5}]
        self.assertEqual([(m['session_id'], m['line']) for m in self.b.judged([turn('a', 'x'), turn('b', 'y')], rows)],
                         [('a', 'first')])

    def test_a_turn_before_a_decision_he_settled_is_not_posted_the_next_night(self):
        self.missed = [turn(s, '\u2753 Which one?') for s in 'abc']
        self.settled = [{'session_id': 'a', 'updated_at': 2000}, {'session_id': 'a', 'updated_at': 500},
                        {'session_id': 'b', 'updated_at': 500}]  # b's turn came after its decision
        self.night()
        self.assertEqual([sid for sid, _ in self.posted], ['b', 'c'])

    def test_what_a_night_left_is_still_listed_the_next(self):
        self.night()
        hours = int(self.asked[0].split('hours=')[1].split('&')[0])
        self.assertGreaterEqual(hours, 48)


if __name__ == '__main__':
    unittest.main()
