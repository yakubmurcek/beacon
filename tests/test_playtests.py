import importlib
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')  # the example settings, never the box's own
sys.path.insert(0, os.path.join(ROOT, 'hub'))
Playtests = importlib.import_module('playtests').Playtests  # after the path and settings above


def need[T](x: T | None) -> T:
    if x is None:
        raise AssertionError('expected a card, got None')
    return x


STATS = {
    'ok': True, 'days': 30, 'runs': 3, 'finished': 1, 'finish_rate': 33, 'crashed': 1, 'lost': 1, 'playing': 0, 'players': 2,
    'median_minutes': 6.2, 'median_first_move_s': 4, 'median_first_action_s': 31,
    'per_day': [{'date': f'2026-11-{d:02d}', 'runs': 1 if d in (24, 30) else 0, 'finished': 0} for d in range(17, 31)],
    'stops': [{'label': '1. Mine some ore', 'value': 2}],
    'stuck': [{'label': '1. Mine some ore', 'value': 5}],
    'blocked': [{'label': 'needs power', 'value': 3}],
    'mood': [{'label': 'Loved it', 'value': 1}], 'vote': [{'label': 'more planets', 'value': 1}],
    'builds': [{'label': '20261201-abc1234', 'value': 3}], 'radiation_runs': 2, 'alarm_runs': 1,
    'pace': [{'label': '0 Recover And Gather', 'value': 2.5, 'runs': 3}, {'label': '1 Crush Iron', 'value': 6.0, 'runs': 2}],
    'recent': [{'at': '2026-11-30T10', 'minutes': 6.2, 'outcome': 'finished', 'stopped_at': None, 'mood': 'Loved it'},
               {'at': '2026-11-24T09', 'minutes': 2.0, 'outcome': 'quit', 'stopped_at': '1. Mine some ore', 'mood': None}],
}


class PlaytestsTest(unittest.TestCase):
    def make(self, answer=STATS):
        calls = []

        def fetch(url, token):
            calls.append((url, token))
            if isinstance(answer, Exception):
                raise answer
            return answer
        return Playtests('https://game.example/api/run-stats', 'tok', fetch=fetch), calls

    def test_not_configured_means_no_cards(self):
        p = Playtests('', 'tok', fetch=lambda u, t: STATS)
        self.assertIsNone(p.overview())
        p = Playtests('https://x', '', fetch=lambda u, t: STATS)
        self.assertIsNone(p.recent())

    def test_overview_names_the_goal(self):
        p, calls = self.make()
        o = need(p.overview())
        self.assertEqual(o['value'], '3 runs')
        self.assertIn('2 of 10 players', o['next'])
        self.assertEqual(calls, [('https://game.example/api/run-stats?days=30', 'tok')])

    def test_nobody_played_yet_says_so(self):
        p, _ = self.make({**STATS, 'runs': 0, 'players': 0})
        self.assertIn('No playtest runs yet', need(p.overview())['next'])

    def test_answers_are_cached_a_few_minutes(self):
        p, calls = self.make()
        p.overview()
        p.breakdown('stops', 'runs')
        p.recent()
        self.assertEqual(len(calls), 1)

    def test_runs_per_day_compares_with_the_week_before(self):
        p, calls = self.make()
        d = need(p.days(7))
        self.assertEqual(calls[0][0].endswith('days=14'), True)
        self.assertEqual(len(d['points']), 7)
        self.assertEqual(d['total'], 2)  # the 24th and the 30th
        self.assertEqual(d['prev'], 0)

    def test_feedback_and_recent(self):
        p, _ = self.make()
        self.assertEqual([x['label'] for x in need(p.feedback())['items']], ['Felt: Loved it', 'Wants next: more planets'])
        r = need(p.recent())
        self.assertEqual(r['items'][0]['tone'], 'good')
        self.assertIn('stopped at 1. Mine some ore', r['items'][1]['sub'])
        self.assertTrue(r['items'][0]['sub'].startswith('30.11. 11:00'), r['items'][0]['sub'])  # Prague clock

    def test_a_failing_server_is_no_card_not_a_crash(self):
        p, _ = self.make(OSError('down'))
        self.assertIsNone(p.overview())
        p, _ = self.make({'ok': False})
        self.assertIsNone(p.breakdown('stuck', 'stretches'))

    def test_pace_and_danger(self):
        p, _ = self.make()
        pace = need(p.pace())
        self.assertEqual([x['label'] for x in pace['items']],
                         ['0 Recover And Gather · 3 runs', '1 Crush Iron · 2 runs'])
        self.assertEqual(pace['unit'], 'min')
        o = need(p.overview())
        self.assertEqual((o['runs_into_radiation'], o['runs_with_suit_alarm']), (2, 1))


class FetchTest(unittest.TestCase):
    def test_the_token_never_goes_over_plain_http_to_another_machine(self):
        fetch_http = importlib.import_module('playtests').fetch_http
        for url in ('http://game.example/api/run-stats', 'file:///etc/passwd', 'ftp://x/y'):
            with self.assertRaises(ValueError):
                fetch_http(url, 'tok')

    def test_a_url_with_a_query_gets_days_appended(self):
        calls = []
        p = Playtests('https://x.example/stats?k=1', 'tok', fetch=lambda u, t: calls.append(u) or STATS)
        p.stats(7)
        self.assertEqual(calls, ['https://x.example/stats?k=1&days=7'])


if __name__ == '__main__':
    unittest.main()
