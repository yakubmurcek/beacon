"""One project's page (hub/project.py): every number belongs to that project, and what nobody reported is missing, not 0."""
import datetime
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_hours import A, C, OnDay, at, corpus
from test_tasks import ROOT  # sets the example settings, never the box's own

sys.path.insert(0, os.path.join(ROOT, 'hub'))
import hours
import outcomes
import project
import rank
import settings
import studio
import week
from tasks import Tasks

DAY, BEFORE = '2026-12-14', '2026-12-13'
GAME = settings.CONFIG['rank']['game_name']
GAME_KEY = next(k for k, v in settings.CONFIG['projects'].items() if isinstance(v, dict) and v.get('name') == GAME)


def call(eid, project_name, ts, model='claude-opus-4-1', **more):
    return {'id': eid, 'agent': 'Claude Code', 'session': f'Claude Code:{eid}', 'project': project_name, 'model': model,
            'ts': ts, 'kind': 'call', 'calls': 1, 'input': 1000, 'output': 100000, **more}


class Page(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = OnDay(os.path.join(tmp.name, 'usage.db'))
        self.tasks = Tasks(self.store)
        self.db = os.path.join(tmp.name, 'corpus.db')
        corpus(self.db, [
            (A, 'user', at(BEFORE, 9, 40), 'start', '/x/projects/beacon'),
            (A, 'assistant', at(BEFORE, 9, 50), 'ok', '/x/projects/beacon'),
            (A, 'user', at(BEFORE, 10), 'next', '/x/projects/beacon'),
            (A, 'assistant', at(BEFORE, 10, 1), '✅ The page is live.', '/x/projects/beacon'),
            (C, 'user', at(DAY, 14), 'start', '/x/projects/coaching'),
            (C, 'assistant', at(DAY, 14, 2), 'ok', '/x/projects/coaching'),
            (C, 'user', at(DAY, 14, 4), 'next', '/x/projects/coaching')])
        # reports up to BEFORE: DAY itself has no usage report yet
        self.store.ingest('server', [
            call('a', 'beacon', at(BEFORE, 9, 50)), call('b', 'beacon', at(BEFORE, 9, 55), model='mystery-9'),
            call('c', GAME_KEY, at(BEFORE, 11))])
        self.outside({'roblox': {'ok': True, 'through': '2026-12-12', 'now': {'name': GAME}, 'robux_ever': 100},
                      'reach': {'ok': True, 'through': DAY}, 'cloudflare': {'ok': True, 'sites': []},
                      'appstore': {'ok': True, 'through': '2026-12-12', 'apps': ['Habit App']},
                      'vercel': {'ok': True, 'sites': [{'name': 'beacon-docs', 'day': BEFORE},
                                                       {'name': 'other-site', 'day': DAY}]}})
        self.page = self.build()

    def build(self, db=None):
        w = week.Week(self.store, self.tasks, corpus_db=db or self.db)
        return project.Project(self.store, studio.Studio(self.store, background=False), w,
                               hours.Hours(self.store, self.tasks, corpus_db=db or self.db), outcomes.Outcomes(self.store))

    def outside(self, sources):
        """What the collector sends: 10 Robux and 3 visits a day, one update, each source's state."""
        rank.Rank(self.store)  # its tables
        with self.store.connect() as con:
            con.execute('DELETE FROM rank_days')
            con.execute('DELETE FROM rank_releases')
            con.execute('DELETE FROM rank_meta')
            for n in range(1, 13):
                for key, v in (('robux_kc', 10), ('roblox_visits', 3), ('roblox_new', 0), ('appstore_kc', 50)):
                    con.execute('INSERT INTO rank_days (day, key, value) VALUES (?, ?, ?)', (f'2026-12-{n:02}', key, v))
            con.execute('INSERT INTO rank_releases (key, day, kind, what) VALUES (?, ?, ?, ?)',
                        ('roblox:1', '2026-12-10', 'roblox', f'{GAME} update on Roblox'))
            con.execute('INSERT INTO rank_meta (k, v) VALUES (?, ?)', ('sources', json.dumps(sources)))

    def part(self, view, key):
        return next(p for p in view['money']['parts'] if p['key'] == key)

    def test_the_games_money_is_the_games_alone(self):
        got = self.page.view(GAME_KEY)
        robux = self.part(got, 'robux_kc')
        self.assertEqual(robux['value'], round(120 * outcomes.ROBUX_SHARE))
        # Team's rule: money in is what he can get; Robux under the cash-out line are shown apart, by that name
        self.assertEqual((got['money']['kc'], got['money']['locked']), (0, round(120 * outcomes.ROBUX_SHARE)))
        self.assertEqual(robux['label'], 'Robux you cannot cash out yet')
        self.assertEqual(robux['days'][-3:], [round(10 * outcomes.ROBUX_SHARE, 1), None, None])  # not reported yet: no bar at 0
        self.assertEqual([p['key'] for p in got['money']['parts'] if p['key'].startswith('appstore')], [])
        other = self.page.view('beacon')['money']
        self.assertEqual((other['wired'], other['kc'], other['parts']), (False, None, []))

    def test_robux_he_can_cash_out_are_money_in(self):
        self.outside({'roblox': {'ok': True, 'through': '2026-12-12', 'now': {'name': GAME}, 'robux_ever': outcomes.DEVEX_MIN}})
        got = self.page.view(GAME_KEY)
        self.assertEqual((got['money']['kc'], got['money']['locked']), (round(120 * outcomes.ROBUX_SHARE), None))
        self.assertEqual(self.part(got, 'robux_kc')['label'], 'Robux, your half')

    def test_a_source_that_failed_is_missing(self):
        self.outside({'roblox': {'ok': False, 'why': 'timeout'}, 'vercel': {'ok': False},
                      'cloudflare': {'ok': True, 'sites': []}})
        got = self.page.view(GAME_KEY)  # the game's name now comes from the settings
        self.assertIsNone(got['money']['kc'])
        self.assertIsNone(self.part(got, 'roblox_new')['value'])
        self.assertEqual(got['shipped']['down'], ['Roblox'])

    def test_two_apps_in_one_report_are_nobodys_number(self):
        name = settings.CONFIG['projects']['habit-app']['name'] if 'habit-app' in settings.CONFIG['projects'] else 'Habit app'
        self.outside({'appstore': {'ok': True, 'through': '2026-12-12', 'apps': [name]}})
        self.assertEqual(self.page.view('habit-app')['money']['kc'], 600)
        self.outside({'appstore': {'ok': True, 'through': '2026-12-12', 'apps': [name, 'Second App']}})
        got = self.page.view('habit-app')
        self.assertIsNone(got['money']['kc'])
        self.assertIn('one total for', self.part(got, 'appstore_kc')['age'])

    def test_shipped_goes_to_the_project_the_release_names(self):
        self.assertEqual([x['day'] for x in self.page.view(GAME_KEY)['shipped']['items']], ['2026-12-10'])
        self.assertEqual([(x['day'], x['kind']) for x in self.page.view('beacon')['shipped']['items']], [(BEFORE, 'web')])
        never = self.page.view('coaching')['shipped']
        self.assertEqual((never['known'], never['items'], never['count']), (False, [], None))
        self.assertEqual(self.page.view('beacon')['shipped']['count'], 1)

    def test_nothing_seen_while_a_source_is_down_is_unknown_not_zero(self):
        self.outside({'vercel': {'ok': False}, 'cloudflare': {'ok': False}})
        with self.store.connect() as con:  # an older deploy, so the project is known
            con.execute('INSERT INTO rank_releases (key, day, kind, what) VALUES (?, ?, ?, ?)',
                        ('web:1', '2026-10-01', 'web', 'beacon-docs'))
        got = self.page.view('beacon')['shipped']
        self.assertEqual((got['known'], got['count'], got['down']), (True, None, ['Vercel', 'Cloudflare']))

    def test_a_site_a_timer_deploys_is_named_and_not_counted(self):
        daily = [{'name': 'beacon-docs', 'day': f'2026-12-{n:02}'} for n in range(9, 15)]
        self.outside({'vercel': {'ok': True, 'sites': daily}, 'cloudflare': {'ok': True, 'sites': []}})
        got = self.page.view('beacon')['shipped']
        self.assertEqual((got['known'], got['count'], got['daily']), (True, 0, [outcomes.site_name('beacon-docs')]))

    def test_a_site_belongs_to_the_longest_name_it_starts_with(self):
        names = {'snowgame': 'snow-game', 'snowgamestats': 'snow-game-stats'}
        self.assertEqual(project.owner_of('snow-game-legal', names), 'snow-game')
        self.assertEqual(project.owner_of('snow-game-stats-v2', names), 'snow-game-stats')
        self.assertIsNone(project.owner_of('snowy-games', names))

    def test_ai_use_is_the_usage_pages_and_a_day_without_a_report_is_missing(self):
        got = self.page.view('beacon')
        same = self.store.range(got['from'], got['to'], (None, None, 'beacon'))['totals']
        self.assertAlmostEqual(got['ai']['cost'], same['cost'], places=2)
        self.assertEqual((got['ai']['calls'], got['ai']['active_min']), (same['calls'], same['active_min']))
        by = {m['name']: m['cost'] for m in got['ai']['models']}
        self.assertGreater(by['Opus 4.1'], 0)
        self.assertIsNone(next(v for k, v in by.items() if k.lower().startswith('mystery')))  # no list price is not $0
        self.assertEqual([d['cost'] for d in got['days'][-1:]], [None])
        self.assertGreater(got['days'][-2]['cost'], 0)

    def test_his_time_and_the_diary_by_day(self):
        self.tasks.create({'title': 'Fix the header', 'project': 'beacon'})
        self.tasks.create({'title': 'Old one', 'project': 'coaching'})
        with self.store.connect() as con:
            con.execute("UPDATE tasks SET status = 'done', closed_at = ?", (at(DAY, 8),))
        got = self.build().view('beacon')
        self.assertEqual((got['time']['minutes'], got['days'][-2]['mine'], got['days'][-1]['mine']), (12, 12, 0))
        self.assertEqual(got['tasks_done'], 1)
        self.assertEqual([(d['date'], [(x['kind'], x['text']) for x in d['lines']]) for d in got['diary']['days']],
                         [(DAY, [('task', 'Fix the header')]),
                          (BEFORE, [('shipped', outcomes.site_name('beacon-docs')), ('session', 'The page is live.')])])

    def test_no_transcripts_is_missing_time_not_zero(self):
        got = self.build(self.db + '-none').view('beacon')
        self.assertEqual(got['time'], {'ok': False, 'minutes': None})
        self.assertIsNone(got['days'][-1]['mine'])
        self.assertFalse(got['diary']['ok'])
        self.assertIsNone(self.build(self.db + '-none').index()['projects'][0]['mine'])

    def test_the_tools_page_adds_its_folders_up(self):
        folders = settings.CONFIG['projects']['hq']['folders']
        two = folders[:2]
        self.assertEqual(len(two), 2)
        # the first folder works 9:50-10:00, the second starts 5 minutes in: the shared minutes are one time
        self.store.ingest('server', [call('d', two[0], at(BEFORE, 9, 50)), call('e', two[1], at(BEFORE, 9, 50)),
                                     call('f', two[1], at(BEFORE, 15)), call('g', 'hq', at(BEFORE, 17))])
        for name in (two[0], two[1], 'hq'):
            self.tasks.create({'title': f'In {name}', 'project': name})
        with self.store.connect() as con:
            con.execute("UPDATE tasks SET status = 'done', closed_at = ?", (at(DAY, 8),))
        page = self.build()
        got, each = page.view('hq'), [page.view(f) for f in folders]
        self.assertEqual(got['folders'], folders)  # the chips: `hq` itself is no folder to open
        self.assertEqual(got['time']['minutes'], 12)
        self.assertEqual(got['ai']['calls'], sum(v['ai']['calls'] for v in each) + 1)  # and what is filed under hq itself
        self.assertEqual(got['tasks_done'], 3)
        whole = self.store.range(got['from'], got['to'])  # every project: hq's and the game's one call at 11:00
        game = page.view(GAME_KEY)['ai']['active_min']
        self.assertEqual(got['ai']['active_min'], whole['totals']['active_min'] - game)
        self.assertLess(got['ai']['active_min'], sum(v['ai']['active_min'] for v in each) + game)
        self.assertEqual(got['ai']['active_min'], sum(d['active_min'] or 0 for d in got['days']))

    def test_only_a_real_project_has_a_page(self):
        self.page.base()  # coaching is known by his time alone
        self.assertEqual([self.page.known(k) for k in ('hq', GAME_KEY, 'coaching', '', 'no-such', '(home)', 'scratch')],
                         [True, True, True, False, False, False, False])
        keys = [p['key'] for p in self.page.index()['projects']]
        self.assertEqual(sorted(keys), sorted(studio.load_projects()))

    def test_a_made_up_name_never_starts_the_slow_read(self):
        with mock.patch.object(self.page, 'read_base', side_effect=AssertionError('read the transcripts')):
            self.assertFalse(self.page.known('no-such'))
            self.assertTrue(self.page.known('beacon'))

    def test_a_folder_without_a_page_gets_no_link(self):
        with open(os.path.join(ROOT, 'web', 'project-parts.js'), encoding='utf-8') as f:
            self.assertIn(f'/{studio.LOOSE.pattern}/', f.read())

    def test_the_transcripts_are_read_once(self):
        with mock.patch.object(week, 'read_corpus', wraps=week.read_corpus) as read:
            self.page.view('beacon')
        self.assertEqual(read.call_count, 1)

    def test_an_old_base_is_shown_at_once_and_said_to_be_old(self):
        import server
        self.assertEqual(project.BASE_STALE, server.PAGE_STALE)
        self.assertFalse(self.page.settled('beacon'))
        self.page.view('beacon')
        self.assertTrue(self.page.settled('beacon'))
        self.page.read_at -= project.BASE_FRESH + 1
        self.assertFalse(self.page.settled('beacon'))  # a page drawn from it is old too, whatever its own age

    def test_labs_can_ask_for_his_hours(self):
        got = self.page.labs()
        self.assertEqual((got['kind'], got['unit']), ('breakdown', 'h'))
        self.assertIn(0.2, [x['value'] for x in got['items']])  # the 12 minutes in beacon, one of the tools' folders

    def test_the_span_ends_today(self):
        dates = project.span(DAY, 30)
        self.assertEqual((len(dates), dates[-1]), (30, DAY))
        self.assertEqual(datetime.date.fromisoformat(dates[0]), datetime.date(2026, 11, 15))


class Route(unittest.TestCase):
    """GET /api/project: his login or the token only, and a name nobody knows is a 404, not an empty page."""
    def ask(self, writer, q, known=True):
        import server
        h = mock.Mock(spec=['task_writer', 'send_json', 'send_cached', 'project', 'headers'])
        h.headers = {'X-Stale-Ok': '1'}
        h.task_writer.return_value = writer
        h.project.known.return_value = known
        h.send_project = lambda key, build: server.Handler.send_project(h, key, build)
        server.Handler.get_project(h, '/api/project', q)
        return h

    def test_what_it_answers(self):
        self.assertEqual(self.ask(None, {'k': 'x'}).send_json.call_args[0][0], 401)
        self.assertEqual(self.ask('agent', {'k': 'x'}, known=False).send_json.call_args[0][0], 404)
        self.assertEqual(self.ask('agent', {'k': 'x'}).send_cached.call_args[0][0], ('project', 'x'))
        self.assertEqual(self.ask('agent', {}).send_cached.call_args[0][0], ('project', ''))


if __name__ == '__main__':
    unittest.main()
