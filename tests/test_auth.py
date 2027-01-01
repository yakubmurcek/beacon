"""Who may write: the token, or his own device as tailscaled names it. A login header proves nothing."""
import email.message
import http.server
import json
import socket
import socketserver
import threading
import unittest
from unittest import mock

from test_tasks import LiveHub  # first: it puts hub/ on the path and the example settings in place
from whois import Caller, Whois, ask_tailscaled, peer_address


def headers(*forwarded):
    msg = email.message.Message()
    for ip in forwarded:
        msg['X-Forwarded-For'] = ip
    return msg


class PeerAddressTest(unittest.TestCase):
    def test_only_a_single_tailnet_address_forwarded_on_loopback_counts(self):
        local = ('127.0.0.1', 5000)
        self.assertEqual(peer_address(local, headers('100.100.1.1')), '100.100.1.1')
        self.assertEqual(peer_address(('::1', 5000), headers('fd7a:115c:a1e0::1')), 'fd7a:115c:a1e0::1')
        self.assertIsNone(peer_address(('100.100.9.9', 5000), headers('100.100.1.1')))  # not through serve
        self.assertIsNone(peer_address(local, headers()))
        self.assertIsNone(peer_address(local, headers('100.100.1.1, 100.100.2.2')))
        self.assertIsNone(peer_address(local, headers('100.100.1.1', '100.100.2.2')))
        self.assertIsNone(peer_address(local, headers('203.0.113.5')))  # the public door's callers
        self.assertIsNone(peer_address(local, headers('not an address')))


class WhoisCacheTest(unittest.TestCase):
    def test_a_known_device_is_asked_once_a_minute_and_a_failure_never_sticks(self):
        asked, now = [], [0.0]
        answers = {'100.100.1.1': Caller('me@example.com', False)}
        whois = Whois(lambda ip: asked.append(ip) or answers.get(ip), lambda: now[0])
        self.assertEqual(whois('100.100.1.1').login, 'me@example.com')
        self.assertEqual(whois('100.100.1.1').login, 'me@example.com')
        self.assertIsNone(whois('100.100.3.3'))
        self.assertIsNone(whois('100.100.3.3'))
        self.assertEqual(asked, ['100.100.1.1', '100.100.3.3', '100.100.3.3'])
        now[0] = 61
        whois('100.100.1.1')
        self.assertEqual(asked[-1], '100.100.1.1')
        now[0] = 61 + 59  # a minute from the last answer, not from the start
        whois('100.100.1.1')
        self.assertEqual(len(asked), 4)


