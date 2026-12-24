"""The TV wall's X feed: which rows become posts, how the queries pack, what the judge keeps, how the hub stores it.

Accounts and posts are made up; the row shape is the Apify actor's documented sample."""
import importlib
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('BEACON_CONFIG', os.path.join(ROOT, 'config.example.json'))
sys.path.insert(0, os.path.join(ROOT, 'hub'))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
xf = importlib.import_module('x_feed')
XFeed = importlib.import_module('xfeed').XFeed
Store = importlib.import_module('store').Store

NOW = 1_764_590_000.0  # 2025-12-01 11:53 UTC, a fixed clock in the past
ALLOWED = {'example_builder', 'example_model_lab'}


def row(i, handle='example_builder', text='Shipped my app, $1k MRR in 3 weeks', hours_ago=1.0, **extra):
    created = time.strftime('%a %b %d %H:%M:%S +0000 %Y', time.gmtime(NOW - hours_ago * 3600))
    return {'type': 'tweet', 'id': str(i), 'url': f'https://x.com/{handle}/status/{i}', 'text': text,
            'createdAt': created, 'likeCount': 5, 'isRetweet': False,
            'author': {'userName': handle, 'name': handle.title(),
                       'profilePicture': 'https://pbs.twimg.com/profile_images/1/a_normal.jpg'}, **extra}


def keep_all(topic):
    def ask(prompt):
        import re
        ids = re.findall(r'"id": "(\d+)"', prompt)
        return {'keep': [{'id': i, 'topic': topic} for i in ids]}
    return ask


class Queries(unittest.TestCase):
    def test_accounts_pack_into_short_searches(self):
        handles = [f'account_{i:03d}' for i in range(60)] + ['@with_at', 'bad handle!', '']
        qs = xf.queries(handles)
        self.assertGreater(len(qs), 1)
        self.assertTrue(all(len(q) <= xf.QUERY_CHARS for q in qs))
        joined = ' '.join(qs)
        self.assertIn('from:with_at', joined)
        self.assertNotIn('bad', joined)
        self.assertEqual(joined.count('from:'), 61)
        self.assertTrue(all(q.endswith('-filter:replies') for q in qs))


class Rows(unittest.TestCase):
    def test_a_row_becomes_a_wall_post(self):
        p = xf.post_of(row(1, extendedEntities={'media': [
            {'type': 'photo', 'media_url_https': 'https://pbs.twimg.com/media/abc.jpg'}]}), ALLOWED)
        self.assertIsNotNone(p)
        self.assertEqual(p['handle'], 'example_builder')
        self.assertEqual(p['photo'], 'https://pbs.twimg.com/media/abc.jpg')
        self.assertTrue(p['avatar'].endswith('a_bigger.jpg'))
        self.assertAlmostEqual(p['at'], NOW - 3600, delta=1)

    def test_counts_badge_and_video_stills(self):
        p = xf.post_of(row(1, replyCount=4, retweetCount=12, viewCount='9000', extendedEntities={'media': [
            {'type': 'video', 'media_url_https': 'https://pbs.twimg.com/ext_tw_video_thumb/1/pu/img/v.jpg'}]},
            author={'userName': 'example_builder', 'name': 'B', 'isBlueVerified': True}), ALLOWED)
        self.assertEqual((p['replies'], p['reposts'], p['likes'], p['views']), (4, 12, 5, 9000))
        self.assertTrue(p['verified'])
        self.assertTrue(p['video'])
        self.assertTrue(p['photo'].endswith('v.jpg'))
        plain = xf.post_of(row(2), ALLOWED)
        self.assertEqual((plain['photo'], plain['video'], plain['verified']), (None, False, False))
        self.assertEqual((plain['replies'], plain['views']), (None, None), 'unknown is not zero')
        self.assertIsNone(xf.post_of(row(3, viewCount='lots'), ALLOWED)['views'])

    def test_mock_rows_retweets_and_strangers_are_skipped(self):
        self.assertIsNone(xf.post_of({**row(1), 'type': 'mock_tweet'}, ALLOWED))
        self.assertIsNone(xf.post_of(row(2, isRetweet=True), ALLOWED))
        self.assertIsNone(xf.post_of(row(3, handle='someone_else'), ALLOWED))
        self.assertIsNone(xf.post_of({**row(4), 'createdAt': 'yesterday'}, ALLOWED))


