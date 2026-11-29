"""The weekly event list: how the hub keeps the scout's post, the Labs rows it draws, and the routes (task 2102)."""
import datetime
import importlib
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('BEACON_CONFIG', os.path.join(ROOT, 'config.example.json'))
sys.path.insert(0, os.path.join(ROOT, 'hub'))
LiveHub = importlib.import_module('test_tasks').LiveHub
EventScout = importlib.import_module('eventscout').EventScout
Labs = importlib.import_module('labs').Labs
Store = importlib.import_module('store').Store

TODAY = datetime.date(2026, 11, 30)


def event(title, start, clients=5, job=5, **kw):
    return {'title': title, 'url': f'https://example.com/{title.lower().replace(" ", "-")}', 'start': start,
            'city': 'Brno', 'why': 'founders  who\nbuy websites', 'clients': clients, 'job': job, **kw}


class Keep(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.scout = EventScout(Store(os.path.join(self.tmp.name, 'u.db')))

    def tearDown(self):
        self.tmp.cleanup()

    def test_empty_then_last_post_wins(self):
        self.assertEqual(self.scout.view(), {'at': None, 'events': []})
        self.assertEqual(self.scout.save({'at': 1, 'events': [event('A', '2026-12-01T18:00')]}), {'ok': True, 'events': 1})
        self.scout.save({'at': '2026-12-07T07:45:00', 'events': []})
        v = self.scout.view()
        self.assertEqual(v['events'], [])
        self.assertEqual(v['at'], datetime.datetime(2026, 12, 7, 7, 45).timestamp())

    def test_refuses_anything_but_a_list_of_events(self):
        for body in (None, [], {}, {'events': 'x'}, {'events': ['x']}, {'events': [], 'at': 'not a time'}):
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.scout.save(body)

    def test_labs_rows_best_first_with_score_day_and_link(self):
        self.scout.save({'events': [
            event('Low', '2026-12-02T18:00', 3, 4),
            event('Job fair', '2026-12-03T10:00', 4, 8),
            event('Founders night', '2026-12-05', 8, 2),
            event('Same score later', '2026-12-09T18:30', 8, 1),
            event('Gone', '2026-11-29T18:00', 9, 9),
        ]})
        got = self.scout.items(TODAY)
        self.assertEqual([x['title'] for x in got['items']], ['Founders night', 'Same score later', 'Job fair', 'Low'])
        self.assertEqual(got['items'][0]['sub'], '8/10 clients · Sat 5.12. Brno · founders who buy websites')
        self.assertEqual(got['items'][2]['sub'], '8/10 job · Thu 3.12. 10:00 Brno · founders who buy websites')
        self.assertEqual([x['tone'] for x in got['items']], ['good', 'good', 'good', ''])
        self.assertEqual(got['items'][0]['url'], 'https://example.com/founders-night')
        self.assertEqual((got['count'], got['worth'], got['limit']), (4, 3, 40))

    def test_a_record_missing_fields_still_lists_and_a_bad_link_is_dropped(self):
        self.scout.save({'events': [{'start': '2026-12-01', 'clients': float('inf'), 'job': float('nan')},
                                    {'title': 'X', 'start': 'soon?', 'url': 'javascript:alert(1)'}]})
        got = self.scout.items(datetime.date(2026, 1, 1))
        self.assertEqual([x['title'] for x in got['items']], ['?', 'X'])
        self.assertNotIn('url', got['items'][1])
        self.assertEqual(got['items'][1]['sub'], '0/10 clients · ? ?')

    def test_labs_source_reads_the_same_database(self):
        store = self.scout.store
        self.scout.save({'events': [event('Meetup', '2099-01-05T18:00', 7, 3)]})
        got = Labs(store).source('events_week')
        self.assertEqual(got['count'], 1)
        self.assertEqual(got['items'][0]['title'], 'Meetup')


class Routes(LiveHub, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.saved_scout = self.server.Handler.eventscout
        self.server.Handler.eventscout = EventScout(self.server.Handler.store)

    def tearDown(self):
        self.server.Handler.eventscout = self.saved_scout
        super().tearDown()

    def test_an_agent_posts_and_he_reads_it(self):
        body = {'at': '2026-11-30T07:41:00', 'events': [event('Meetup', '2026-12-01T18:00')]}
        self.assertEqual(self.call('/api/eventscout', body)[0], 401)
        self.assertEqual(self.call('/api/eventscout', body, {'Authorization': 'Bearer tok'}), (200, {'ok': True, 'events': 1}))
        self.assertEqual(self.call('/api/eventscout', {'events': 3}, {'Authorization': 'Bearer tok'})[0], 400)
        status, got = self.call('/api/eventscout', headers=self.me())
        self.assertEqual(status, 200)
        self.assertEqual(got['events'][0]['title'], 'Meetup')


if __name__ == '__main__':
    unittest.main()
