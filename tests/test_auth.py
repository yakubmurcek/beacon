"""Who may write: the token, or his own device as tailscaled names it. A login header proves nothing."""
import email.message
import http.server
import json
import os
import socketserver
import tempfile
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
    """The one place that names his device: tailscaled's own answer, read from a stand-in on a real socket."""

    def ask(self, status, body):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path, asked = os.path.join(folder.name, 's'), []

        class Tailscaled(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append(self.path)
                self.send_response(status)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def address_string(self):
                return 'local'

            def log_message(self, *_):
                pass
        with socketserver.UnixStreamServer(path, Tailscaled) as srv:
            threading.Thread(target=srv.serve_forever, args=(0.01,), daemon=True).start()
            with mock.patch('whois.SOCKETS', (os.path.join(folder.name, 'not-here'), path)):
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


PRIVATE = {'/api/meetings': 'meetings', '/api/clients': 'labs', '/api/eventscout': 'eventscout',
           '/api/week': 'week', '/api/knowledge/overview': 'knowledge'}


class PrivatePagesTest(LiveHub, unittest.TestCase):
    """Pages whose words are his alone: each route has its own login check, so each one is asked."""
    def setUp(self):
        super().setUp()
        for name in PRIVATE.values():  # there and with something to say, so only the login check can refuse
            views = ('view', 'clients.view', 'overview')
            part = mock.Mock(**{f'{view}.return_value': {'secret': name} for view in views})
            patch = mock.patch.object(self.server.Handler, name, part, create=True)
            patch.start()
            self.addCleanup(patch.stop)

    def test_only_he_and_the_token_read_them(self):
        for path, name in PRIVATE.items():
            for who in ({}, FORGED, {'X-Forwarded-For': '100.100.3.3'}, {'Authorization': 'Bearer nope'}):
                self.assertEqual(self.call(path, headers=who), (401, {'error': 'unauthorized'}), (path, who))
            for who in (self.me(), {'Authorization': 'Bearer tok'}):
                self.assertEqual(self.call(path, headers=who), (200, {'secret': name}), (path, who))


FORGED = {'Tailscale-User-Login': LiveHub.OWNER}
REC = {'ts': 1.0, 'session': 's', 'tool': 'Bash', 'category': 'delete', 'what': 'rm -r x'}


BELOW = {'/api/tasks': '/api/tasks/1', '/api/questions': '/api/questions/1/answer', '/api/rules/': '/api/rules/1',
         '/api/endings': '/api/endings/clear', '/api/labs/': '/api/labs/ask', '/api/logins/': '/api/logins/start',
         '/api/talk/': '/api/talk/say', '/mcp/': '/mcp/wrong-key'}
REFUSED = {'/api/ux': 204, '/mcp/wrong-key': 404}  # dropped without a word; no such link. Every other one says 401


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
            for who in ({}, FORGED, {**FORGED, 'X-Forwarded-For': '100.100.3.3'}, {'Authorization': 'Bearer nope'}):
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
