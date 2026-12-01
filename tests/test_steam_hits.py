"""Steam hits: which new Steam games count as open (no Roblox copy yet), which ping, and how the hub keeps them.

The Roblox cases are real ones from the 2026-11-28 runs (scripts/steam_hits_cases.json scores the live step)."""
import datetime
import importlib
import json
import os
import sys
import tempfile
import time
import unittest
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('BEACON_CONFIG', os.path.join(ROOT, 'config.example.json'))
sys.path.insert(0, os.path.join(ROOT, 'hub'))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
sh = importlib.import_module('steam_hits')

SteamHits = importlib.import_module('steamhits').SteamHits
Store = importlib.import_module('store').Store
TODAY = datetime.date(2026, 11, 28)


def info(name, released='2026-11-20', genres=('Indie', 'Simulation'), tags=(), early_access=False, sexual=False):
    return {'name': name, 'released': released, 'genres': list(genres), 'coop': False, 'price': '$9.99',
            'tags': list(tags), 'early_access': early_access, 'sexual': sexual}


def rank(appid, ccu):
    return {'appid': appid, 'ccu': ccu, 'peak': ccu}


def rb(name, playing=0, visits=0, universe=None):
    return {'name': name, 'playing': playing, 'visits': visits, 'universe': universe or name, 'place': 1}


class Words(unittest.TestCase):
    def test_release_dates_in_both_store_orders(self):
        self.assertEqual(sh.released('Oct 28, 2026'), datetime.date(2026, 10, 28))
        self.assertEqual(sh.released('28 Oct, 2026'), datetime.date(2026, 10, 28))
        self.assertIsNone(sh.released('Coming soon'))

    def test_subtitle_is_dropped(self):
        self.assertEqual(sh.title('Probably Stolen - Cyberpunk Shopkeeper Sim'), 'Probably Stolen')
        self.assertEqual(sh.title('Melvor Idle 2: A RuneScape Adventure'), 'Melvor Idle 2')

    def test_dotted_titles_and_generic_plurals(self):
        self.assertEqual(sh.distinct('R.E.P.O.'), {'repo'})
        self.assertEqual(sh.distinct('[🎲] Roll Your Heroes'), {'roll'})  # 'heroes' is generic after its plural cut
        self.assertEqual(sh.distinct('Melvor Idle 2'), {'melvor'})


class Copies(unittest.TestCase):
    def test_a_copy_by_name_drops_the_subtitle(self):
        found = sh.copies('Moon Sweepers - Cleaning Co-op', [],
                          {'Moon Sweepers': [rb('🌑Moon Sweepers', 2), rb('Cleaning Co-op Tycoon', 900)]})
        self.assertEqual([(f['name'], f['how']) for f in found], [('🌑Moon Sweepers', 'name')])

    def test_a_two_word_title_needs_both_words(self):
        found = sh.copies('Blue Prince', [], {'Blue Prince': [rb('Blue Lock: Rivals ⚽ [UPD]', 90000)]})
        self.assertEqual(found, [])

    def test_a_two_word_title_matches_on_a_long_last_word(self):
        found = sh.copies('Probably Stolen - Cyberpunk Shopkeeper Sim', [],
                          {'Probably Stolen': [rb('⚠️ Might Be Stolen', 208, 46189), rb('Probably Fine', 900)]})
        self.assertEqual([(f['name'], f['how']) for f in found], [('⚠️ Might Be Stolen', 'word')])

    def test_a_last_word_match_is_shown_but_never_serves(self):
        found = sh.copies('Blue Prince', [], {'Blue Prince': [rb('Prince Simulator', 50000), rb('Blue Prince Obby', 3)]})
        self.assertEqual([f['how'] for f in found], ['name', 'word'])
        self.assertFalse(sh.served(found))

    def test_generic_words_alone_are_not_a_copy(self):
        self.assertEqual(sh.copies('Melvor Idle 2', [], {'Melvor Idle 2': [rb('Idle Mafia Game', 2400)]}), [])
        heroes = {'Desktop Wallet Heroes': [rb('[🎲] Roll Your Heroes', 4558)]}
        self.assertEqual(sh.copies('Desktop Wallet Heroes', [], heroes), [])

    def test_a_renamed_copy_is_found_by_a_phrase(self):
        found = sh.copies('Probably Stolen', ['Own a Pawn Shop'],
                          {'Probably Stolen': [], 'Own a Pawn Shop': [rb('[❄️UPD] Own a Pawn Shop', 480, 2_100_000)]})
        self.assertEqual(found[0]['how'], 'similar')
        self.assertTrue(sh.served(found))  # by its visits

    def test_one_shared_phrase_word_is_not_enough(self):
        found = sh.copies('Probably Stolen', ['Station Shop Tycoon'],
                          {'Probably Stolen': [], 'Station Shop Tycoon': [rb('🔥🚘Gas Station Simulator', 11, 68641858)]})
        self.assertEqual(found, [])

    def test_a_faded_copy_still_served_the_wave(self):
        self.assertTrue(sh.served([rb('CLIMB', 30, 5_000_000)]))
        self.assertFalse(sh.served([rb('Might Be Stolen', 208, 46189)]))
        faded = [rb('Small Now', 200, 10), rb('Big Once', 30, 5_000_000)]
        self.assertEqual(sh.biggest(faded)['name'], 'Big Once')


