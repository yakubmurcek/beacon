"""The job-market archive (jobsearch/market.py, data.keep_raw): a day is kept whole or not at all, nothing twice."""

import gzip
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')  # the example settings, never the box's own
sys.path.insert(0, os.path.join(ROOT, 'jobsearch'))
import data  # noqa: E402
import market  # noqa: E402


class Answer(io.BytesIO):
    def __init__(self, body):
        super().__init__(body)
        self.headers = {'Last-Modified': 'Fri, 25 Dec 2026 12:00:00 GMT'}


def packed(n):
    return gzip.compress(json.dumps({'polozky': [{'id': i} for i in range(n)]}).encode())


class Market(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = tmp.name
        self.site = {
            market.FULL: packed(market.MIN_ROWS),
            market.PAY: json.dumps({'polozky': [1]}).encode(),
            market.CHANGES: b'<a href="volna-mista-prirustek-2026-12-24.json.gz"></a> prirustek-2026-12-24.jsonld.gz',
            market.CHANGES + 'volna-mista-prirustek-2026-12-24.json.gz': packed(0),
        }
        self.asked = []
        for p in (
            mock.patch.object(market, 'request', self.request),
            mock.patch.object(market, 'PAUSE', 0),
            mock.patch.object(market, 'WAITS', ()),
            mock.patch.object(data, 'MIN_FREE', 0),
            mock.patch.object(sys, 'argv', ['market.py']),
            mock.patch.dict(os.environ, {'JOB_MARKET_DATA': self.base}),
            mock.patch('sys.stdout', io.StringIO()),
            mock.patch('sys.stderr', io.StringIO()),
        ):
            p.start()
            self.addCleanup(p.stop)

    def request(self, url, method='GET'):
        if method == 'GET':
            self.asked.append(url)
        return Answer(self.site[url])

    def files(self):
        return sorted(f for _, _, fs in os.walk(os.path.join(self.base, 'raw')) for f in fs)

    def test_keeps_each_day_once(self):
        self.assertEqual(market.main(), 0)
        self.assertEqual(
            self.files(),
            ['rscp-2026-12-25.json', 'volna-mista-2026-12-25.json.gz', 'volna-mista-prirustek-2026-12-24.json.gz'],
        )
        self.asked.clear()
        self.assertEqual(market.main(), 0)
        self.assertEqual(self.asked, [market.CHANGES])  # the list only: nothing is downloaded twice

    def test_a_cut_off_or_empty_file_fails_and_is_not_kept(self):
        for bad in (packed(market.MIN_ROWS)[:-20], packed(3)):
            self.site[market.FULL] = bad
            self.assertEqual(market.main(), 1)
            self.assertFalse([f for f in self.files() if f.startswith('volna-mista-2026') or '.part' in f])

    def test_one_broken_source_does_not_stop_the_others(self):
        self.site[market.CHANGES] = b'<html>moved</html>'
        self.assertEqual(market.main(), 1)
        self.assertIn('volna-mista-2026-12-25.json.gz', self.files())

    def test_a_short_outage_does_not_lose_the_day(self):
        failed = []

        def flaky(url, method='GET'):
            if url not in failed:
                failed.append(url)
                raise OSError('network is down')
            return self.request(url, method)

        with mock.patch.object(market, 'request', flaky), mock.patch.object(market, 'WAITS', (0, 0)):
            self.assertEqual(market.main(), 0)
        self.assertEqual(len(self.files()), 3)

    def test_a_nearly_full_disk_stops_the_run(self):
        with mock.patch.object(data, 'MIN_FREE', 1 << 62):
            self.assertEqual(market.main(), 1)
        self.assertEqual(self.files(), [])

    def test_never_writes_into_the_code_repo(self):
        with mock.patch.dict(os.environ, {'JOB_MARKET_DATA': os.path.join(ROOT, 'x')}), self.assertRaises(SystemExit):
            market.main()


class KeepRaw(unittest.TestCase):
    def test_appends_the_answer_as_it_came(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.dict(os.environ, {'JOB_MARKET_DATA': tmp}),
            mock.patch.object(data, 'MIN_FREE', 0),
        ):
            data.keep_raw('scout', 'https://a.example', 'plat 90 000 Kč', {'query': 'python'})
            data.keep_raw('scout', 'https://b.example', '<html>')
            boards = os.path.join(tmp, 'raw', 'boards')
            with gzip.open(os.path.join(boards, os.listdir(boards)[0]), 'rt', encoding='utf8') as f:
                lines = [json.loads(x) for x in f]
        self.assertEqual([(x['job'], x['answer']) for x in lines], [('scout', 'plat 90 000 Kč'), ('scout', '<html>')])
        self.assertEqual(lines[0]['asked'], {'query': 'python'})

    def test_off_without_a_folder_and_never_raises(self):
        with mock.patch.dict(os.environ, {'JOB_MARKET_DATA': ''}), mock.patch.object(data.os, 'makedirs') as made:
            data.keep_raw('scout', 'u', 'a')
        made.assert_not_called()
        with (
            tempfile.NamedTemporaryFile() as f,
            mock.patch.dict(os.environ, {'JOB_MARKET_DATA': f.name}),
            mock.patch('sys.stderr', io.StringIO()),
        ):
            data.keep_raw('scout', 'u', 'a')  # a file where the folder should be


if __name__ == '__main__':
    unittest.main()
