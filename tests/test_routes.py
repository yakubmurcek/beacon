"""Every GET route answers with the same status, with and without each service and login: pins the router."""
import http.client
import json
import time
import unittest
from unittest import mock

from test_tasks import LiveHub


class Stub:
    """Any service: every method answers an empty dict (a list where the view expects one)."""
    def __getattr__(self, name):
        if name == 'health':
            return {}
        if name == 'code':  # machines.code is an object of its own (hub/freshness.py Running)
            return Stub()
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


class OpenReadsTest(LiveHub, unittest.TestCase):
    """The reads that stay open to the tailnet say who runs where, never what a session said (task 2089)."""
    SID = 'Claude Code:s1'

    def setUp(self):
        super().setUp()
        from endings import Endings
        h = self.server.Handler
        now = time.time()
        h.store.ingest('devbox', [], live={'scanned_at': now, 'sessions': [
            {'id': 's1', 'agent': 'Claude Code', 'project': 'demo', 'title': 'Secret name', 'state': 'working',
             'last': now - 5, 'doing': '$ cat secret.txt', 'prompt': 'my secret plan', 'helpers': 2,
             'steps': [{'at': now - 9, 'text': 'Reading secret.txt'}]}]})
        self.task = h.tasks.create({'title': 'Ship the page', 'project': 'demo'})['id']
        h.tasks.link(self.task, self.SID)
        self.endings = Endings(h.store, h.questions)
        self.endings.post({'session_id': self.SID, 'line': '✅ the secret is out', 'next': 'read the secret',
                           'title': 'Secret name', 'machine': 'devbox', 'project': 'demo'})
        self.endings.saw('devbox', [{'id': 'Claude Code:s2', 'agent': 'Claude Code', 'project': 'demo', 'state': 'waiting',
                                     'title': 'Secret name', 'doing': 'the secret answer', 'last': now - 5}])
        cache = mock.patch.object(self.server, 'CACHE', type(self.server.CACHE)())  # no build of another test's hub
        cache.start()
        self.addCleanup(cache.stop)
        self.others = ({'X-Forwarded-For': '100.100.9.9'}, {'X-Forwarded-For': self.SERVER_IP}, {})

    def reads(self, path, services=None):
        """(what each other caller gets, what he and the token get)."""
        with mock.patch.multiple(self.server.Handler, create=True, endings=self.endings, **(services or {})):
            got = [[self.call(path, headers=h) for h in who] for who in (self.others, (self.me(), AGENT))]
        self.assertEqual({status for group in got for status, _ in group}, {200}, path)
        return [[body for _, body in group] for group in got]

    def test_the_live_view_keeps_who_runs_where_without_the_words(self):
        theirs, his = self.reads('/api/live')
        for body in theirs:
            s = body['machines'][0]['sessions'][0]
            self.assertEqual((s['id'], s['state'], s['project'], s['helpers']), (self.SID, 'working', 'demo', 2))
            self.assertEqual((s['doing'], s['prompt'], s['steps'], s['title'], s.get('now')), (None, None, [], None, None))
            self.assertNotIn('ecret', json.dumps(body))
        for body in his:
            s = body['machines'][0]['sessions'][0]
            self.assertEqual((s['doing'], s['prompt']), ('$ cat secret.txt', 'my secret plan'))
            self.assertEqual(s['steps'][0]['text'], 'Reading secret.txt')

    def test_a_step_that_is_only_a_tool_name_stays(self):
        """The public counter of running agents drops a finished batch run by its last step, with no token."""
        now = time.time()
        steps = ('Using StructuredOutput', 'Using Postgres', 'Using StructuredOutput: secret')
        self.server.Handler.store.ingest('devbox', [], live={'scanned_at': now, 'sessions': [
            {'id': f's{i}', 'agent': 'Claude Code', 'project': 'demo', 'state': 'working', 'last': now - i, 'doing': doing}
            for i, doing in enumerate(steps)]})
        theirs, _ = self.reads('/api/live')
        for body in theirs:
            self.assertEqual([s['doing'] for s in body['machines'][0]['sessions']], ['Using StructuredOutput', None, None])
            self.assertEqual({s['title'] for s in body['machines'][0]['sessions']}, {None})  # the key stays

    def test_a_sentence_written_from_its_steps_goes_too(self):
        class Narrator:
            def annotate(self, live):
                for m in live['machines']:
                    for x in m['sessions']:
                        x['now'], x['role'] = 'Reading the secret file', 'look'
        theirs, his = self.reads('/api/live', {'narrator': Narrator()})
        self.assertEqual([b['machines'][0]['sessions'][0].get('now') for b in his], ['Reading the secret file'] * 2)
        for body in theirs:
            self.assertNotIn('ecret', json.dumps(body))
            self.assertEqual(body['machines'][0]['sessions'][0]['role'], 'look')

    def test_the_team_page_keeps_who_works_on_what_without_the_words(self):
        built = {'projects': [{'key': 'demo', 'doing': 'Reading the secret file', 'working': 2, 'sessions': [
            {'id': 'a', 'title': 'Secret name', 'task': None}, {'id': 'b', 'title': 'Ship the page', 'task': 7}]}],
            'resting': [{'key': 'rest', 'what': 'A game'}]}

        class Studio:
            def view(self):
                return built
        theirs, his = self.reads('/api/team', {'studio': Studio()})
        for body in theirs:
            p = body['projects'][0]
            self.assertNotIn('ecret', json.dumps(body))
            self.assertEqual((p['key'], p['working'], p['doing']), ('demo', 2, None))
            self.assertEqual([x['title'] for x in p['sessions']], ['Untitled session', 'Ship the page'])
            self.assertEqual(body['resting'], built['resting'])
        self.assertEqual(his, [built, built])  # he reads it all, also after a stranger did: the build is not changed

    def test_every_open_read_with_live_sessions_in_it(self):
        for path in ('/api/meta', f'/api/tasks/{self.task}', '/api/endings', '/api/endings?status=all', '/api/endings/missed'):
            theirs, his = self.reads(path)
            for body in theirs:
                self.assertNotIn('ecret', json.dumps(body), path)
            for body in his:
                self.assertIn('ecret', json.dumps(body), path)
            # he read it first this time: the next stranger still gets it without the words
            self.assertNotIn('ecret', json.dumps(self.reads(path)[0][0]), path)

    def test_a_task_still_says_which_session_works_it(self):
        theirs, his = self.reads(f'/api/tasks/{self.task}')
        for body in theirs:
            s = body['sessions'][0]
            self.assertEqual((s['session_id'], s['state'], s['machine'], s['title'], s['doing'], s['steps']),
                             (self.SID, 'working', 'devbox', None, None, []))
        self.assertEqual(his[0]['sessions'][0]['steps'][0]['text'], 'Reading secret.txt')

    def test_cards_keep_their_state_without_the_name_and_lines(self):
        theirs, his = self.reads('/api/endings')
        for body in theirs:
            e = body['endings'][0]
            self.assertEqual((e['session_id'], e['state'], e['project'], e['title'], e['line'], e['next'], e['actions']),
                             (self.SID, 'done', 'demo', None, None, None, []))
        self.assertEqual((his[0]['endings'][0]['line'], his[0]['endings'][0]['next']), ('the secret is out', 'read the secret'))

    def test_the_answer_he_typed_on_a_card_stays_his(self):
        with self.endings.store.connect() as con:
            con.execute("UPDATE endings SET acted = 'send the secret offer', cleared_at = 1")
        theirs, his = self.reads('/api/endings?status=all')
        self.assertEqual([b['endings'][0]['acted'] for b in theirs], [None] * 3)
        self.assertEqual(his[0]['endings'][0]['acted'], 'send the secret offer')

    def test_a_task_title_is_the_one_name_that_stays(self):
        class Names:
            def annotate(self, sessions):
                for s in sessions or []:
                    s['title'], s['title_from'] = 'Ship the page', 'task'
        theirs, _ = self.reads('/api/live', {'titles': Names()})
        self.assertEqual([b['machines'][0]['sessions'][0]['title'] for b in theirs], ['Ship the page'] * 3)

    def test_ai_jobs_named_from_a_prompt_get_the_name_of_their_kind(self):
        class Jobs:
            def view(self):
                return dict(view)
        view = {'total': {'cost': 3.0}, 'jobs': [
            {'id': 'devbox/systemd:nightly', 'machine': 'devbox', 'name': 'Nightly', 'linked': True, 'cost': 1.0},
            {'id': 'devbox/prompt:read my secret plan', 'machine': 'devbox', 'name': 'Read my secret plan.',
             'linked': False, 'cost': 1.5},
            {'id': 'devbox/loop:check the secret', 'machine': 'devbox', 'name': 'Loop: check the secret',
             'linked': False, 'cost': 0.5},
            {'id': 'hub/voice', 'machine': 'hub', 'name': 'Voice', 'cost': 0.0}]}
        theirs, his = self.reads('/api/ai', {'aijobs': Jobs()})
        for body in theirs:
            self.assertNotIn('ecret', json.dumps(body))
            self.assertEqual([(j['name'], j['cost']) for j in body['jobs']], [
                ('Nightly', 1.0), ('Sessions another agent started', 1.5), ('Loop in a session', 0.5), ('Voice', 0.0)])
            self.assertEqual(len({j['id'] for j in body['jobs']}), 4)
            self.assertRegex(body['jobs'][1]['id'], r'^devbox/prompt:[0-9a-f]{12}$')
        self.assertEqual(his, [view, view])
        self.assertEqual(view['jobs'][1]['name'], 'Read my secret plan.')  # the build itself is untouched

    def test_a_lead_says_an_agent_works_it_but_not_what_it_does(self):
        class Leads:
            def view(self):
                return {'leads': [{'name': 'Acme', 'agent': {'task': 7, 'title': 'Write the draft', 'session': {
                    'state': 'working', 'machine': 'devbox', 'doing': 'Writing the secret offer'}}}, {'name': 'Bolt'}]}
        theirs, his = self.reads('/api/outreach', {'outreach': Leads()})
        for body in theirs:
            self.assertEqual(body['leads'][0]['agent']['session'], {'state': 'working', 'machine': 'devbox', 'doing': None})
            self.assertEqual(body['leads'][1], {'name': 'Bolt'})
        self.assertEqual(his[0]['leads'][0]['agent']['session']['doing'], 'Writing the secret offer')


if __name__ == '__main__':
    unittest.main()
