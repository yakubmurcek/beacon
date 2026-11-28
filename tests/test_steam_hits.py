"""Steam hits: which new Steam games count as open (no Roblox copy yet), which ping, and how the hub keeps them."""
import datetime
import importlib
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('BEACON_CONFIG', os.path.join(ROOT, 'config.example.json'))
sys.path.insert(0, os.path.join(ROOT, 'hub'))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
import steam_hits as sh  # noqa: E402

SteamHits = importlib.import_module('steamhits').SteamHits
Store = importlib.import_module('store').Store
TODAY = datetime.date(2026, 11, 28)


def info(name, released='2026-11-20', genres=('Indie', 'Simulation')):
    return {'name': name, 'released': released, 'genres': list(genres), 'coop': False, 'price': '$9.99'}


def rank(appid, ccu):
    return {'appid': appid, 'concurrent_in_game': ccu, 'peak_in_game': ccu}


class Rules(unittest.TestCase):
    def test_release_dates_in_both_store_orders(self):
        self.assertEqual(sh.released('Oct 28, 2026'), datetime.date(2026, 10, 28))
        self.assertEqual(sh.released('28 Oct, 2026'), datetime.date(2026, 10, 28))
        self.assertIsNone(sh.released('Coming soon'))

    def test_subtitle_is_dropped_for_search_and_match(self):
        self.assertEqual(sh.title('Probably Stolen - Cyberpunk Shopkeeper Sim'), 'Probably Stolen')
        self.assertEqual(sh.title('Melvor Idle 2: A RuneScape Adventure'), 'Melvor Idle 2')
        hit = sh.closest('Probably Stolen - Cyberpunk Shopkeeper Sim',
                         [{'name': 'Cyberpunk Sandbox', 'playing': 900}, {'name': 'Might Be Stolen', 'playing': 200}])
        self.assertEqual(hit['name'], 'Might Be Stolen')

    def test_no_shared_word_is_no_match(self):
        self.assertIsNone(sh.closest('No Asteroids', [{'name': 'Adopt Me!', 'playing': 200000}]))

    def test_open_needs_a_new_indie_hit_without_a_big_roblox_copy(self):
        details = {'1': info('Small Hit'), '2': info('Copied Hit'), '3': info('Big Studio', genres=('Sports',)),
                   '4': info('Old Hit', released='2026-01-01'), '5': info('Tiny', ), '6': info('Unsearched')}
        roblox = {'Small Hit': [{'name': 'Small Hit Obby', 'playing': 40}],
                  'Copied Hit': [{'name': 'Copied Hit!', 'playing': 5000}], 'Big Studio': [], 'Unsearched': None}
        games = sh.build([rank(1, 50000), rank(2, 40000), rank(3, 90000), rank(4, 30000), rank(5, 100), rank(6, 20000)],
                         details, lambda n: roblox.get(n, []), TODAY)
        by = {g['name']: g for g in games}
        self.assertEqual(sorted(by), ['Big Studio', 'Copied Hit', 'Small Hit', 'Unsearched'])
        self.assertTrue(by['Small Hit']['open'])
        self.assertFalse(by['Copied Hit']['open'])
        self.assertFalse(by['Big Studio']['open'])      # not indie: never pings
        self.assertFalse(by['Unsearched']['open'])      # Roblox search failed: unknown, not open
        self.assertFalse(by['Unsearched']['roblox_checked'])

    def test_each_open_game_pings_once_biggest_first_capped(self):
        games = [{'appid': i, 'open': True, 'ccu': i * 1000} for i in range(1, 7)]
        games.append({'appid': 99, 'open': False, 'ccu': 1})
        first = sh.to_ping(games, [])
        self.assertEqual([g['appid'] for g in first], [6, 5, 4])
        self.assertEqual([g['appid'] for g in sh.to_ping(games, [6, 5, 4])], [3, 2, 1])

    def test_details_skips_unreleased_and_non_games(self):
        self.assertIsNone(sh.details({'success': True, 'data': {'type': 'dlc', 'release_date': {'date': 'Nov 1, 2026'}}}))
        self.assertIsNone(sh.details({'success': True, 'data': {'type': 'game', 'release_date': {'coming_soon': True}}}))
        data = {'type': 'game', 'name': 'X', 'release_date': {'date': 'Nov 1, 2026'},
                'genres': [{'description': 'Indie'}], 'categories': [{'description': 'Online Co-op'}]}
        d = sh.details({'success': True, 'data': data})
        self.assertEqual((d['released'], d['coop'], d['genres']), ('2026-11-01', True, ['Indie']))


class Hub(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hits = SteamHits(Store(os.path.join(self.tmp.name, 'u.db')))

    def tearDown(self):
        self.tmp.cleanup()

    def test_empty_then_last_snapshot_wins(self):
        self.assertEqual(self.hits.view(), {'at': None, 'games': [], 'error': None})
        self.hits.save({'at': 1, 'games': [{'name': 'a'}]})
        self.hits.save({'at': 2, 'games': []})
        self.assertEqual(self.hits.view()['at'], 2.0)

    def test_refuses_anything_but_a_games_list(self):
        for body in (None, [], {}, {'games': 'x'}):
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.hits.save(body)

    def test_labs_list_shows_indie_open_first(self):
        g = {'ccu': 1000, 'age_days': 3, 'roblox': None, 'indie': True}
        self.hits.save({'games': [dict(g, name='Served', ccu=9000, open=False), dict(g, name='Gap', open=True),
                                  dict(g, name='Studio', indie=False, open=False)]})
        v = self.hits.items()
        self.assertEqual([i['title'] for i in v['items']], ['Gap', 'Served'])
        self.assertEqual((v['items'][0]['tone'], v['open']), ('good', 1))


if __name__ == '__main__':
    unittest.main()
