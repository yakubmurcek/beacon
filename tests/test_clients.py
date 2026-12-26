"""Client apps (hub/clients.py): never green without a fresh check, the right part red, uptime only over watched time."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'hub'))

import clients
from flows import build

NOW = 1_800_000_000.0
DAY = 86400
GOOD = {'ok': True, 'confirmed': False, 'value': '', 'note': ''}
BAD = {'ok': False, 'confirmed': True, 'value': '', 'note': 'no answer'}
CFG = {'name': 'Example shop', 'what': 'Finds mistakes', 'pipeline': 'shop'}


def flows(**states):
    parts = ('site', 'app', 'runs', 'data', 'backup')
    return {'pipelines': [{'name': 'shop', 'why': 'w', 'steps': [
        {'id': p, 'part': p, 'state': states.get(p, 'ok'), 'why': None, 'next': []} for p in parts]}]}


def status(at=NOW - 60, outages=(), **checks):
    return {'at': at, 'since': NOW - 10 * DAY, 'outages': list(outages),
            'checks': {'site': GOOD, 'app': GOOD, 'backup': GOOD, **checks}}


def run(i=1, state='ok', at='2026-11-10T08:00:00+00:00'):
    return {'id': i, 'at': at, 'file': 'secret-name.xlsx', 'items': 10, 'findings': 2,
            'suspected': 0, 'unverifiable': 0, 'ms': 5, 'state': state, 'error': None}


RUNS = {'total': 1, 'rules': {'active': 1, 'total': 2}, 'runs': [run()]}


def join(st, raw=None, fl=None):
    return clients.join('shop', CFG, fl or flows(), st, raw or RUNS, NOW)


def step(app, part):
    return next(s for s in app['steps'] if s['part'] == part)


class Verdict(unittest.TestCase):
    def test_all_fine_is_up(self):
        self.assertEqual(join(status())['state'], 'up')

    def test_a_silent_watch_is_never_green(self):
        app = join(status(at=NOW - clients.STALE_SEC - 1))
        self.assertEqual(app['state'], 'unknown')
        self.assertEqual(step(app, 'app')['state'], 'unwatched')

    def test_an_unreadable_watch_is_never_green(self):
        self.assertEqual(join({'error': 'no answer'})['state'], 'unknown')

    def test_only_the_broken_part_is_red(self):
        app = join(status(app=BAD))
        self.assertEqual(app['state'], 'down')
        self.assertEqual([s['part'] for s in app['steps'] if s['state'] == 'bad'], ['app'])
        self.assertEqual(step(app, 'app')['why'], 'no answer')

    def test_a_side_part_down_needs_a_look_but_the_app_works(self):
        self.assertEqual(join(status(backup=BAD))['state'], 'attention')

    def test_one_bad_answer_is_no_outage_yet(self):
        app = join(status(app={**BAD, 'confirmed': False}))
        self.assertEqual(app['state'], 'up')
        self.assertEqual(step(app, 'app')['state'], 'warn')

    def test_a_dead_service_stays_red_when_the_check_passes(self):
        self.assertEqual(join(status(), fl=flows(app='bad'))['state'], 'down')

    def test_failing_checks_or_an_unreadable_log_are_never_green(self):
        self.assertEqual(join(status(), {'total': 1, 'runs': [run(state='failed')]})['state'], 'attention')
        self.assertEqual(join(status(), {'error': 'no answer'})['state'], 'attention')
        self.assertEqual(join(status(), {'error': clients.UNSET})['state'], 'up')

    def test_a_part_the_watch_could_not_read_is_not_called_broken(self):
        app = join(status(site={**GOOD, 'ok': False, 'unread': True, 'note': 'waits for the app'}, app=BAD))
        self.assertEqual((step(app, 'site')['state'], step(app, 'app')['state'], app['state']), ('unwatched', 'bad', 'down'))

    def test_the_checks_part_follows_the_last_run(self):
        self.assertEqual(step(join(status(), {'total': 1, 'runs': [run(state='failed')]}), 'runs')['state'], 'warn')
        broken = join(status(), {'error': 'no answer'})
        self.assertEqual((step(broken, 'runs')['state'], step(broken, 'data')['state']), ('unwatched', 'warn'))
        self.assertEqual(broken['runs'], {'error': 'no answer'})


class Uptime(unittest.TestCase):
    def test_counts_only_watched_time_and_overlaps_once(self):
        out = [{'start': NOW - 2 * DAY, 'end': NOW - 1 * DAY, 'part': 'app'},
               {'start': NOW - 1.5 * DAY, 'end': NOW - 1 * DAY, 'part': 'site'}]
        up = join(status(at=NOW, outages=out))['uptime']
        self.assertEqual(up['pct'], 90.0)  # one day of the ten it was watched, not of thirty
        states = [d['state'] for d in up['days']]
        self.assertEqual((len(states), states.count('unwatched'), states.count('down')), (30, 19, 2))

    def test_time_nobody_watched_never_counts_as_up(self):
        gap = {'start': NOW - 5 * DAY, 'end': NOW - 3 * DAY}
        out = [{'start': NOW - 2 * DAY, 'end': NOW - DAY, 'part': 'app'}]
        up = join({**status(at=NOW, outages=out), 'gaps': [gap]})['uptime']
        self.assertEqual(up['pct'], 87.5)  # one day of the eight anyone looked
        self.assertGreater([d['state'] for d in up['days']].count('unwatched'), 20)

    def test_a_missed_backup_is_no_downtime(self):
        missed = {'start': NOW - DAY, 'end': None, 'part': 'backup'}
        self.assertEqual(join(status(at=NOW, outages=[missed]))['uptime']['pct'], 100.0)


class Reading(unittest.TestCase):
    def test_a_command_that_fails_or_prints_junk_says_so(self):
        with self.assertLogs('beacon.clients', 'WARNING'):
            self.assertIn('error', clients.read(['false']))
            self.assertIn('error', clients.read(['/no/such/program']))
            self.assertIn('error', clients.read(['echo', 'not json']))
        self.assertIn('error', clients.read(['echo', '[]']))

    def test_reads_what_a_command_prints(self):
        with tempfile.NamedTemporaryFile('w', suffix='.json') as f:
            f.write('{"at": 1}')
            f.flush()
            self.assertEqual(clients.read(['cat', f.name]), {'at': 1})

    def test_a_run_with_a_broken_date_is_left_out_and_an_odd_state_is_no_success(self):
        rows = clients.runs_of({'runs': [run(1, at='?'), run(2, state='what')]})['list']
        self.assertEqual([(r['id'], r['state']) for r in rows], [(2, 'failed')])


class Labs(unittest.TestCase):
    def test_file_names_never_reach_a_model(self):
        with mock.patch.dict(clients.CONFIG, {'clients': {'_about': 'x', 'shop': {**CFG, 'status': ['s'], 'runs': ['r']}}}):
            c = clients.Clients(flows, lambda cmd: status(at=clients.time.time()) if cmd == ['s'] else RUNS)
            out = c.labs()
        self.assertEqual(out['count'], 1)
        self.assertEqual(out['items'][0]['tone'], 'good')
        self.assertNotIn('secret-name', str(out))

    def test_the_last_run_is_told_in_the_hubs_own_day(self):
        after_midnight = {'runs': [run(at='2026-12-01T00:30:00+01:00')]}
        with mock.patch.dict(clients.CONFIG, {'clients': {'shop': {**CFG, 'status': ['s'], 'runs': ['r']}}}), \
                mock.patch.object(clients, 'TIMEZONE', 'Europe/Prague'):
            out = clients.Clients(flows, lambda cmd: status() if cmd == ['s'] else after_midnight).labs()
        self.assertIn('last 2026-12-01', out['items'][0]['sub'])


class Registry(unittest.TestCase):
    def test_a_step_keeps_its_title_and_part(self):
        one = {'id': 'a', 'title': 'The app', 'label': 'L', 'kind': 'service', 'part': 'app'}
        doc = {'pipeline': [{'name': 'shop', 'title': 'T', 'step': [one]}]}
        s = build(doc, [])[0]['steps'][0]
        self.assertEqual((s['title'], s['part']), ('The app', 'app'))


if __name__ == '__main__':
    unittest.main()
