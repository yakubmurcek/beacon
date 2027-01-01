"""What more than a website to sell a firm (hub/sitetools.py): who is offered a tool, who is not, and what the page may trust."""
import importlib
import json
import os
import sys
import tempfile
import unittest

from tests import market_fixture as fixture

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'hub'))
os.environ.setdefault('BEACON_CONFIG', os.path.join(ROOT, 'config.example.json'))
sitetools, marketmap = importlib.import_module('sitetools'), importlib.import_module('marketmap')
COLS, MarketMap, brief = marketmap.COLS, marketmap.MarketMap, marketmap.brief

TRADE = {'tool': 'calculator'}
FIRM = {'segment': 'premium', 'state': 'works'}
NONE = {'pages': 3, 'has': [], 'asks': ''}


class OfferTest(unittest.TestCase):
    def test_a_good_site_without_a_tool_is_offered_one(self):
        self.assertEqual(sitetools.offer(FIRM, NONE, TRADE), 'calculator')

    def test_who_is_never_offered_one(self):
        own, away, tour = ({'kind': k, 'away': a} for k, a in (('calculator', False), ('calculator', True), ('tour', False)))
        for why, firm, site, trade in (
            ('its trade wants none', FIRM, NONE, {}),
            ('its site was never read', FIRM, {}, TRADE),
            ('no page of it was saved', FIRM, {**NONE, 'pages': 0}, TRADE),
            ('it has one', FIRM, {**NONE, 'has': [own]}, TRADE),
            ('it links to one elsewhere', FIRM, {**NONE, 'has': [away]}, TRADE),
            ('it can not pay', {**FIRM, 'segment': 'small'}, NONE, TRADE),
            ('its site is down', {**FIRM, 'state': 'dead'}, NONE, TRADE),
            ('somebody broke in', {**FIRM, 'state': 'hacked'}, NONE, TRADE),
            ('it takes nobody', {**FIRM, 'wants': 'no'}, NONE, TRADE),
        ):
            with self.subTest(why):
                self.assertEqual(sitetools.offer(firm, site, trade), '')
        self.assertEqual(sitetools.offer(FIRM, {**NONE, 'has': [tour]}, TRADE), 'calculator')  # a tour counts no prices

    def test_a_trade_that_needs_a_job_is_offered_only_to_firms_that_do_it(self):
        homes = {**TRADE, 'needs': ['homes', 'floors_doors']}
        for does, offered in ((['homes'], 'calculator'), (['rings', 'floors_doors'], 'calculator'), (['rings'], ''), ([], '')):
            with self.subTest(does=does):
                self.assertEqual(sitetools.offer(FIRM, {**NONE, 'does': does}, homes), offered)
        self.assertEqual(sitetools.offer(FIRM, NONE, homes), '')  # a count made before the jobs were read

    def test_the_count_is_of_sites_that_were_read(self):
        firms = [{**FIRM, 'niche': 'roof', 'host': h} for h in ('a', 'b', 'c', 'd', 'unread')]
        seen = {'a': NONE, 'b': {**NONE, 'asks': 'write to us'}, 'c': {**NONE, 'has': [{'kind': 'calculator', 'away': False}]},
                'd': {**NONE, 'has': [{'kind': 'calculator', 'away': True}]}}
        self.assertEqual(sitetools.tally(firms, seen, {'roof': TRADE}), {'roof': {'read': 4, 'have': 1, 'open': 2, 'asks': 1}})


class FileTest(unittest.TestCase):
    def test_only_known_kinds_worth_it_and_web_links_reach_the_page(self):
        t = sitetools.clean(fixture.TOOLS_TO_SELL)
        self.assertEqual((list(t['kinds']), list(t['trades'])), (['calculator', 'configurator'], ['roof', 'jewel']))
        self.assertEqual((t['kinds']['calculator']['proof_url'], t['trades']['jewel']['second']), ('', None))
        self.assertEqual([e['firm'] for e in t['trades']['roof']['examples']], ['Made-up Roofs'])
        self.assertEqual(([v['icon'] for v in t['verdict']], [p['group'] for p in t['products']]), (['calculator'], ['Cakes']))

    def test_a_broken_file_is_an_empty_one(self):
        for doc in (None, [], 'x', {'kinds': [], 'trades': 3, 'products': {}, 'ours': 'x'}):
            with self.subTest(doc=doc):
                t = sitetools.clean(doc)
                self.assertEqual((t['kinds'], t['trades'], t['products'], t['ours']), ({}, {}, [], None))
        self.assertEqual(sitetools.seen({'a': None, 'b': {'has': 'x'}}), {'b': {'pages': 0, 'asks': '', 'does': [], 'has': []}})


class MarketTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.doc = fixture.market(600)
        self.folder = fixture.write(self.dir.name, self.doc)
        self.m = MarketMap(self.dir.name)
        rows = [dict(zip(COLS, r, strict=False)) for r in self.m.view()['firms']]
        self.offered = [r for r in rows if r.get('offer')]

    def test_the_rows_the_counts_and_labs_agree(self):
        counts = self.m.view()['tools']['counts']
        self.assertEqual({r['niche'] for r in self.offered}, {'roof', 'jewel'})
        self.assertEqual(sum(c['open'] for c in counts.values()), len(self.offered))
        self.assertEqual(sum(c['asks'] for c in counts.values()), sum(bool(r.get('asks')) for r in self.offered))
        self.assertEqual({x['trade']: x['firms_to_offer'] for x in self.m.items()['tools']},
                         {k: c['open'] for k, c in counts.items()})

    def test_the_firm_says_what_to_offer_and_what_was_seen(self):
        got = self.m.firm(self.offered[0]['id'])['tool']
        self.assertEqual((got['offer'], got['pages']), (self.offered[0]['offer'], 4))
        owner = next(f for i, f in enumerate(self.doc['firms']) if i % 5 == 0 and f['host'])
        self.assertEqual([x['kind'] for x in self.m.firm(owner['id'])['tool']['has']], ['calculator'])

    def test_the_letter_offers_it_and_never_promises(self):
        roof = next(r for r in self.offered if r['niche'] == 'roof')
        firm = next(f for f in self.doc['firms'] if f['id'] == roof['id'])
        text = brief(firm, {'label': 'Roofers'}, 'Exampleton', [], self.m.pitch(firm, ''))
        for part in ('Price calculator. Quotes eat the evenings.', 'look again before saying so', 'Never promise more enquiries',
                     'Made-up Roofs, https://example.com/calc', 'offer it on top of the site they have'):
            self.assertIn(part, text)
        self.assertNotIn('A tool to offer', brief(firm, {}, 'Exampleton', [], []))

    def test_a_working_tool_has_its_picture_and_nothing_else_is_served(self):
        self.assertFalse(self.m.view()['tools']['trades']['roof']['shot'])
        with open(os.path.join(self.folder, 'shots', 'tool-roof.jpg'), 'wb') as f:
            f.write(b'\xff\xd8picture')
        self.assertTrue(self.m.view()['tools']['trades']['roof']['shot'])
        self.assertEqual(self.m.shot('roof', 'tool')[1], b'\xff\xd8picture')
        with open(os.path.join(self.folder, 'shots', 'other.jpg'), 'wb') as f:
            f.write(b'\xff\xd8other')
        for bad in ('jewel', '../../exampleton', 'roof.jpg/../x', 'x/other'):
            with self.subTest(bad), self.assertRaises(LookupError):
                self.m.shot(bad, 'tool')
        with self.assertRaises(LookupError):
            self.m.shot('roof', 'tool', 'nowhere')

    def test_without_the_files_the_page_is_as_it_was(self):
        for name in ('_tools.json', 'exampleton.tools.json'):
            os.remove(os.path.join(self.folder, name))
        m = MarketMap(self.dir.name)
        self.assertEqual((m.view()['tools'], m.items()['tools']), (None, []))
        self.assertFalse(any(dict(zip(COLS, r, strict=False)).get('offer') for r in m.view()['firms']))

    def test_the_files_are_no_cities(self):
        self.assertEqual([c['slug'] for c in self.m.view()['cities']], ['exampleton'])
        self.assertTrue(json.dumps(self.m.view()))


if __name__ == '__main__':
    unittest.main()
