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

    def test_a_no_ends_only_where_it_was_said(self):
        self.o.call(self.one('Book Firm')['id'], 'no')
        both = self.one('Same Number')
        self.assertEqual(both['call']['via'], 'Book Firm')
        for say in ('yes', ''):  # it has a second number of its own: neither answer may bring the refused one back
            with self.assertRaises(ValueError):
                self.o.call(both['id'], say, 'the owner')
            self.assertEqual((self.state('Same Number'), self.state('Book Firm')), ('no', 'no'))
        self.o.call(self.one('Book Firm')['id'], '')
        self.assertEqual((self.state('Same Number'), self.state('Book Firm')), ('check', 'consent'))

    def test_a_yes_is_not_lent_to_another_firm(self):
        self.o.call(self.one('Same Number')['id'], 'yes', 'the owner')
        self.assertEqual((self.state('Same Number'), self.state('Book Firm')), ('ok', 'consent'))

    def test_a_firm_that_left_the_page_lends_its_no_but_never_its_yes(self):
        def firm(key, *phones):
            rows = [{'url': f'tel:{p}', 'text': p} for p in phones]
            return {**lead(key, 'maps', ''), 'id': key, 'detail': [{'rows': rows}]}

        rules, a, b = self.o.calls, '601000001', '601000002'
        gone, here = firm('gone', a), firm('here', a)

        def state(x):
            return rules.mark([x])[0]['call']['state']

        rules.answer(gone, 'yes', 'the owner')
        self.assertEqual(state(here), 'check')
        rules.answer(here, 'no', '')
        for say in ('yes', ''):  # newer words of the firm that left never lift this firm's own no
            rules.answer(gone, say, 'the owner')
            self.assertEqual(state(here), 'no')
        rules.answer(here, 'yes', 'the owner')
        self.assertEqual(state(here), 'ok')
        rules.answer(gone, 'no', '')
        self.assertEqual(state(here), 'no')
        two = firm('two', b)
        rules.answer(two, 'yes', 'the owner')  # about its first number only
        self.assertEqual(state(two), 'ok')
        self.assertEqual(state(firm('two', a, b)), 'no')

    def test_a_renamed_firm_keeps_its_no_and_can_take_it_back(self):
        detail = [{'rows': [{'url': 'tel:601000001', 'text': '601 000 001'}]}]
        old = {**lead('Old Name', 'maps', ''), 'id': 'old', 'detail': detail}
        rules = self.o.calls
        rules.answer(old, 'no', '')
        new = {**old, 'id': 'new', 'name': 'New Name'}
        self.assertEqual(rules.mark([new])[0]['call']['via'], '')
        rules.answer(new, '', '')
        self.assertEqual(rules.mark([new])[0]['call']['state'], 'check')

    def test_the_job_search_sells_nothing_by_phone(self):
        job = {'id': 'a', 'project': 'job-search', 'detail': [{'rows': [{'url': 'tel:601000001', 'text': '601 000 001'}]}]}
        self.assertEqual(self.o.calls.mark([job], skip='job-search'), [job])
        self.o.call(self.one('Site Firm')['id'], 'no')
        firm = self.one('Site Firm')
        got = self.o.calls.mark([job, firm], skip='job-search')[0]
        self.assertNotIn('call', got)
        self.assertNotIn('tel:', json.dumps(got))

    def test_numbers_read_the_same_however_they_are_written(self):
        self.assertEqual(number_key('+420 601 000 001'), number_key('601000001'))
        self.assertEqual(numbers({'detail': [{'rows': [{'url': 'tel:+420601000001', 'text': '601 000 001, +420 602 000 002'}]}]}),
                         ['601000001', '602000002'])
        for text in ('601 000 001 (24/7)', '601 000 001 (8-16)', '601 000 001 602 000 002'):
            self.assertIn('601000001', numbers({'detail': [{'rows': [{'url': 'tel:601000001', 'text': text}]}]}))
        self.assertEqual(numbers({'detail': [{'rows': [{'url': 'tel:+420601000001;ext=12', 'text': 'call'}]}]}), ['601000001'])


if __name__ == '__main__':
    unittest.main()
