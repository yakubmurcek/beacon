"""May he call this firm: the state follows the number's source, the firm's own word wins, and a no holds everywhere."""
import json
import os
import tempfile
import unittest

from tests.test_outreach import Outreach, write  # first: it puts hub/ on the path and the example settings in place

from callrules import number_key, numbers  # isort: skip
from store import Store  # isort: skip

LIST = 'knowledge/reference/outreach/leads.json'
PHONES = {'Site Firm': ('website', '601 000 001'), 'Book Firm': ('directory', '601 000 002'), 'Map Firm': ('maps', '601 000 003'),
          'Open Map Firm': ('osm', '601 000 004'), 'Odd Firm': ('a friend', '601 000 005'), 'No Source': ('', '601 000 006'),
          'Same Number': ('maps', '+420 601 000 002, 601 000 009'), 'Mute Firm': ('maps', '')}


def lead(name, source, phone, **more):
    rows = [{'label': 'Phone', 'text': phone}] if phone else [{'label': 'Seat', 'text': 'Brno'}]
    return {'name': name, 'project': 'business', 'town': 'Brno', 'phone_from': source,
            'detail': [{'title': 'The firm', 'rows': rows}], **more}


class CallRulesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        rows = [lead(k, *v) for k, v in PHONES.items()] + [lead('Our Client', 'directory', '601 000 007', status='client')]
        write(tmp.name, LIST, json.dumps({'leads': rows}))
        self.store = Store(os.path.join(tmp.name, 'hub.db'))
        self.o = Outreach(tmp.name, tmp.name).keep_calls(self.store)

    def one(self, name):
        return next(x for x in self.o.view()['leads'] if x['name'] == name)

    def state(self, name):
        return self.one(name).get('call', {}).get('state')

    def test_the_source_decides_and_nothing_is_ok_by_itself(self):
        self.assertEqual({k: self.state(k) for k in PHONES}, {
            'Site Firm': 'check', 'Book Firm': 'consent', 'Map Firm': 'check', 'Open Map Firm': 'check', 'Odd Firm': 'check',
            'No Source': 'check', 'Same Number': 'check', 'Mute Firm': None})
        self.assertEqual(self.state('Our Client'), 'ok')
        self.assertEqual(self.one('No Source')['call']['from'], 'Not written down')

    def test_a_no_holds_for_the_number_in_every_list_and_nothing_can_dial_it(self):
        self.o.call(self.one('Book Firm')['id'], 'no', 'asked us to stop')
        for name in ('Book Firm', 'Same Number'):
            got = self.one(name)
            self.assertEqual((got['call']['state'], got['call']['note']), ('no', 'asked us to stop'))
            self.assertNotIn('tel:', json.dumps(got))
        self.assertNotIn('tel:601000002', json.dumps(self.o.page()))
        self.assertEqual(self.state('Map Firm'), 'check')

    def test_a_no_wins_over_being_a_client_and_survives_a_restart(self):
        self.o.call(self.one('Our Client')['id'], 'no')
        self.o.keep_calls(self.store)
        self.assertEqual(self.state('Our Client'), 'no')

    def test_a_yes_needs_its_proof_and_the_newest_answer_counts(self):
        key = self.one('Map Firm')['id']
        with self.assertRaises(ValueError):
            self.o.call(key, 'yes', '  ')
        self.o.call(key, 'yes', 'the owner, in the shop, 30 Dec')
        self.assertEqual(self.state('Map Firm'), 'ok')
        self.o.call(key, 'no')
        self.assertEqual(self.state('Map Firm'), 'no')
        self.o.call(key, '')
        self.assertEqual(self.state('Map Firm'), 'check')
        self.assertIn('tel:', json.dumps(self.one('Map Firm')))
        with self.store.connect() as con:
            self.assertEqual(con.execute('SELECT count(*) FROM call_answers').fetchone()[0], 3)  # what was said stays on file

    def test_bad_answers_are_refused(self):
        with self.assertRaises(LookupError):
            self.o.call('nobody', 'no')
        with self.assertRaises(ValueError):
            self.o.call(self.one('Map Firm')['id'], 'maybe')

    def test_the_job_search_sells_nothing_by_phone(self):
        job = {'id': 'a', 'project': 'job-search', 'detail': [{'rows': [{'url': 'tel:601000001', 'text': '601 000 001'}]}]}
        self.assertEqual(self.o.calls.mark([job], skip='job-search'), [job])

    def test_numbers_read_the_same_however_they_are_written(self):
        self.assertEqual(number_key('+420 601 000 001'), number_key('601000001'))
        self.assertEqual(numbers({'detail': [{'rows': [{'url': 'tel:+420601000001', 'text': '601 000 001, +420 602 000 002'}]}]}),
                         ['601000001', '602000002'])


if __name__ == '__main__':
    unittest.main()
