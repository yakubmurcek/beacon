"""Site events (hub/site_events.py): the websites' stored events fetched once each, posted as notices, and a failing
source shown and alarmed on the machines page."""
import json
import os
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from urllib.parse import unquote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tasks import ROOT  # the example settings, never the box's own

sys.path.insert(0, os.path.join(ROOT, 'hub'))
import machines
import settings
import site_events
from site_events import SiteEvents
from store import Store

NOW = 1_800_000_000.0
SECTION = settings.load(settings.EXAMPLE)['site_events']['sources']
EXAMPLE = {k.removeprefix('_example_'): v for k, v in SECTION.items() if k.startswith('_example_')}
ENV = {'SITE_BOOKINGS_BLOB_TOKEN': 'blob-tok', 'SITE_KV_TOKEN': 'kv-tok', 'SITE_FEED_TOKEN': 'feed-tok'}
BLOB_HOST = 'https://abc.private.blob.vercel-storage.com/'
FEED_URL = 'https://example.com/api/events?'


def iso(t):
    return datetime.fromtimestamp(t, UTC).isoformat().replace('+00:00', 'Z')


def need(headers, token):
    if headers.get('Authorization') != f'Bearer {token}':
        raise AssertionError(f'the wrong token went out: {headers}')


class FakeWeb:
    """The three kinds of store, answering like the real APIs; records every request with its headers."""

    def __init__(self):
        self.blobs = {}    # pathname -> (uploaded epoch, record)
        self.kv = {}       # key -> record
        self.feed = []     # events
        self.down = False
        self.calls = []

    def __call__(self, url, headers):
        self.calls.append((url, headers))
        if self.down:
            raise site_events.Fail('example.com not answering (URLError)')
        if url.startswith(site_events.BLOB_API):
            need(headers, 'blob-tok')
            blobs = [{'pathname': p, 'url': BLOB_HOST + p, 'uploadedAt': iso(at)} for p, (at, _) in sorted(self.blobs.items())]
            return 200, json.dumps({'hasMore': False, 'blobs': blobs}).encode()
        if url.startswith(BLOB_HOST):
            need(headers, 'blob-tok')
            return 200, json.dumps(self.blobs[url[len(BLOB_HOST):]][1]).encode()
        if '/storage/kv/namespaces/' in url:
            need(headers, 'kv-tok')
            if '/keys?' in url:
                return 200, json.dumps({'success': True, 'result': [{'name': k} for k in sorted(self.kv)],
                                        'result_info': {'cursor': ''}}).encode()
            return 200, json.dumps(self.kv[unquote(url.rsplit('/values/', 1)[1])]).encode()
        if url.startswith(FEED_URL):
            need(headers, 'feed-tok')
            since = url.split('since=', 1)[1]
            return 200, json.dumps({'events': [e for e in self.feed if e['at'] >= unquote(since)]}).encode()
        return 404, b'{}'


class SiteEventsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(os.path.join(self.tmp.name, 'u.db'))
        self.web = FakeWeb()
        self.posted = []
        self.se = self.make()

    def make(self, sources=None):
        return SiteEvents(self.store, self.posted.append, sources or EXAMPLE, self.web, ENV)

    def titles(self):
        return [n['title'] for n in self.posted]

    def test_the_example_settings_are_sources_of_every_kind(self):
        self.assertEqual({s.kind for s in self.se.sources}, set(site_events.KINDS))
        self.assertEqual(site_events.configured(SECTION), {})  # the example's are documentation: no loop on a fresh clone

    def test_a_new_booking_is_one_normal_notice_and_never_again(self):
        self.se.poll(NOW)  # first look: nothing yet
        self.web.blobs['bookings/2027-01-15/a.json'] = (NOW + 30, {
            'name': 'Jana Nováková', 'offer': 'call', 'email': 'jana@example.com', 'phone': '', 'message': 'Hi\nthere'})
        self.se.poll(NOW + 60)
        self.se.poll(NOW + 120)
        self.assertEqual(len(self.posted), 1)
        n = self.posted[0]
        self.assertEqual(n['title'], '📅 Jana Nováková booked: a free call')  # the code in words (labels)
        self.assertEqual(n['body'], 'jana@example.com\nHi there')  # empty phone dropped, the message one line
        self.assertEqual((n['level'], n['source'], n['link']), ('normal', '📅 example.com', 'https://example.com'))
        self.assertEqual(n['key'], 'site:bookings:bookings/2027-01-15/a.json')

    def test_empty_fields_leave_no_stray_separators(self):
        rule = {'title': '📅 {name} booked: {offer}', 'body': '{email} · {phone} · {company}\n{message}'}
        title, body = site_events.render(rule, {'name': 'A', 'offer': '', 'email': 'a@example.com', 'company': 'Acme'})
        self.assertEqual((title, body), ('📅 A booked', 'a@example.com · Acme'))

    def test_a_restart_repeats_nothing(self):
        self.web.kv['signup:abc'] = {'email': 'kid@example.com', 'at': iso(NOW - 60)}
        self.se.poll(NOW)
        self.make().poll(NOW + 600)  # a new hub process on the same database
        self.assertEqual(self.titles(), ['🎮 kid@example.com signed up for the playtest'])

    def test_first_look_keeps_old_history_quiet(self):
        self.web.kv['signup:old'] = {'email': 'old@example.com', 'at': iso(NOW - 3 * 86400)}
        self.web.kv['signup:new'] = {'email': 'new@example.com', 'at': iso(NOW - 3600)}
        self.web.kv['release:guard'] = {'at': iso(NOW)}  # no rule matches: remembered quietly
        self.se.poll(NOW)
        self.assertEqual(self.titles(), ['🎮 new@example.com signed up for the playtest'])
        # Later an old-looking event is still new to us: told (only the very first look is a baseline).
        self.web.kv['signup:late'] = {'email': 'late@example.com', 'at': iso(NOW - 3 * 86400)}
        self.se.poll(NOW + 300)
        self.assertEqual(len(self.posted), 2)

    def test_feed_cursor_moves_and_same_time_events_both_arrive(self):
        a = {'id': 'run:1', 'at': iso(NOW + 10), 'time': '21:40', 'minutes': '3.2', 'outcome': 'finished', 'build': 'b1'}
        b = dict(a, id='run:2', outcome='stopped at step 4')
        self.web.feed = [a]
        self.se.poll(NOW + 20)
        self.web.feed = [a, b]
        self.se.poll(NOW + 90)
        self.assertEqual(self.titles(), ['🎮 Playtest run at 21:40: 3.2 min, finished',
                                         '🎮 Playtest run at 21:40: 3.2 min, stopped at step 4'])
        feed_calls = [u for u, _ in self.web.calls if u.startswith(FEED_URL)]
        self.assertTrue(feed_calls[-1].endswith('since=' + iso(NOW + 10).replace(':', '%3A')))

    def test_kv_is_listed_only_every_five_minutes(self):
        self.se.poll(NOW)
        self.se.poll(NOW + 60)
        self.se.poll(NOW + 120)
        lists = [u for u, _ in self.web.calls if '/keys?' in u]
        self.assertEqual(len(lists), 1)  # Workers Free: 1,000 KV lists a day for the whole account
        self.se.poll(NOW + 300)
        self.assertEqual(len([u for u, _ in self.web.calls if '/keys?' in u]), 2)

    def test_the_token_goes_only_to_the_stores_own_host(self):
        self.se.poll(NOW)
        self.web.calls.clear()
        self.web.blobs['bookings/x.json'] = (NOW, {'name': 'X'})
        real = self.web.__call__

        def listing_with_a_foreign_url(url, headers):
            status, body = real(url, headers)
            if url.startswith(site_events.BLOB_API):
                d = json.loads(body)
                d['blobs'].append({'pathname': 'bookings/y.json', 'url': 'https://evil.example/y', 'uploadedAt': iso(NOW)})
                body = json.dumps(d).encode()
            return status, body
        se = SiteEvents(self.store, self.posted.append, EXAMPLE, listing_with_a_foreign_url, ENV)
        se.poll(NOW + 60)
        self.assertNotIn('https://evil.example/y', [u for u, _ in self.web.calls])

    def test_a_failing_source_is_a_failed_job_and_the_others_go_on(self):
        self.se.poll(NOW)
        self.web.down = True
        self.se.poll(NOW + 60)
        self.se.poll(NOW + 120)
        jobs = {j['name']: j for j in self.se.jobs(NOW + 130)}
        j = jobs['site-events-bookings']
        self.assertEqual((j['status'], j['bad_since'], j['last_run']), ('failed', NOW + 60, NOW))
        self.assertIn('not answering', j['why'])
        self.assertNotIn('tok', j['why'])
        self.assertEqual(self.se.view()['sources'][0]['status'], 'failed')
        self.web.down = False
        self.se.poll(NOW + 180)
        j = {j['name']: j for j in self.se.jobs(NOW + 190)}['site-events-bookings']
        self.assertEqual((j['status'], j['bad_since'], j['last_run'], j['why']), ('ok', None, NOW + 180, None))

    def test_no_token_is_a_failure_that_says_which_env(self):
        se = SiteEvents(self.store, self.posted.append, EXAMPLE, self.web, {})
        se.poll(NOW)
        self.assertIn('SITE_BOOKINGS_BLOB_TOKEN', se.view()['sources'][0]['error'])
        self.assertEqual(self.web.calls, [])

    def test_a_refused_token_and_a_post_that_raises_are_failures_not_crashes(self):
        se = SiteEvents(self.store, self.posted.append, EXAMPLE, lambda u, h: (401, b''), ENV)
        se.poll(NOW)
        self.assertIn('refused', se.view()['sources'][0]['error'])

        def broken(n):
            raise RuntimeError('inbox down')
        self.web.blobs['bookings/z.json'] = (NOW, {'name': 'Z'})
        se = SiteEvents(self.store, broken, {'bookings': EXAMPLE['bookings']}, self.web, ENV)
        se.poll(NOW + 600)
        se.posted = self.posted
        se.post = self.posted.append
        se.poll(NOW + 700)  # not remembered while the post failed: it arrives on the next look
        self.assertEqual(self.titles(), ['📅 Z booked'])

    def test_a_stopped_loop_reads_overdue(self):
        self.se.started = NOW
        self.se.poll(NOW)
        self.assertEqual({j['status'] for j in self.se.jobs(NOW + 30)}, {'ok'})
        stalled = {j['name']: j for j in self.se.jobs(NOW + 3600)}
        self.assertEqual(stalled['site-events-bookings']['status'], 'overdue')
        self.assertEqual(stalled['site-events-bookings']['why'], 'the fetch loop stopped')