class AskTailscaledTest(unittest.TestCase):
    """The one place that names his device: tailscaled's own answer, asked of a stand-in."""

    def ask(self, status, body):
        asked = []

        class Tailscaled(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append(self.path)
                self.send_response(status)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass
        # the same calls over a local port: not every place that runs the tests allows a unix socket
        with socketserver.TCPServer(('127.0.0.1', 0), Tailscaled) as srv, socket.socket() as gone:
            threading.Thread(target=srv.serve_forever, args=(0.01,), daemon=True).start()
            gone.bind(('127.0.0.1', 0))  # bound, not listening: the first place tailscaled may be, and is not
            with mock.patch('whois.SOCKETS', (gone.getsockname(), srv.server_address)), \
                    mock.patch('whois.socket.AF_UNIX', socket.AF_INET):
                got = ask_tailscaled('100.100.1.1')
            srv.shutdown()
        self.assertEqual(asked, ['/localapi/v0/whois?addr=100.100.1.1'])
        return got

    def test_a_persons_device_and_a_tagged_server_are_told_apart(self):
        said = {'UserProfile': {'LoginName': 'me@example.com'}, 'Node': {'Name': 'phone'}}
        self.assertEqual(self.ask(200, json.dumps(said).encode()), Caller('me@example.com', False))
        said = {'UserProfile': {'LoginName': 'tagged-devices'}, 'Node': {'Tags': ['tag:server']}}
        self.assertEqual(self.ask(200, json.dumps(said).encode()), Caller('tagged-devices', True))

    def test_an_answer_that_names_nobody_is_never_a_person(self):
        self.assertIsNone(self.ask(404, b'{"UserProfile": {"LoginName": "me@example.com"}}'))
        self.assertIsNone(self.ask(200, b'not json'))
        self.assertEqual(self.ask(200, b'{}'), Caller('', False))
        with mock.patch('whois.SOCKETS', ('/nonexistent/tailscaled.sock',)):
            self.assertIsNone(ask_tailscaled('100.100.1.1'))


READ = {'/api/meetings': 'meetings', '/api/clients': 'labs', '/api/eventscout': 'eventscout', '/api/week': 'week',
        '/api/knowledge/overview': 'knowledge', '/api/today': 'today', '/api/market': 'market', '/api/project': 'project'}
PRIVATE = {*READ, '/api/eventscout/way', '/api/eventscout/event.ics', '/api/factory',
           '/api/market/firm', '/api/market/base', '/api/market/shot', '/api/market/places',
           '/api/ux', '/api/map', '/api/job-runs', '/api/job-runs/log', '/api/moves', '/api/labs/views',
           '/api/talk/mirror', '/api/tasks/auth', '/api/buildlog', '/api/knowledge/', '/api/shown/', '/api/questions/file/'}
# What any device on the tailnet may read. A new route is private by itself; to open one it joins this list, and this
# file waits for the owner in the merge gate.
OPEN = {'/ca.crt', '/mcp', '/mcp/', '/outreach/doc', '/outreach/logo', '/api/outcomes', '/api/loose', '/api/team',
        '/api/team/icon', '/api/live', '/api/rank', '/api/ai', '/api/journey', '/api/journey/', '/api/endings',
        '/api/endings/missed', '/api/desk', '/api/desk/queue', '/api/meta', '/api/machines', '/api/backups', '/api/storage',
        '/api/logins', '/api/freshness', '/api/names', '/api/automations', '/api/repairs', '/api/steamhits', '/api/xfeed',
        '/api/notify', '/api/notify/vapid', '/api/outreach', '/api/day', '/api/range', '/api/search', '/api/session',
        '/api/find', '/api/brain', '/api/rules', '/api/gate/approval', '/api/gate/log', '/api/tasks', '/api/tasks/projects',
        '/api/tasks/flow', '/api/questions', '/api/questions/rules', '/api/questions/bad', '/api/questions/kinds'}
FORGED = {'Tailscale-User-Login': LiveHub.OWNER}
REC = {'ts': 1.0, 'session': 's', 'tool': 'Bash', 'category': 'delete', 'what': 'rm -r x'}
STRANGERS = ({}, FORGED, {**FORGED, 'X-Forwarded-For': '100.100.3.3'}, {'Authorization': 'Bearer nope'})


class PrivatePagesTest(LiveHub, unittest.TestCase):
    """Pages whose words are his alone: each route has its own login check, so each one is asked."""

    def setUp(self):
        super().setUp()
        table = [*self.server.GET_ROUTES.values(), *(r for _, r in self.server.GET_PREFIXES)]
        for name in {name for name, _ in table if name} | {'knowledge'}:  # there, with something to say: only the check refuses
            views = ('view', 'clients.view', 'overview', 'index')
            part = mock.Mock(**{f'{view}.return_value': {'secret': name} for view in views})
            self.patch(self.server.Handler, name, part)
        self.patch(self.server, 'CACHE', self.server.SWR())  # its own answers, not another test's

    def patch(self, *what):
        p = mock.patch.object(*what, create=True)
        p.start()
        self.addCleanup(p.stop)

    def test_every_read_is_open_on_purpose_or_private(self):
        there = {*self.server.GET_ROUTES, *(p for p, _ in self.server.GET_PREFIXES)}
        self.assertEqual((OPEN | PRIVATE - {'/api/knowledge/overview'}) - there, set())
        for path in there - OPEN - PRIVATE:  # new: nobody listed it, so it must refuse strangers
            for who in STRANGERS:
                with self.subTest(path, who=who):
                    self.assertEqual(self.call(path, headers=who)[0], 401)

    def test_only_he_and_the_token_read_the_private_ones(self):
        for path in PRIVATE:
            for who in STRANGERS:
                with self.subTest(path, who=who):
                    self.assertEqual(self.call(path, headers=who)[0], 401)
        for path, name in READ.items():
            for who in (self.me(), {'Authorization': 'Bearer tok'}):
                self.assertEqual(self.call(path, headers=who), (200, {'secret': name}), (path, who))


BELOW = {'/api/tasks': '/api/tasks/1', '/api/questions': '/api/questions/1/answer', '/api/rules/': '/api/rules/1',
         '/api/endings': '/api/endings/clear', '/api/labs/': '/api/labs/ask', '/api/logins/': '/api/logins/start',
         '/api/talk/': '/api/talk/say', '/api/today/': '/api/today/mark', '/mcp/': '/mcp/wrong-key'}
REFUSED = {'/api/ux': 204, '/mcp/wrong-key': 404}  # dropped without a word; no such link (test_beacon_mcp has the keys)


class EveryWriteTest(LiveHub, unittest.TestCase):
    """Each POST route checks its own caller, so a new one that forgets to is caught here, not by a stranger."""

    def test_a_stranger_writes_nowhere(self):
        exact, below = self.server.POST_ROUTES, dict(self.server.POST_PREFIXES)
        self.assertEqual(set(BELOW), set(below))  # a new prefix joins the list
        paths, parts = [*exact, *BELOW.values()], {name for name, _ in [*exact.values(), *below.values()] if name}
        service = mock.Mock()
        for name in parts:
            patch = mock.patch.object(self.server.Handler, name, service, create=True)
            patch.start()
            self.addCleanup(patch.stop)
        for path in paths:
            for who in STRANGERS:
                with self.subTest(path, who=who):
                    self.assertEqual(self.call(path, {'x': 1}, who)[0], REFUSED.get(path, 401))
        self.assertEqual(service.mock_calls, [])


class ForgedLoginTest(LiveHub, unittest.TestCase):

    def test_a_login_header_alone_is_refused(self):
        self.assertEqual(self.call('/api/tasks', {'title': 'x'}, FORGED)[0], 401)
        self.assertEqual(self.call('/api/tasks/auth', headers=FORGED)[0], 401)
        self.assertEqual(self.call('/api/knowledge/overview', headers=FORGED)[0], 401)

    def test_a_login_header_from_another_device_is_refused(self):
        other = {**FORGED, 'X-Forwarded-For': '100.100.3.3'}
        self.assertEqual(self.call('/api/tasks', {'title': 'x'}, other)[0], 401)
        server = {**FORGED, 'X-Forwarded-For': self.SERVER_IP}  # a tagged server is not him
        self.assertEqual(self.call('/api/tasks', {'title': 'x'}, server)[0], 401)

    def test_his_device_writes_without_any_header_of_its_own(self):
        code, t = self.call('/api/tasks', {'title': 'mine'}, self.me())
        self.assertEqual((code, t['title']), (201, 'mine'))
        self.assertEqual(self.call('/api/tasks/auth', headers=self.me()), (200, {'writer': 'owner'}))


class GateLogAuthTest(LiveHub, unittest.TestCase):

    def test_the_gate_log_takes_a_writer_or_his_tagged_server_only(self):
        self.assertEqual(self.call('/api/gate/log', REC)[0], 401)
        self.assertEqual(self.call('/api/gate/log', REC, {'Tailscale-User-Login': self.OWNER})[0], 401)
        self.assertEqual(self.call('/api/gate/log', REC, {'X-Forwarded-For': '100.100.3.3'})[0], 401)
        self.assertEqual(self.call('/api/gate/log', REC, {'X-Forwarded-For': self.SERVER_IP})[0], 201)
        self.assertEqual(self.call('/api/gate/log', REC, self.me())[0], 201)
        self.assertEqual(self.call('/api/gate/log', REC, {'Authorization': 'Bearer tok'})[0], 201)


if __name__ == '__main__':
    unittest.main()
