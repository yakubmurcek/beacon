"""The TV wall's X feed: which rows become posts, how the queries pack, what the judge keeps, how the hub stores it.

Accounts and posts are made up; the row shape is the Apify actor's documented sample."""
import importlib
import os
import sys
import tempfile
import time
import unittest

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


if __name__ == '__main__':
    unittest.main()
