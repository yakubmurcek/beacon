"""Pages, files and short links: what serve_static answers for each kind of path, pinned before it was split up."""
import gzip
import http.client
import json
import os
import unittest

from test_tasks import ROOT, LiveHub

HEADERS = ('Location', 'Content-Type', 'Cache-Control', 'Content-Encoding', 'Vary')
# (path, request headers) -> (status, the headers above that it sets, whether it sends an ETag)
CASES = [
    ('/questions', {}, (301, {'Location': '/decisions'}, False)),
    ('/outcomes', {}, (302, {'Location': '/team'}, False)),
    ('/talk', {}, (302, {'Location': '/labs?talk'}, False)),
    ('/system', {}, (302, {'Location': '/usage'}, False)),
    ('/home', {}, (302, {'Location': '/power'}, False)),
    ('/decisions/', {}, (302, {'Location': '/decisions'}, False)),
    ('/machines/?a=1', {}, (302, {'Location': '/machines?a=1'}, False)),
    ('/cli/tasks', {}, (200, {'Content-Type': 'text/x-python; charset=utf-8', 'Cache-Control': 'no-cache'}, False)),
    ('/cli/tasks/', {}, (200, {'Content-Type': 'text/x-python; charset=utf-8', 'Cache-Control': 'no-cache'}, False)),
    ('/cli/config.example.json', {}, (200, {'Content-Type': 'application/json', 'Cache-Control': 'no-cache'}, False)),
    ('/config.js', {}, (200, {'Content-Type': 'application/javascript; charset=utf-8', 'Cache-Control': 'no-cache'}, False)),
    ('/', {}, (200, {'Content-Type': 'text/html', 'Cache-Control': 'no-cache', 'Vary': 'Accept-Encoding'}, True)),
    ('/', {'Host': 'beacon'}, (200, {'Content-Type': 'text/html', 'Cache-Control': 'no-cache', 'Vary': 'Accept-Encoding'}, True)),
    ('/new', {'Host': 'beacon.example.ts.net'}, (200, {'Content-Type': 'text/html', 'Cache-Control': 'no-cache',
                                                       'Vary': 'Accept-Encoding'}, True)),
    ('/new', {}, (404, {'Content-Type': 'text/html;charset=utf-8'}, False)),
    ('/decisions', {'Accept-Encoding': 'gzip'}, (200, {'Content-Type': 'text/html', 'Cache-Control': 'no-cache',
                                                       'Content-Encoding': 'gzip', 'Vary': 'Accept-Encoding'}, True)),
    ('/app.css?v=1', {}, (200, {'Content-Type': 'text/css', 'Cache-Control': 'public, max-age=31536000, immutable',
                                'Vary': 'Accept-Encoding'}, True)),
    ('/fonts/inter-latin.woff2', {}, (200, {'Content-Type': 'font/woff2',
                                            'Cache-Control': 'public, max-age=31536000, immutable'}, True)),
    ('/icon-192.png', {}, (200, {'Content-Type': 'image/png', 'Cache-Control': 'no-cache'}, True)),
    ('/nothing-here.js', {}, (404, {'Content-Type': 'text/html;charset=utf-8'}, False)),
    ('/../hub/server.py', {}, (404, {'Content-Type': 'text/html;charset=utf-8'}, False)),
    ('/%2e%2e/hub/server.py', {}, (404, {'Content-Type': 'text/html;charset=utf-8'}, False)),
]


class StaticTest(LiveHub, unittest.TestCase):
    def get(self, path, headers):
        con = http.client.HTTPConnection(*self.httpd.server_address, timeout=10)
        try:
            con.request('GET', path, headers=headers)
            res = con.getresponse()
            return res, res.read()
        finally:
            con.close()

    def test_every_kind_of_path_keeps_its_answer(self):
        for path, headers, want in CASES:
            with self.subTest(path=path, headers=headers):
                res, _ = self.get(path, headers)
                got = {h: res.getheader(h) for h in HEADERS if res.getheader(h) is not None}
                self.assertEqual((res.status, got, res.getheader('ETag') is not None), want)

    def test_an_api_answer_is_json_a_browser_never_sniffs(self):
        res, _ = self.get('/api/nothing-here', {})
        self.assertEqual((res.status, res.getheader('Content-Type'), res.getheader('X-Content-Type-Options')),
                         (404, 'application/json', 'nosniff'))

    def test_a_file_is_sent_as_it_is_and_a_known_etag_is_a_304(self):
        res, body = self.get('/app.css', {'Accept-Encoding': 'gzip'})
        with open(os.path.join(ROOT, 'web', 'app.css'), 'rb') as f:
            self.assertEqual(gzip.decompress(body) if res.getheader('Content-Encoding') else body, f.read())
        again, body = self.get('/app.css', {'If-None-Match': res.getheader('ETag')})
        self.assertEqual((again.status, body, again.getheader('Cache-Control')), (304, b'', 'no-cache'))
        res, body = self.get('/cli/tasks', {})
        with open(os.path.join(ROOT, 'client', 'tasks'), 'rb') as f:
            self.assertEqual(body, f.read())

    def test_head_sends_the_headers_without_the_body(self):
        con = http.client.HTTPConnection(*self.httpd.server_address, timeout=10)
        try:
            con.request('HEAD', '/config.js')
            res = con.getresponse()
            self.assertEqual((res.status, res.read()), (200, b''))
            self.assertGreater(int(res.getheader('Content-Length')), 0)
        finally:
            con.close()


if __name__ == '__main__':
    unittest.main()


class PageOpensTest(LiveHub, unittest.TestCase):
    """Task 2436 step 8: every page he loads is counted per page and day; scripts, APIs and headless checks are not."""

    def setUp(self):
        super().setUp()
        from pageopens import PageOpens
        self.server.Handler.pageopens = PageOpens(self.server.Handler.store)
        self.addCleanup(setattr, self.server.Handler, 'pageopens', None)

    def get(self, path, agent):
        con = http.client.HTTPConnection(*self.httpd.server_address, timeout=10)
        try:
            con.request('GET', path, headers={'User-Agent': agent} if agent else {})
            res = con.getresponse()
            res.read()
            return res.status
        finally:
            con.close()

    def test_pages_he_opens_are_counted_and_nothing_else(self):
        phone = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1'
        for path, agent in [('/decisions', phone), ('/decisions', phone), ('/inbox', phone), ('/', phone),
                            ('/app.css', phone), ('/config.js', phone), ('/api/notify', phone),
                            ('/decisions', 'Mozilla/5.0 HeadlessChrome/131.0'), ('/inbox', ''), ('/nothing-here', phone)]:
            self.get(path, agent)
        con = http.client.HTTPConnection(*self.httpd.server_address, timeout=10)
        con.request('HEAD', '/inbox', headers={'User-Agent': phone})
        con.getresponse().read()
        con.close()
        got = self.server.Handler.pageopens.view()
        self.assertEqual({p['page']: p['opens'] for p in got['pages']}, {'/decisions': 2, '/inbox': 1, '/usage': 1})
        self.assertEqual(got['total'], 4)
        con = http.client.HTTPConnection(*self.httpd.server_address, timeout=10)
        con.request('GET', '/api/page-opens?days=7')
        res = con.getresponse()
        self.assertEqual((res.status, json.loads(res.read())['total']), (200, 4))
        con.close()
