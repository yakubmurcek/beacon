"""Where to sell next (hub/places.py): a place is told in words with its source and year, never by its score, and what is
not certain says so. Every place and number here is made up."""
import json
import os
import tempfile
import unittest

from tests.test_outreach import Outreach  # first: it puts hub/ on the path and the example settings in place

from tests import market_fixture as fixture  # isort: skip

import places  # isort: skip
from marketmap import MarketMap, phones  # isort: skip


class PlacesTest(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(json.dumps(fixture.PLACES))

    def city(self, slug):
        return next(c for c in places.clean(self.doc)['cities'] if c['id'] == slug)

    def fact(self, slug, key):
        return next(f for f in self.city(slug)['facts'] if f['id'] == key)

    def test_the_verdict_is_words_and_no_score_reaches_the_page(self):
        got = {c['id']: c['verdict']['word'] for c in places.clean(self.doc)['cities']}
        self.assertEqual(got, {
            'northport': 'Very good', 'southport': 'Go next', 'hilltown': 'No cold mail', 'farville': 'Leave it'})
        self.assertNotIn('score', json.dumps(places.clean(self.doc)))

    def test_countries_and_cities_stand_best_first(self):
        d = places.clean(self.doc)
        self.assertEqual([(c['place'], c['name']) for c in d['countries']], [(1, 'Northland'), (2, 'Hillland')])
        self.assertEqual([c['name'] for c in d['cities']], ['Northport', 'Southport', 'Hilltown', 'Farville'])

    def test_a_country_is_told_by_the_city_to_go_to_first(self):
        north = places.clean(self.doc)['countries'][0]
        self.assertEqual((north['best'], north['verdict']['word'], north['hours'], north['against']),
                         ('Southport', 'Go next', 3.5, 'Small'))
        self.assertEqual((north['firms'], north['cities']), (90000, ['northport', 'southport']))

    def test_the_first_of_the_picks_tells_the_country_not_the_best_scored(self):
        self.doc['next'].append({'slug': 'northport', 'why': 'Rich'})
        self.assertEqual(places.clean(self.doc)['countries'][0]['best'], 'Southport')

    def test_a_country_is_sorted_by_the_price_it_shows(self):
        north = places.clean(self.doc)['countries'][0]
        shown = next(f for f in north['facts'] if f['id'] == 'price')
        self.assertEqual((north['price'], shown['value'], shown['text']), (1500, 1500, 'About €1,500'))

    def test_how_many_firms_a_country_has_says_where_from(self):
        demand = self.doc['countries'][1]['facts']['demand']

        def source():
            firms = next(f for f in places.clean(self.doc)['countries'][0]['facts'] if f['id'] == 'firms')
            return firms['url'], firms['year']
        self.assertEqual(source(), ('https://example.com/facts', 2028))
        demand.update(small_firms_url='https://example.com/count', small_firms_year=2026)   # counted elsewhere than the websites
        self.assertEqual(source(), ('https://example.com/count', 2026))

    def test_money_is_written_one_way(self):
        self.doc['countries'][1]['contact']['fine'] = 'EUR 200 to EUR 5,000'
        said = json.dumps(places.clean(self.doc), ensure_ascii=False)
        self.assertNotIn('EUR', said)
        self.assertIn('€200 to €5,000', said)
        self.assertEqual(self.city('southport')['why'], 'Near, €1,500 a site')

    def test_a_doubt_about_one_answer_stands_on_it(self):
        self.assertIn('Asking prices', self.fact('northport', 'price')['unsure'])
        self.doc['countries'][1]['facts']['money']['note'] = 'The lowest price each asks'
        self.assertEqual(self.fact('northport', 'price')['unsure'], 'The lowest price each asks')

    def test_the_page_gets_the_doubts_that_change_a_decision_and_no_long_list(self):
        d = places.clean(self.doc)
        self.assertEqual(d['warn'], {'email': 'The law at home may count too.', 'answers': '', 'price': 'Asking prices.'})
        self.assertNotIn('limits', d)

    def test_the_law_is_told_channel_by_channel_and_a_doubt_is_marked(self):
        sure, shaky = self.city('northport')['contact'], self.city('hilltown')['contact']
        self.assertEqual([sure[k] for k in places.CHANNELS], ['yes', 'no', 'yes', 'yes', 'unclear'])
        self.assertEqual((sure['unsure'], sure['read']), ('', '2030-01-01'))
        self.assertIn('Not certain', shaky['unsure'])

    def test_willing_to_answer_is_apart_from_speaking_english(self):
        self.assertEqual((self.city('northport')['likely'], self.city('northport')['english']), (False, True))
        self.assertIn('guess', self.fact('northport', 'answers')['unsure'])
        self.assertEqual(self.fact('northport', 'speaks')['unsure'], '')

    def test_every_answer_has_its_source_and_year_and_an_unknown_one_says_nothing(self):
        price = self.fact('northport', 'price')
        self.assertEqual((price['text'], price['year'], price['url']), ('About €2,100', 2029, 'https://example.com/prices'))
        for key in ('price', 'rivals', 'sites'):
            self.assertEqual((self.fact('hilltown', key)['text'], self.fact('hilltown', key)['unsure']), ('', ''), key)
        self.assertEqual(self.city('northport')['years'], [2027, 2029])

    def test_a_script_link_never_reaches_the_page(self):
        self.doc['countries'][0]['facts']['demand']['url'] = self.doc['countries'][0]['contact']['url'] = 'javascript:x'
        self.assertNotIn('javascript:', json.dumps(places.clean(self.doc)))

    def test_only_names_are_needed(self):
        d = places.clean({'countries': [{'code': 'XX', 'name': 'X'}], 'cities': [
            {'slug': 'x', 'name': 'X', 'country': 'XX'}, {'slug': 'lost'}]})
        self.assertEqual([c['verdict']['word'] for c in d['cities']], ['Possible'])
        self.assertEqual(d['cities'][0]['years'], [])

    def test_the_market_reads_the_file_beside_the_cities(self):
        with tempfile.TemporaryDirectory() as brain:
            m = MarketMap(brain, Outreach(brain, brain))
            self.assertEqual(m.places(), {'countries': [], 'cities': []})
            folder = fixture.write(brain, fixture.market(3))
            self.assertEqual([c['slug'] for c in m.view()['cities']], ['exampleton'])   # the file is no city
            self.assertEqual(len(m.places()['cities']), 4)
            self.assertEqual(m.items()['places'][0]['place'], 'Southport')   # Labs: where to go next comes first
            with open(os.path.join(folder, '_places.json'), 'w', encoding='utf-8') as f:
                f.write('{"cities": [')
            with self.assertLogs('beacon.marketmap', 'WARNING'):
                self.assertEqual(len(m.places()['cities']), 4)   # a half-written file leaves the last good one

    def test_two_numbers_are_two_and_one_with_a_slash_stays_one(self):
        self.assertEqual([phones({'phone': x}) for x in ('602/123 456', '602123456/603123456', '+420 1; +420 2', None)],
                         [['602/123 456'], ['602123456', '603123456'], ['+420 1', '+420 2'], []])


if __name__ == '__main__':
    unittest.main()