class Step(unittest.TestCase):
    def test_judged_posts_join_the_wall_newest_first(self):
        state = xf.step({}, [row(1, hours_ago=3), row(2, hours_ago=1)], ALLOWED, NOW, keep_all('business'))
        self.assertEqual([p['id'] for p in state['posts']], ['2', '1'])
        self.assertEqual({p['topic'] for p in state['posts']}, {'business'})
        self.assertEqual(state['pending'], [])

    def test_dropped_posts_stay_off_and_are_not_judged_again(self):
        calls = []

        def drop(prompt):
            calls.append(prompt)
            return {'keep': []}
        state = xf.step({}, [row(1, text='Great race today 🏎️')], ALLOWED, NOW, drop)
        self.assertEqual(state['posts'], [])
        xf.step(state, [row(1, text='Great race today 🏎️')], ALLOWED, NOW, drop)
        self.assertEqual(len(calls), 1)

    def test_a_failed_judge_keeps_the_posts_for_next_run(self):
        state = xf.step({}, [row(1)], ALLOWED, NOW, lambda prompt: None)
        self.assertEqual([p['id'] for p in state['pending']], ['1'])
        self.assertTrue(state['error'])
        state = xf.step(state, [], ALLOWED, NOW, keep_all('ai'))
        self.assertEqual([p['id'] for p in state['posts']], ['1'])
        self.assertIsNone(state['error'])

    def test_an_unknown_topic_counts_as_dropped(self):
        state = xf.step({}, [row(1)], ALLOWED, NOW, lambda prompt: {'keep': [{'id': '1', 'topic': 'sports'}]})
        self.assertEqual(state['posts'], [])

    def test_old_posts_leave_and_the_list_is_capped(self):
        rows = [row(i, hours_ago=i * 0.5) for i in range(1, 120)]
        state = xf.step({}, rows, ALLOWED, NOW, keep_all('ai'))
        self.assertEqual(len(state['posts']), xf.MAX_POSTS)
        self.assertTrue(all(NOW - p['at'] <= xf.MAX_AGE_H * 3600 for p in state['posts']))


class Recovery(unittest.TestCase):
    def test_a_big_backlog_is_judged_in_chunks_and_capped(self):
        sizes = []

        def ask(prompt):
            sizes.append(prompt.count('"who": '))
            return keep_all('ai')(prompt)
        rows = [row(i, hours_ago=i * 0.05) for i in range(1, 300)]
        state = xf.step({}, rows, ALLOWED, NOW, ask)
        self.assertTrue(all(n <= xf.CHUNK for n in sizes))
        self.assertEqual(sum(sizes), xf.MAX_PENDING)
        self.assertEqual(state['judge_fails'], 0)

    def test_one_failing_chunk_does_not_block_the_others(self):
        calls = []

        def ask(prompt):
            calls.append(prompt)
            return None if len(calls) == 1 else keep_all('business')(prompt)
        rows = [row(i, hours_ago=i * 0.05) for i in range(1, 61)]
        state = xf.step({}, rows, ALLOWED, NOW, ask)
        self.assertEqual(len(state['pending']), xf.CHUNK)
        self.assertEqual(len(state['posts']), 60 - xf.CHUNK)
        self.assertEqual(state['judge_fails'], 1)

    def test_failing_runs_in_a_row_are_counted(self):
        state = {}
        for _ in range(3):
            state = xf.step(state, [row(1)], ALLOWED, NOW, lambda prompt: None)
        self.assertEqual(state['judge_fails'], 3)
        state = xf.step(state, [], ALLOWED, NOW, keep_all('ai'))
        self.assertEqual(state['judge_fails'], 0)

    def test_odd_like_counts_and_long_text(self):
        p = xf.post_of(row(1, likeCount='1.2K', text='x' * 5000), ALLOWED)
        self.assertIsNotNone(p)
        self.assertEqual(p['likes'], 0)
        self.assertEqual(len(p['text']), xf.MAX_TEXT)


