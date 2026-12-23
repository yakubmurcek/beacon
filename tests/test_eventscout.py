"""The networking scout's page (hub/eventscout.py): runs kept as files, every number counted once, who may read and write."""
import copy
import datetime
import importlib
import json
import os
import sys
import tempfile
import unittest

from tests.test_tasks import LiveHub

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'hub'))
EventScout = importlib.import_module('eventscout').EventScout


def ev(n=1, **more):
    return {'title': f'Meetup {n}', 'url': f'https://example.com/{n}', 'start': f'2030-01-{n:02d}T18:00:00', 'city': 'Brno',
            'price': 'free', 'why': 'Owners', 'clients': 7, 'job': 3, 'access': 'open', 'access_note': '', 'link': 'ok',
            'found_by': ['a'], 'remembered': False, 'series': None, **more}


def agent(name, start, end, steps=()):
    clock = '2029-12-31T06:{:02d}:00Z'.format
    return {'name': name, 'model': 'claude-sonnet-5', 'start': clock(start), 'end': clock(end), 'tokens_out': 100,
            'sites': ['example.com'], 'steps': [{'t': clock(t), 'kind': kind, 'what': what} for t, kind, what in steps]}


RUN = {'at': '2029-12-31T07:20:00', 'pinged': True, 'found': {'a': 2, 'b': 2}, 'missing': [],
       'events': [ev(1), ev(2, found_by=['a', 'b'], access='closed', access_note='Members only'),
                  ev(3, found_by=['b'], link='dead'),
                  ev(4, found_by=[], remembered=True, series=0)],
       'picks': [], 'sent': ['https://example.com/1|2030-01-01T18:00:00'],
       'trace': {'agents': [agent('a', 0, 8, [(1, 'search', 'meetups'), (2, 'open', 'example.com')]),
                            agent('b', 0, 9, [(3, 'read', 'example.com')]), agent('lead', 9, 15)]}}
TOKEN = {'Authorization': 'Bearer tok'}


def run(**more):
    return {**copy.deepcopy(RUN), **more}


class Boxes:
    def __init__(self, jobs):
        self.jobs = jobs

    def view(self):
        return {'machines': [{'machine': 'box', 'jobs': self.jobs}]}