class OnTheMachinesPage(unittest.TestCase):
    """The hub's machine lists each source as a job, and one failing 20 min alarms like any of his jobs."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(os.path.join(self.tmp.name, 'u.db'))
        self.web = FakeWeb()
        self.se = SiteEvents(self.store, lambda n: None, {'bookings': EXAMPLE['bookings']}, self.web, ENV)
        self.m = machines.Machines(self.store, alarms=True)
        self.m.tailscale = lambda: {}
        self.m.internal.append(self.se.jobs)
        hub = machines.HUB_MACHINE
        with self.store.connect() as con:
            con.execute('INSERT INTO live(machine, seen_at, sessions) VALUES (?, ?, ?)', (hub, NOW, '[]'))
        self.hub = hub

    def hub_view(self, now):
        with self.store.connect() as con:  # the hub's collector keeps reporting
            con.execute('UPDATE live SET seen_at = ?', (now,))
            con.execute('INSERT OR REPLACE INTO hosts(machine, seen_at, data) VALUES (?, ?, ?)',
                        (self.hub, now, json.dumps({'jobs': [], 'jobs_at': now})))
        return next(m for m in self.m.view(now)['machines'] if m['machine'] == self.hub)

    def test_listed_alarmed_after_grace_and_fixed(self):
        self.se.poll(NOW)
        m = self.hub_view(NOW + 10)
        self.assertEqual([(j['name'], j['status']) for j in m['jobs']], [('site-events-bookings', 'ok')])
        self.web.down = True
        sent = []

        def send(text, key, quiet=False):
            sent.append((text, key))
            return True
        self.hub_view(NOW + 20)
        self.m.tick(NOW + 20, send)  # the first pass: a baseline
        for t in range(60, 1500, 60):
            self.se.poll(NOW + t)
        self.hub_view(NOW + 600)
        self.m.tick(NOW + 600, send)
        self.assertEqual(sent, [])  # failing 9 min: still a blip
        self.hub_view(NOW + 1400)
        self.m.tick(NOW + 1400, send)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][1], f'job:{self.hub}:site-events-bookings')
        self.assertIn('site-events-bookings keeps failing', sent[0][0])
        self.web.down = False
        self.se.poll(NOW + 1500)
        self.hub_view(NOW + 1510)
        self.m.tick(NOW + 1510, send)
        self.assertTrue(sent[-1][0].startswith('🟢 fixed: '), sent)


if __name__ == '__main__':
    unittest.main()
