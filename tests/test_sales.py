"""The weekly sales scoreboard (hub/sales.py): weeks, "not read", the Friday notice, its Labs view, the reply count."""
import datetime
import importlib
import importlib.util
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')  # the example settings, never the box's own
sys.path.insert(0, os.path.join(ROOT, 'hub'))
notify = importlib.import_module('notify')
Labs = importlib.import_module('labs').Labs
Rank = importlib.import_module('rank').Rank
Sales = importlib.import_module('sales').Sales
Store = importlib.import_module('store').Store

THU = datetime.date(2026, 12, 10)  # a Thursday; its week starts Monday 7 Dec


class SalesTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = Store(os.path.join(self.dir, 'u.db'), 'Europe/Prague')
        self.rank = Rank(self.store)
        self.sales = Sales(self.store)

    def feed(self, days, sources=None):
        ok = {'ok': True, 'through': THU.isoformat()}
        self.rank.ingest({'days': days, 'sources': sources or {'mail': ok, 'replies': ok, 'calls': ok, 'bank': ok}})

    def test_weeks_add_up_local_monday_to_sunday(self):
        self.feed({'2026-12-07': {'emails_sent': 2, 'replies': 1}, '2026-12-10': {'emails_sent': 3, 'calls': 1},
                   '2026-12-06': {'emails_sent': 4, 'bank_in': 1500}, '2026-11-30': {'emails_sent': 1}})
        w = self.sales.weeks(THU)
        self.assertEqual(len(w['sent']['points']), 9)
        self.assertEqual(w['sent']['points'][-1], {'label': 'Now', 'from': '2026-12-07', 'value': 5})
        self.assertEqual(w['sent']['prev'], 5)  # Sunday 6 Dec belongs to the week before
        self.assertEqual(w['sent']['points'][-2]['label'], '30/11')
        self.assertEqual(w['replies']['now'], 1)
        self.assertEqual(w['calls']['now'], 1)
        self.assertEqual(w['money']['prev'], 1500)

    def test_a_week_never_read_is_none_not_zero(self):
        self.feed({'2026-12-08': {'emails_sent': 0}})
        w = self.sales.weeks(THU)
        self.assertEqual(w['sent']['now'], 0)        # read, and nothing sent
        self.assertIsNone(w['sent']['prev'])          # no row at all: not read
        self.assertIsNone(w['money']['now'])

    def test_a_failed_source_says_so(self):
        self.feed({'2026-12-08': {'calls': 2}}, {'calls': {'ok': True}, 'bank': {'ok': False, 'why': 'no budget db'}})
        s = self.sales.series('money', THU)
        self.assertIn('not read', s['span'])
        self.assertIn('no budget db', s['span'])
        self.assertIn('never read', self.sales.series('replies', THU)['span'])
        self.assertEqual(self.sales.series('calls', THU)['total'], 2)

    def test_bank_statements_that_stop_early_are_not_a_zero(self):
        self.feed({'2026-09-01': {'bank_in': 100}}, {'bank': {'ok': True, 'through': '2026-09-02'}})
        s = self.sales.series('money', THU)
        self.assertIsNone(s['total'])
        self.assertIn('read up to 2026-09-02', s['span'])

    def test_no_rank_tables_yet(self):
        bare = Store(os.path.join(self.dir, 'bare.db'), 'Europe/Prague')
        self.assertIsNone(Sales(bare).weeks(THU)['sent']['now'])

    def at(self, y, mo, d, h):
        return datetime.datetime(y, mo, d, h, tzinfo=self.store.tz).timestamp()

    def test_friday_notice_from_the_afternoon_to_sunday(self):
        self.feed({'2026-12-07': {'emails_sent': 12, 'replies': 2, 'calls': 1}, '2026-12-01': {'emails_sent': 3}})
        self.assertIsNone(self.sales.friday_notice(self.at(2026, 12, 10, 18)))  # Thursday
        self.assertIsNone(self.sales.friday_notice(self.at(2026, 12, 11, 9)))   # Friday morning
        n = self.sales.friday_notice(self.at(2026, 12, 11, 16))
        self.assertEqual(n['key'], 'sales-week:2026-12-07')
        self.assertEqual(n['level'], 'normal')
        self.assertIn('12 sent', n['title'])
        self.assertIn('2 replies', n['title'])
        self.assertIn('Kč not read', n['title'])
        self.assertIn('Last week: 3 sent', n['body'])
        self.assertTrue(n['link'].startswith('/labs?q='))
        self.assertEqual(self.sales.friday_notice(self.at(2026, 12, 13, 21))['key'], 'sales-week:2026-12-07')  # Sunday
        self.assertIsNone(self.sales.friday_notice(self.at(2026, 12, 14, 9)))  # Monday

    def test_friday_notice_posts_once_a_week(self):
        notices = notify.Notify(self.store, None, 'Europe/Prague')
        now = self.at(2026, 12, 11, 16)
        n = self.sales.friday_notice(now)
        first = notices.post(n, now=now)
        self.assertFalse(first.get('repeat'))
        self.assertIsNone(self.sales.friday_notice(now + 3600))  # the next hourly ingest posts nothing
        self.assertTrue(notices.post(n, now=now + 60).get('repeat'))  # two ingests racing: notify keeps one
        self.assertIsNotNone(self.sales.friday_notice(now + 7 * 86400))  # next Friday: a new week

    def test_labs_seeds_the_view_and_fills_it_live(self):
        self.feed({'2026-12-08': {'emails_sent': 4}})
        labs = Labs(self.store)
        v = labs.view('sales-scoreboard')
        self.assertEqual(v['title'], 'Sales scoreboard')
        self.assertEqual(labs.match('Weekly sales scoreboard')['key'], 'sales-scoreboard')
        cards = labs.resolve(v['cards'])
        self.assertEqual(len(cards), 8)
        self.assertTrue(all(c['data'] and c['data']['kind'] == 'series' for c in cards))
        Labs(self.store)  # a restart never resets a view the model since reworked
        with self.store.connect() as con:
            con.execute("UPDATE labs_views SET title = 'Mine' WHERE key = 'sales-scoreboard'")
        Labs(self.store)
        self.assertEqual(labs.view('sales-scoreboard')['title'], 'Mine')
        self.assertIn('sales_sent_weeks', labs.digest())