class Runs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = os.path.join(tmp.name, 'eventscout')
        self.es = EventScout(self.folder)

    def test_no_run_yet_is_an_answer(self):
        self.assertEqual(self.es.view(), {'runs': [], 'run': None, 'job': None, 'late_days': 8})
        self.assertEqual(self.es.items()['items'], [])

    def test_the_numbers_are_counted_from_the_events(self):
        self.es.save(run())
        n = self.es.view()['runs'][0]
        want = {'events': 4, 'new': 3, 'remembered': 1, 'found': 4, 'only_a': 1, 'only_b': 1, 'both': 1, 'shut': 1, 'sent': 1,
                'picked': 0, 'sites': 1, 'steps': 3, 'seconds': 900, 'tokens': 300, 'trial': False, 'failed': None}
        self.assertEqual({k: n[k] for k in want}, want)
        self.assertEqual(n['links'], {'ok': 3, 'blocked': 0, 'dead': 1, 'unknown': 0})
        self.assertEqual(n['only_a'] + n['only_b'] + n['both'], n['new'])

    def test_the_page_gets_marks_and_seconds(self):
        self.es.save(run())
        r = self.es.view()['run']
        self.assertEqual([e['sent'] for e in r['events_list']], [True, False, False, False])
        self.assertEqual(r['agents'][0]['steps'], [[60.0, 'search', 'meetups'], [120.0, 'open', 'example.com']])
        self.assertEqual((r['agents'][2]['start'], r['agents'][2]['end']), (540.0, 900.0))
        self.assertEqual(r['code'][0], 900.0)
        self.assertGreaterEqual(r['code'][1], r['code'][0])

    def test_every_try_is_kept_with_its_cost(self):
        tries = [{'name': 'a', 'try': 1, 'seconds': 2100, 'cost': None, 'result': 'took too long'},
                 {'name': 'a', 'try': 2, 'seconds': 600, 'cost': 1.5, 'result': 'ok'},
                 {'name': 'lead', 'try': 1, 'seconds': 90, 'cost': 0.504, 'result': 'ok'}]
        self.es.save(run(tries=[*tries, {'name': 'x'}, 3]))
        r = self.es.view()['run']
        self.assertEqual((r['tries'], r['cost']), (tries, 2.0))
        self.es.save(run())  # a run from before tries were kept says nothing about its cost
        self.assertEqual((self.es.view()['run']['tries'], self.es.view()['run']['cost']), ([], None))

    def test_the_same_run_again_replaces_it(self):
        self.es.save(run())
        self.es.save(run(events=[ev(1)]))
        self.assertEqual([r['events'] for r in self.es.view()['runs']], [1])
        self.assertEqual(os.listdir(self.folder), ['2029-12-31T07-20-00.json'])

    def test_a_failed_run_is_told_and_the_last_list_stays(self):
        self.es.save(run())
        self.es.save(run(at='2030-01-07T07:20:00', events=[], failed='Both scouts ran out of time.'))
        v = self.es.view()
        self.assertEqual(v['runs'][0]['failed'], 'Both scouts ran out of time.')
        self.assertEqual(v['run']['id'], '2029-12-31T07-20-00')
        self.assertEqual(self.es.view('2030-01-07T07-20-00')['run']['events'], 0)
        self.assertRaises(ValueError, self.es.view, '../usage')

    def test_a_broken_file_never_hides_the_others(self):
        self.es.save(run())
        with open(os.path.join(self.folder, '2030-01-07T07-20-00.json'), 'w', encoding='utf-8') as f:
            f.write('{"at":')
        with self.assertLogs('beacon.eventscout', 'WARNING'):
            self.assertEqual(len(self.es.view()['runs']), 1)

    def test_what_is_no_run_is_refused_and_not_kept(self):
        bad = [[], {}, run(at='../../x'), run(at='2029-12-31'), run(events={}), run(events=[ev(1, url='javascript:alert(1)')]),
               run(events=[ev(1, clients=11)]), run(events=[ev(1, job=None)]), run(events=[ev(1, start='soon')]),
               run(events=[ev(1, title='')])]
        for body in bad:
            with self.subTest(str(body)[:60]):
                self.assertRaises(ValueError, self.es.save, body)
        self.assertFalse(os.path.exists(self.folder))

    def test_an_unknown_word_never_breaks_the_page(self):
        broken = {**agent('b', 5, 9), 'start': 'yesterday'}
        self.es.save(run(trace={'agents': [{**agent('a', 0, 8), 'model': '<synthetic>'}]}))
        self.assertEqual(self.es.view()['run']['agents'][0]['model'], '')
        self.es.save(run(events=[ev(1, access='maybe', link='?', series=5, city='')],
                         trace={'agents': [broken, {'name': 'x'}, 3]}))
        r = self.es.view()['run']
        e = r['events_list'][0]
        self.assertEqual((e['access'], e['link'], e['series'], e['city'], r['agents']), ('unknown', 'unknown', None, '?', []))

    def test_the_job_comes_from_its_machine(self):
        job = {'name': 'event-scout', 'status': 'ok', 'last_run': 1, 'next_run': 2}
        self.assertEqual(EventScout(self.folder, Boxes([{'name': 'other'}, job])).job(),
                         {'machine': 'box', 'status': 'ok', 'last_run': 1, 'next_run': 2})
        self.assertIsNone(EventScout(self.folder, Boxes([])).job())

    def test_labs_lists_what_is_still_to_come_best_first(self):
        self.es.save(run(events=[ev(1, clients=9), ev(3, clients=4, access='closed'), ev(5, clients=8),
                                  ev(6, clients=8, series=2)]))
        got = self.es.items(datetime.date(2030, 1, 2))
        self.assertEqual([i['title'] for i in got['items']], ['Meetup 5', 'Meetup 3'])
        self.assertEqual((got['worth'], got['items'][0]['tone'], got['items'][1]['tone']), (1, 'good', ''))
        self.assertIn('write to the organizer first', got['items'][1]['sub'])


class Routes(LiveHub, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.server.Handler.eventscout = EventScout(os.path.join(self.tmp.name, 'eventscout'))

    def test_only_the_token_writes_and_only_he_or_the_token_reads(self):
        self.assertEqual(self.call('/api/eventscout', RUN)[0], 401)
        self.assertEqual(self.call('/api/eventscout', RUN, self.me())[0], 403)
        self.assertEqual(self.call('/api/eventscout', RUN, TOKEN), (200, {'ok': True, 'run': '2029-12-31T07-20-00', 'events': 4}))
        self.assertEqual(self.call('/api/eventscout')[0], 401)
        for who in (TOKEN, self.me()):
            self.assertEqual(self.call('/api/eventscout', headers=who)[1]['run']['events'], 4)

    def test_bad_input_is_a_400(self):
        for body in ({'at': 'x'}, run(events=[3]), run(trace={'agents': [{**agent('a', 0, 1), 'tokens_out': [1]}]})):
            with self.subTest(json.dumps(body)[:50]):
                self.assertEqual(self.call('/api/eventscout', body, TOKEN)[0], 400)
        self.assertEqual(self.call('/api/eventscout?run=nope', headers=TOKEN)[0], 400)


if __name__ == '__main__':
    unittest.main()
