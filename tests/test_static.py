"""Pages, files and short links: what serve_static answers for each kind of path, pinned before it was split up."""
import gzip
import http.client
import itertools
import json
import os
import re
import time
import unittest
from unittest import mock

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

    def test_a_page_names_every_script_it_runs_so_a_page_switch_asks_for_the_page_alone(self):
        for name in ('/tasks', '/decisions', '/outreach', '/machines', '/usage'):
            page = self.get(name, {})[1].decode()
            names = json.loads(re.search(r'<script type="importmap">(.*?)</script>', page).group(1))['imports']
            ahead = re.findall(r'<link rel="modulepreload" href="([^"]+)"', page)
            self.assertIn(names['/shared.js'], ahead)
            self.assertLess(page.index('importmap'), page.index('<script type="module"'))  # a map after a module is ignored
            for link in {*names.values(), *ahead, *re.findall(r'src="(/config\.js[^"]*)"', page)}:
                res, _ = self.get(link, {})
                self.assertEqual((res.status, res.getheader('Cache-Control')), (200, 'public, max-age=31536000, immutable'), link)

    def test_every_import_of_every_module_is_found(self):
        web = os.path.join(ROOT, 'web')
        for f in (f for f in os.listdir(web) if f.endswith('.js')):
            with open(os.path.join(web, f), encoding='utf-8') as fh:
                said = set(re.findall(r"(?:from|^import) '\./([\w-]+\.js)'", fh.read(), re.M)) - {f}
            self.assertLessEqual(said, set(self.server.assets.modules(f)), f)

    def test_a_read_that_brings_nothing_new_is_a_304(self):
        res, _ = self.get('/api/tasks/projects', {})
        self.assertEqual((res.status, res.getheader('Cache-Control')), (200, 'private, no-cache'))
        again = self.get('/api/tasks/projects', {'If-None-Match': res.getheader('ETag')})
        self.assertEqual((again[0].status, again[1]), (304, b''))
        self.assertIsNone(self.get('/api/nothing-here', {})[0].getheader('ETag'))

    def test_only_a_page_gets_an_old_answer_and_it_says_so(self):
        builds = itertools.count(1)
        handler = self.server.Handler
        was, handler.machines = handler.machines, mock.Mock(api=lambda: {'n': next(builds)})
        self.addCleanup(setattr, handler, 'machines', was)

        def ask(headers):
            res, body = self.get('/api/machines', headers)
            return json.loads(body)['n'], res.getheader('X-Stale')
        self.assertEqual((ask({}), ask({})), ((1, None), (2, None)))  # an agent: built now, every time
        page = {'X-Stale-Ok': '1'}
        self.assertEqual((ask(page), ask(page)), ((3, None), (3, None)))
        # no rebuild behind the old answer: landing between the lines below, it would change what they ask for
        cache = self.server.CACHE
        quiet = mock.patch.object(cache, '_rebuild', lambda key, build: cache._building.discard(key))
        quiet.start()
        self.addCleanup(quiet.stop)
        self.server.CACHE._vals['/api/machines', handler.machines] = (time.time() - 300, {'n': 3})
        self.assertEqual(ask(page), (3, '1'))
        # the live address speaks HTTP/1.1, where a browser asks with the ETag it holds and keeps that answer's old headers
        with mock.patch.object(handler, 'protocol_version', 'HTTP/1.1'):
            for age, said in ((300, '1'), (0, '0')):
                self.server.CACHE._vals['/api/machines', handler.machines] = (time.time() - age, {'n': 3})
                held = {**page, 'If-None-Match': self.get('/api/machines', page)[0].getheader('ETag')}
                self.server.CACHE._vals['/api/machines', handler.machines] = (time.time() - age, {'n': 3})
                res, _ = self.get('/api/machines', held)
                self.assertEqual((res.status, res.getheader('X-Stale')), (304, said))

    def test_a_page_knows_at_once_whether_it_may_show_his_kept_data(self):
        tags = {}
        for who, headers in (('him', self.me()), ('a server', {'X-Forwarded-For': self.SERVER_IP}), ('nobody', {})):
            res, page = self.get('/week', headers)
            tags[who] = res.getheader('ETag')
            self.assertEqual(b'<html lang="en" data-own>' in page, who == 'him', who)
            again, _ = self.get('/week', {**headers, 'If-None-Match': tags['him']})
            self.assertEqual(again.status, 304 if who == 'him' else 200, who)
        self.assertEqual(len(set(tags.values())), 2)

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
