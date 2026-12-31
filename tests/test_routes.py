"""Every GET route answers with the same status, with and without each service and login: pins the router."""
import http.client
import json
import unittest
from unittest import mock

from test_tasks import LiveHub


class Stub:
    """Any service: every method answers an empty dict (a list where the view expects one)."""
    def __getattr__(self, name):
        if name == 'health':
            return {}
        if name == 'image':
            return lambda handler, *a: handler.send_json(200, {})
        if name in ('missed', 'feed', 'list', 'weekly', 'decided', 'views'):
            return lambda *a, **k: []
        return lambda *a, **k: {}


SERVICES = ('outcomes', 'studio', 'rank', 'aijobs', 'endings', 'machines', 'names', 'outreach', 'labs', 'rules', 'buildlog',
            'knowledge', 'week', 'journey', 'factory')
AGENT = {'Authorization': 'Bearer tok'}
PATHS = [
    '/api/outcomes', '/api/team', '/api/live', '/api/rank', '/api/ai', '/api/endings', '/api/endings/missed',
    '/api/endings/bogus', '/api/meta', '/api/machines', '/api/freshness', '/api/names', '/api/outreach',
    '/api/day', '/api/range', '/api/range?from=2026-01-01&to=2026-01-02', '/api/search', '/api/session',
    '/api/session?session=x', '/api/knowledge/overview', '/mcp', '/mcp/x', '/api/labs/views', '/api/tasks',
    '/api/tasks/projects', '/api/tasks/flow', '/api/tasks/flow?days=abc',
    '/api/tasks/auth', '/api/tasks/999', '/api/questions/file/nope.png',
    '/api/questions',
    '/api/rules', '/api/gate/approval', '/api/gate/log', '/api/buildlog', '/api/buildlog/game',
    '/api/buildlog/session', '/api/buildlog/zzz', '/api/week', '/api/journey', '/api/journey/7', '/api/journey/x',
    '/api/factory',
    '/buildlog/img/x.png', '/api/nothing', '/', '/outreach/doc?p=x.md',
]
# path -> status (no services: anonymous, token; every service: anonymous, token), read from the router
# before it became a table.
STATUS = {
    '/api/outcomes': (404, 404, 200, 200),
    '/api/team': (200, 200, 200, 200),
    '/api/live': (200, 200, 200, 200),
    '/api/rank': (404, 404, 200, 200),
    '/api/ai': (404, 404, 200, 200),
    '/api/endings': (404, 404, 200, 200),
    '/api/endings/missed': (404, 404, 200, 200),
    '/api/endings/bogus': (404, 404, 404, 404),
    '/api/meta': (200, 200, 200, 200),
    '/api/machines': (404, 404, 200, 200),
    '/api/freshness': (404, 404, 200, 200),
    '/api/names': (404, 404, 200, 200),
    '/api/outreach': (404, 404, 200, 200),
    '/api/day': (200, 200, 200, 200),
    '/api/range': (400, 400, 400, 400),
    '/api/range?from=2026-01-01&to=2026-01-02': (200, 200, 200, 200),
    '/api/search': (401, 400, 401, 400),
    '/api/session': (401, 400, 401, 400),
    '/api/session?session=x': (401, 404, 401, 404),
    '/api/knowledge/overview': (401, 404, 401, 200),
    '/mcp': (405, 405, 405, 405),
    '/mcp/x': (405, 405, 405, 405),
    '/api/labs/views': (401, 200, 401, 200),
    '/api/tasks': (200, 200, 200, 200),
    '/api/tasks/projects': (200, 200, 200, 200),
    '/api/tasks/flow': (200, 200, 200, 200),
    '/api/tasks/flow?days=abc': (400, 400, 400, 400),  # a bad number is the caller's 400, not a 500
    '/api/tasks/auth': (401, 200, 401, 200),
    '/api/tasks/999': (404, 404, 404, 404),
    '/api/questions/file/nope.png': (401, 404, 401, 404),
    '/api/questions': (200, 200, 200, 200),
    '/api/rules': (200, 200, 200, 200),
    '/api/gate/approval': (200, 200, 200, 200),
    '/api/gate/log': (200, 200, 200, 200),
    '/api/buildlog': (401, 404, 401, 200),
    '/api/buildlog/game': (401, 404, 401, 400),
    '/api/buildlog/session': (401, 404, 401, 400),
    '/api/buildlog/zzz': (401, 404, 401, 404),
    '/buildlog/img/x.png': (401, 404, 401, 200),
    '/api/week': (404, 404, 401, 200),
    '/api/journey': (404, 404, 200, 200),
    '/api/journey/7': (404, 404, 200, 200),
    '/api/journey/x': (404, 404, 404, 404),
    '/api/factory': (404, 404, 401, 200),
    '/api/nothing': (404, 404, 404, 404),
    '/': (200, 200, 200, 200),
    '/outreach/doc?p=x.md': (404, 404, 404, 404),
}
EXPECTED = {(p, services, token): STATUS[p][2 * services + token] for p in PATHS for services in (False, True)
            for token in (False, True)}