class Look(unittest.TestCase):
    def setUp(self):
        self.calls, self.fail = [], ''
        self.fetch, self.sleep = sh.fetch, sh.time.sleep
        sh.time.sleep = lambda s: None
        sh.fetch = self.fake

    def tearDown(self):
        sh.fetch, sh.time.sleep = self.fetch, self.sleep

    def fake(self, url):
        self.calls.append(url)
        host = urllib.parse.urlsplit(url).hostname
        if self.fail == host:
            raise OSError('down')
        if host == 'games.roblox.com':
            return {'data': [{'id': 7, 'visits': 2_000_000}]}
        return {'searchResults': [{'contents': [{'name': 'Small Hit Obby', 'universeId': 7, 'playerCount': 5}]}]}

    def test_visits_are_added(self):
        found = sh.roblox_look('Small Hit', ['Hit Obby Fun'])
        self.assertEqual([(f['name'], f['visits']) for f in found or []], [('Small Hit Obby', 2_000_000)])

    def test_a_failed_search_or_visits_call_is_unknown(self):
        for part in ('apis.roblox.com', 'games.roblox.com'):
            self.fail = part
            self.assertIsNone(sh.roblox_look('Small Hit', ['Hit Obby Fun']), part)

    def test_a_title_with_no_latin_words_is_unknown(self):
        self.assertIsNone(sh.roblox_look('逃离鸭科夫', ['Duck Escape']))
        self.assertEqual(self.calls, [])

    def test_phrases_that_are_not_a_list_are_dropped(self):
        ask = sh.ask_haiku
        sh.ask_haiku = lambda prompt: {'phrases': 'Sweep The Moon'}
        try:
            cache: dict = {}
            self.assertEqual(sh.phrases_for(1, info('X'), cache, [5]), [])
            self.assertEqual(cache, {})
        finally:
            sh.ask_haiku = ask


class Games(unittest.TestCase):
    PH = ('A Phrase',)

    def look(self, results):
        return lambda name, phrases: results.get(name)

    def test_open_needs_a_new_indie_hit_that_roblox_has_not_served(self):
        cases = {'Small Hit': [], 'Copied Hit': [dict(rb('Copied Hit!', 5000), how='name')]}
        g = {n: sh.game(rank(5_000_000, 50000), info(n), TODAY, self.look(cases), self.PH) for n in cases}
        self.assertTrue(g['Small Hit']['open'])
        self.assertFalse(g['Copied Hit']['open'])

    def test_not_indie_blocked_unsearched_or_relaunched_is_never_open(self):
        look = self.look({'Studio': [], 'Casino': [], 'Adult': [], 'Old': []})
        studio = sh.game(rank(5, 90000), info('Studio', genres=('Sports',)), TODAY, look, self.PH)
        casino = sh.game(rank(5, 9000), info('Casino', tags=('Gambling', 'Cards')), TODAY, look, self.PH)
        adult = sh.game(rank(5, 9000), info('Adult', sexual=True), TODAY, look, self.PH)
        unsearched = sh.game(rank(5, 9000), info('Unsearched'), TODAY, look, self.PH)
        old = sh.game(rank(1_203_620, 37000), info('Old', released='2026-10-15', early_access=True), TODAY, look, self.PH)
        self.assertEqual([x['open'] for x in (studio, casino, adult, unsearched, old)], [False] * 5)
        self.assertEqual((casino['blocked'], adult['blocked'], unsearched['roblox_checked'], old['relaunch']),
                         (['Gambling'], ['Sexual Content'], False, True))

    def test_no_phrases_yet_is_unknown_not_open(self):
        g = sh.game(rank(5, 9000), info('Small Hit'), TODAY, self.look({'Small Hit': []}), [])
        self.assertEqual((g['open'], g['roblox_checked']), (False, False))

    def test_early_access_mark_on_the_store_page(self):
        self.assertTrue(sh.early_access_before('<b>Early Access Release Date:</b> Jan 24, 2024'))
        self.assertFalse(sh.early_access_before('<b>Release Date:</b> Oct 28, 2026'))

    def test_too_old_or_too_small_is_not_kept(self):
        look = self.look({'X': []})
        self.assertIsNone(sh.game(rank(5, 50000), info('X', released='2026-01-01'), TODAY, look, self.PH))
        self.assertIsNone(sh.game(rank(5, 100), info('X'), TODAY, look, self.PH))

    def test_details_skips_unreleased_and_non_games(self):
        self.assertIsNone(sh.details({'success': True, 'data': {'type': 'dlc', 'release_date': {'date': 'Nov 1, 2026'}}}))
        self.assertIsNone(sh.details({'success': True, 'data': {'type': 'game', 'release_date': {'coming_soon': True}}}))
        data = {'type': 'game', 'name': 'X', 'release_date': {'date': 'Nov 1, 2026'}, 'recommendations': {'total': 7},
                'genres': [{'description': 'Indie'}], 'categories': [{'description': 'Online Co-op'}],
                'content_descriptors': {'ids': [1, 4]}}
        d = sh.details({'success': True, 'data': data})
        self.assertEqual((d['released'], d['coop'], d['genres'], d['reviews'], d['sexual']),
                         ('2026-11-01', True, ['Indie'], 7, True))

    def test_store_pages(self):
        self.assertEqual(sh.store_tags('<a class="app_tag" href="x">\n  Shop Keeper  </a><a class="app_tag">Cyberpunk</a>'),
                         ['Shop Keeper', 'Cyberpunk'])
        html = 'store.steampowered.com/app/5527800/No_Asteroids/ store.steampowered.com/app/4262460/ROB/ ' \
               'store.steampowered.com/app/5527800/No_Asteroids/'
        self.assertEqual(sh.new_release_ids(html), [5527800, 4262460])

    def test_cases_file_lists_known_copies(self):
        with open(sh.CASES, encoding='utf-8') as f:
            cases = json.load(f)
        self.assertGreaterEqual(len(cases), 10)
        self.assertTrue(all(c['appid'] and c['copies'] for c in cases))