class RepliesTest(unittest.TestCase):
    """collector/rank.py count_replies on a stand-in IMAP connection."""

    def setUp(self):
        # by path: the hub's own rank module already holds the name
        path = os.path.join(ROOT, 'collector', 'rank.py')
        spec = importlib.util.spec_from_file_location('collector_rank', path)
        self.c = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.c)

    def test_counts_one_reply_per_sender_a_day(self):
        sent = [b'Message-ID: <a1@me>\r\n', b'Message-ID: <a2@me>\r\n']
        inbox = [
            ('25-Nov-2026 10:00:00 +0100', 'From: HR <hr@firm.cz>\r\nIn-Reply-To: <a1@me>\r\n'),
            ('25-Nov-2026 15:00:00 +0100', 'From: HR <hr@firm.cz>\r\nReferences: <a1@me> <x@firm>\r\n'),  # same day
            ('26-Nov-2026 09:00:00 +0100', 'From: Boss <boss@other.cz>\r\nReferences: <zz@x> <a2@me>\r\n'),
            ('26-Nov-2026 09:30:00 +0100', 'From: News <news@shop.cz>\r\n'),  # not a reply
            ('26-Nov-2026 10:00:00 +0100', f'From: {self.c.ICLOUD_USER}\r\nIn-Reply-To: <a2@me>\r\n'),  # his own copy
            ('27-Nov-2026 08:00:00 +0100', 'From: away@firm.cz\r\nIn-Reply-To: <a1@me>\r\nAuto-Submitted: auto-replied\r\n'),
        ]

        class Fake:
            box = 'sent'

            def select(self, name, readonly=False):
                self.box = 'inbox'
                return 'OK', [b'1']

            def search(self, *a):
                n = len(sent if self.box == 'sent' else inbox)
                return 'OK', [' '.join(str(i + 1) for i in range(n)).encode()]

            def fetch(self, ids, what):
                if self.box == 'sent':
                    return 'OK', [(b'1 (BODY[HEADER.FIELDS (MESSAGE-ID)] {30}', h) for h in sent]
                rows = []
                for i, (d, h) in enumerate(inbox):
                    if i % 2:  # the date after the literal, as some servers order it
                        rows += [(b'1 (BODY[...] {9}', h.encode()), f' INTERNALDATE "{d}")'.encode()]
                    else:
                        rows += [(f'1 (INTERNALDATE "{d}" BODY[...] {{9}}'.encode(), h.encode()), b')']
                return 'OK', rows
        days = {}
        self.c.count_replies(Fake(), days)
        self.assertEqual(days, {'2026-11-25': {'replies': 1}, '2026-11-26': {'replies': 1}})


if __name__ == '__main__':
    unittest.main()