class RoutesTest(LiveHub, unittest.TestCase):
    def status(self, path, headers):
        con = http.client.HTTPConnection(*self.httpd.server_address)
        try:
            con.request('GET', path, headers=headers)
            return con.getresponse().status
        finally:
            con.close()

    def statuses(self, services):
        stubs = {name: Stub() if services else None for name in SERVICES}
        # its own answers, not what another test's stand-ins left in the cache
        with mock.patch.multiple(self.server.Handler, create=True, **stubs), mock.patch.object(
                self.server, 'CACHE', self.server.SWR()):
            return {(p, services, bool(h)): self.status(p, h) for p in PATHS for h in ({}, AGENT)}

    def test_every_route_keeps_its_status(self):
        got = {**self.statuses(False), **self.statuses(True)}
        self.assertEqual({k: v for k, v in got.items() if EXPECTED.get(k) != v},
                         {k: v for k, v in EXPECTED.items() if got.get(k) != v})


class SessionTextTest(LiveHub, unittest.TestCase):
    """What he typed leaves the hub only for him (his tailnet login) or an agent with the token (task 1833)."""
    DAY = '2026-09-24'
    SESSION = '/api/session?session=Claude%20Code:s1'
    SEARCH = f'/api/search?q=secret&from={DAY}&to={DAY}'

    def setUp(self):
        super().setUp()
        start, _ = self.server.Handler.store.day_bounds(self.DAY)
        self.server.Handler.store.ingest('devbox', [
            {'id': 'p', 'agent': 'Claude Code', 'session': 'Claude Code:s1', 'project': 'demo', 'kind': 'prompt',
             'ts': start + 600, 'text': 'my secret plan'},
            {'id': 'c', 'agent': 'Claude Code', 'session': 'Claude Code:s1', 'project': 'demo', 'kind': 'call',
             'ts': start + 660, 'model': 'claude-opus-5-5', 'output': 1000}])
        # another person's device on the tailnet, one of his tagged servers, a caller that came around `tailscale serve`
        self.others = ({'X-Forwarded-For': '100.100.9.9'}, {'X-Forwarded-For': self.SERVER_IP}, {})

    def test_a_session_and_the_search_answer_only_him_or_the_token(self):
        for path in (self.SESSION, self.SEARCH):
            for headers in self.others:
                status, body = self.call(path, headers=headers)
                self.assertEqual((status, body), (401, {'error': 'unauthorized'}), (path, headers))
                self.assertNotIn('secret', json.dumps(body))
            for headers in (self.me(), AGENT):
                status, body = self.call(path, headers=headers)
                self.assertEqual(status, 200, (path, headers))
                self.assertIn('my secret plan', json.dumps(body))

    def test_a_wrong_token_reads_nothing(self):
        self.assertEqual(self.call(self.SESSION, headers={'Authorization': 'Bearer nope'})[0], 401)

    def test_a_day_and_a_range_keep_their_numbers_but_not_his_words(self):
        for path in (f'/api/day?date={self.DAY}', f'/api/range?from={self.DAY}&to={self.DAY}'):
            for headers in self.others:
                status, body = self.call(path, headers=headers)
                self.assertEqual((status, body['totals']['prompts']), (200, 1), (path, headers))
                self.assertEqual([s['first_prompt'] for s in body['sessions']], [None], (path, headers))
                self.assertNotIn('secret', json.dumps(body))
            for headers in (self.me(), AGENT):
                status, body = self.call(path, headers=headers)
                self.assertEqual([s['first_prompt'] for s in body['sessions']], ['my secret plan'], (path, headers))
            # the build he just read is the cached one: a stranger still gets it without his words, and he with them
            self.assertNotIn('secret', json.dumps(self.call(path, headers=self.others[0])[1]))
            self.assertIn('my secret plan', json.dumps(self.call(path, headers=self.me())[1]))
            # a page takes the last build at once (X-Stale-Ok): the same rule there
            page = {'X-Stale-Ok': '1'}
            self.assertNotIn('secret', json.dumps(self.call(path, headers={**self.others[0], **page})[1]))
            self.assertIn('my secret plan', json.dumps(self.call(path, headers={**self.me(), **page})[1]))

    def test_a_name_written_from_his_prompt_goes_with_it_but_a_task_title_stays(self):
        class Names:
            def annotate(self, sessions):
                for s in sessions or []:
                    s['title'], s['title_from'] = self.named
        names = Names()
        path = f'/api/day?date={self.DAY}'
        with mock.patch.object(self.server.Handler, 'titles', names, create=True):
            for i, (named, shown) in enumerate(((('Secret plan', 'model'), None), (('Ship the page', 'task'), 'Ship the page'))):
                names.named = named
                path_i = f'{path}&project=demo' if i else f'{path}&machine=devbox'  # each its own cache entry
                stranger = self.call(path_i, headers=self.others[0])[1]['sessions'][0]
                self.assertEqual(stranger.get('title'), shown)
                self.assertEqual(self.call(path_i, headers=self.me())[1]['sessions'][0]['title'], named[0])

    def test_head_is_gated_like_get(self):
        con = http.client.HTTPConnection(*self.httpd.server_address)
        try:
            con.request('HEAD', self.SESSION, headers=self.others[0])
            self.assertEqual(con.getresponse().status, 401)
        finally:
            con.close()


if __name__ == '__main__':
    unittest.main()