class Pings(unittest.TestCase):
    def test_each_open_game_pings_once_biggest_first_capped(self):
        games = [{'appid': i, 'open': True, 'ccu': i * 1000} for i in range(1, 7)]
        games.append({'appid': 99, 'open': False, 'ccu': 1})
        self.assertEqual([g['appid'] for g in sh.to_ping(games, [])], [6, 5, 4])
        self.assertEqual([g['appid'] for g in sh.to_ping(games, [6, 5, 4])], [3, 2, 1])

    def test_each_ping_starts_with_its_game_so_beacon_keeps_them_apart(self):
        topic = importlib.import_module('notify').topic
        for a, b in (('A Game', 'B Game'), ('Hades', 'Hades!'), ('The Long Name Of A', 'The Long Name Of B'),
                     ("Five Nights at Freddy's: Secret of the Mimic", "Five Nights at Freddy's: Into the Pit")):
            texts = [sh.ping_text({'name': n, 'ccu': 1, 'age_days': 1, 'roblox': None, 'url': 'u'}) for n in (a, b)]
            with self.subTest(a=a, b=b):
                self.assertNotEqual(topic(texts[0]), topic(texts[1]))

    def test_the_headline_starts_with_the_emoji_and_fits_a_lock_screen(self):
        name = 'Probably Stolen - Cyberpunk Shopkeeper Sim Deluxe Edition With Every Expansion Pack'
        text = sh.ping_text({'name': name, 'ccu': 47042, 'age_days': 5, 'roblox': None, 'url': 'u'})
        head, rest = text.split('\n', 1)
        self.assertTrue(head.startswith('🎮 Probably Stolen'), head)
        self.assertLessEqual(len(head), 70)
        self.assertTrue(head.endswith('…: new Steam hit'), head)
        cut = head[2:head.index('…')]
        self.assertEqual((name[:len(cut)], name[len(cut)]), (cut, ' '), 'cut at a word, not mid-word')
        self.assertIn('47,042 playing', rest)
        short = sh.ping_text({'name': 'Reshine', 'ccu': 1, 'age_days': 1, 'roblox': None, 'url': 'u'})
        self.assertEqual(short.split('\n', 1)[0], '🎮 Reshine: new Steam hit')

    def test_the_ping_names_the_closest_roblox_game_and_says_check(self):
        text = sh.ping_text({'name': 'No Asteroids', 'ccu': 17577, 'age_days': 4, 'url': 'u',
                             'roblox': {'name': 'Destroy The Asteroid!', 'playing': 29, 'visits': 337153}})
        self.assertIn('Destroy The Asteroid! (29 playing, 337,153 visits)', text)
        self.assertIn('Check before building', text)