class Credit(unittest.TestCase):
    def fails(self, status, text):
        with mock.patch.object(xf, 'request', side_effect=xf.HttpError(status, text)):
            xf.run_actor(['q'], 't', 0.01)

    def test_only_payment_errors_wait_for_credit(self):
        with self.assertRaises(xf.NoCredit):
            self.fails(402, '{}')
        with self.assertRaises(xf.NoCredit):
            self.fails(403, '{"error": {"type": "not-enough-usage-to-run-paid-actor", "message": "x"}}')
        for status, text in [(429, '{"error": {"type": "rate-limit-exceeded"}}'), (400, 'maxItems exceeds'),
                             (403, '{"error": {"type": "insufficient-permissions"}}')]:
            with self.assertRaises(RuntimeError):
                self.fails(status, text)


class FailedRun(unittest.TestCase):
    ANSWER = '{"error": {"type": "run-failed", "message": "Actor run did not succeed (run ID: abc123, status: FAILED)"}}'

    def test_the_reason_is_what_the_run_said(self):
        said = json.dumps({'data': {'statusMessage': 'Discontinued (410 Gone).'}}).encode()
        with mock.patch.object(xf, 'request', side_effect=[xf.HttpError(400, self.ANSWER), said]) as req, \
                self.assertRaisesRegex(xf.RunFailed, r'^Discontinued \(410 Gone\)\.$'):
            xf.run_actor(['q'], 't', 0.01)
        self.assertTrue(req.call_args.args[0].endswith('/abc123'))
        self.assertIsNone(req.call_args.args[1])  # a read, never a new run

    def test_the_wall_hears_it_and_the_job_still_fails(self):
        sent = []
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(xf, 'STATE', os.path.join(d, 'state.json')), \
                mock.patch.object(xf, 'settings', return_value={'handles': ['a']}), \
                mock.patch.object(xf, 'secret', return_value='t'), \
                mock.patch.object(xf, 'run_actor', side_effect=xf.RunFailed('Discontinued')), \
                mock.patch.object(xf, 'request', side_effect=lambda url, body, *_: sent.append(json.loads(body)) or b''), \
                self.assertRaisesRegex(SystemExit, 'no new posts: Discontinued'):
            xf.main([])
        self.assertEqual([b['status'] for b in sent], ['no new posts: Discontinued'])


class Hub(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.feed = XFeed(Store(os.path.join(self.tmp.name, 'db.sqlite')))

    def tearDown(self):
        self.tmp.cleanup()

    def test_empty_until_the_job_posts(self):
        self.assertEqual(self.feed.view()['posts'], [])
        self.assertEqual(self.feed.view()['status'], 'never run')

    def test_stores_the_snapshot_and_lists_it_for_labs(self):
        post = {**xf.post_of(row(1), ALLOWED), 'topic': 'business'}
        self.assertEqual(self.feed.save({'at': NOW, 'status': 'ok', 'posts': [post]}), {'ok': True, 'posts': 1})
        self.assertEqual(self.feed.view()['posts'][0]['id'], '1')
        items = self.feed.items()
        self.assertEqual(items['count'], 1)
        self.assertIn('@example_builder', items['items'][0]['sub'])

    def test_rejects_a_body_without_posts(self):
        with self.assertRaises(ValueError):
            self.feed.save({'games': []})
        with self.assertRaises(ValueError):
            self.feed.save({'posts': [], 'at': [1]})

    def test_drops_entries_that_are_not_posts(self):
        self.assertEqual(self.feed.save({'posts': ['x', 3, {'id': '1', 'text': 'hi'}]})['posts'], 1)
        self.assertEqual(self.feed.items()['count'], 1)


if __name__ == '__main__':
    unittest.main()