class Fakes:
    """Stand-ins for subprocess (the telegram-alarm and Haiku calls) and time, reporting to the test."""

    def __init__(self, test):
        self.test = test

    def run(self, cmd, **kw):
        self.test.sent.append(cmd[-1])
        return type('R', (), {'returncode': self.test.alarm_rc, 'stdout': ''})()

    def sleep(self, _):
        pass

    def time(self):
        return 2_000_000_000.0


class Run(unittest.TestCase):
    """main(): the store cache, the POST before any ping, and a failed ping tried again next run."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = {'STATE': os.path.join(self.tmp.name, 'state.json'), 'fetch': self.fetch, 'page': self.page,
                      'post': self.post, 'secret': lambda n: 'tok', 'ask_haiku': lambda p: {'phrases': ['Small Hit Obby']},
                      'subprocess': Fakes(self), 'time': Fakes(self)}
        self.saved = {k: getattr(sh, k) for k in self.patch}
        for k, v in self.patch.items():
            setattr(sh, k, v)
        self.posted, self.sent, self.alarm_rc, self.store_answer, self.page_fails, self.post_fails = [], [], 0, None, False, False

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(sh, k, v)
        self.tmp.cleanup()

    def page(self, url):
        if self.page_fails:
            raise OSError('store page down')
        return '<a class="app_tag">Simulation</a>'

    def fetch(self, url):
        if 'GetGamesByConcurrentPlayers' in url:
            return {'response': {'ranks': [{'appid': 1, 'concurrent_in_game': 50000}]}}
        if 'appdetails' in url:
            if self.store_answer is not None:
                return self.store_answer
            return {'1': {'success': True, 'data': {
                'type': 'game', 'name': 'Small Hit', 'release_date': {'date': datetime.date.today().strftime('%b %d, %Y')},
                'genres': [{'description': 'Indie'}]}}}
        return {'searchResults': []}

    def post(self, path, body, token):
        if self.post_fails:
            raise OSError('hub down')
        self.posted.append(body)

    def test_a_failed_ping_is_tried_again_and_a_sent_one_never(self):
        self.alarm_rc = 1
        sh.main()
        self.assertEqual((len(self.posted), len(self.sent)), (1, 1))
        self.alarm_rc = 0
        sh.main()
        sh.main()
        self.assertEqual(len(self.sent), 2)  # failed once, sent once, then quiet
        g = self.posted[-1]['games'][0]
        self.assertEqual((g['open'], g['phrases'], g['tags']), (True, ['Small Hit Obby'], ['Simulation']))

    def test_an_entry_cached_before_the_page_fields_is_fetched_again(self):
        sh.save_state({'details': {'1': {'name': 'Small Hit', 'fetched': time.time(), 'genres': ['Indie']}}})
        sh.main()
        self.assertIn('early_access', sh.load_state()['details']['1'])

    def test_a_store_page_failing_is_not_cached(self):
        self.page_fails = True
        sh.main()
        self.assertEqual(sh.load_state()['details'], {})  # tags and the early-access mark are needed to judge it

    def test_a_failed_post_keeps_the_caches_and_pings_nothing(self):
        self.post_fails = True
        with self.assertRaises(OSError):
            sh.main()
        state = sh.load_state()
        self.assertEqual((list(state['details']), state['phrases'], self.sent), (['1'], {'1': ['Small Hit Obby']}, []))

    def test_an_empty_store_answer_is_not_cached(self):
        self.store_answer = {'1': None}
        sh.main()
        self.assertEqual(sh.load_state()['details'], {})
        self.assertEqual(self.posted[-1]['games'], [])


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

    def test_labs_list_shows_indie_open_first_and_says_why_not(self):
        g = {'ccu': 1000, 'age_days': 3, 'roblox': None, 'indie': True}
        self.hits.save({'games': [dict(g, name='Served', ccu=9000, open=False,
                                       roblox={'name': 'Copy', 'playing': 5000, 'visits': 10, 'how': 'name'}),
                                  dict(g, name='Gap', open=True), dict(g, name='Old', open=False, relaunch=True),
                                  dict(g, name='Studio', indie=False, open=False)]})
        v = self.hits.items()
        self.assertEqual([i['title'] for i in v['items']], ['Gap', 'Served', 'Old'])
        self.assertEqual((v['items'][0]['tone'], v['open']), ('good', 1))
        self.assertIn('Roblox copy: Copy (5,000 playing, 10 visits)', v['items'][1]['sub'])
        self.assertIn('early-access game reaching 1.0', v['items'][2]['sub'])

    def test_a_game_missing_fields_still_lists(self):
        self.hits.save({'games': [{'indie': True, 'open': True, 'roblox': {'name': 'X'}}]})
        self.assertEqual(self.hits.items()['items'][0]['title'], '?')


if __name__ == '__main__':
    unittest.main()
