# pyright: strict
"""Who may read and write on the hub, asked of the running server route by route.

tests/access.json is the approved list: what answers a stranger on the private network without a login, and what an
agent's token is refused. Both files sit under a denied path of the merge gate (.agent/automerge.json), so hub/server.py
itself may change without the owner while nobody gains access unseen. A new route is fine as long as it asks for a login.
After his OK: `python3 tests/test_access.py --write`.
"""
import http.client
import http.server
import json
import logging
import os
import sys
import threading
import unittest
from collections.abc import Iterable
from typing import Any, ClassVar, cast
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')
sys.path.insert(0, os.path.join(ROOT, 'hub'))

import server as untyped_server  # noqa: E402
from whois import Caller  # noqa: E402

server = cast(Any, untyped_server)
LIST = os.path.join(ROOT, 'tests', 'access.json')
AGENT = 'a-token-for-this-test'
REFUSED = (401, 403)
Asked = tuple[str, str]


def routes() -> list[Asked]:
    """Every route the server's own tables name, each view and action behind a prefix as well."""
    views = [f'/api/knowledge/{v}' for v in (*server.KNOWLEDGE_VIEWS, *server.KNOWLEDGE_LOOKUPS)]
    views += [f'/api/shown/{v}' for v in server.SHOWN_VIEWS]
    get: set[str] = {*server.GET_ROUTES, *(p for p, _ in server.GET_PREFIXES), *views, *server.CLI_FILES, '/config.js',
                     '/api/power', '/buildlog/img/x', '/api/buildlog/session', '/api/buildlog/game', '/api/tasks/1',
                     '/api/questions/1', '/api/questions/file/x'}
    post: set[str] = {*server.POST_ROUTES, *(p for p, _ in server.POST_PREFIXES), *server.TALK_ACTIONS, '/api/talk/hear',
                      '/api/tasks/1', '/api/tasks/1/comments', '/api/tasks/1/sessions', '/api/endings/1/act', '/api/rules/x',
                      *(f'/api/questions/1/{a}' for a in server.QUESTION_ACTIONS),
                      *(f'/api/today/{a}' for a in ('mark', 'hour', 'note', 'sales')),
                      '/api/rules/1', '/api/rules/sweep', '/api/rules/uses/1/undo', '/api/labs/ask', '/api/labs/forget',
                      '/api/endings/clear', '/api/endings/unclear', '/api/endings/1/clear',
                      '/api/logins/box/start', '/api/logins/box/code'}
    return [*(('GET', p) for p in sorted(get)), *(('POST', p) for p in sorted(post))]


def services() -> Iterable[str]:
    tables = (*server.GET_ROUTES.values(), *server.POST_ROUTES.values(), *(r for _, r in server.GET_PREFIXES),
              *(r for _, r in server.POST_PREFIXES))
    return {r[0] for r in tables if r[0]} | {'store', 'tasks', 'questions', 'labs', 'talk', 'outreach', 'knowledge', 'studio'}


class Hub:
    """The real handler over services that are only stand-ins: nothing is stored, started or sent."""

    def __enter__(self) -> 'Hub':
        logging.disable(logging.CRITICAL)
        keys = {'TASKS_TOKEN': AGENT, 'TOKEN': 'another', 'MCP_KEY': 'a-third', 'TASKS_OWNER': 'me@example.com'}
        # its own cache: these stand-ins' answers must not reach another test in the same process
        self.tokens: Any = cast(Any, mock.patch).multiple(server, CACHE=server.SWR(), **keys)
        self.tokens.start()
        handler = type('Handler', (server.Handler,), {**{s: mock.MagicMock() for s in services()},
                                                      'log_message': mock.Mock(),
                                                      # another person's device on the same network: known, not him
                                                      'whois': mock.Mock(return_value=Caller('someone@example.com', False))})
        self.httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), cast(Any, handler))
        threading.Thread(target=self.httpd.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()
        return self

    def __exit__(self, *_a: object) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tokens.stop()
        logging.disable(logging.NOTSET)

    def ask(self, method: str, path: str, token: str = '') -> int:
        con = http.client.HTTPConnection('127.0.0.1', self.httpd.server_port, timeout=20)
        try:
            con.request(method, path, b'{}' if method == 'POST' else None,
                        {'Content-Type': 'application/json', 'X-Forwarded-For': '100.100.3.3',
                         **({'Authorization': f'Bearer {token}'} if token else {})})
            return con.getresponse().status
        except (http.client.HTTPException, ConnectionError):
            return 500  # let in, then a stand-in service broke the answer
        finally:
            con.close()


def seen() -> dict[str, list[str]]:
    with Hub() as hub:
        return {'open_to_anyone': [f'{m} {p}' for m, p in routes() if hub.ask(m, p) not in REFUSED],
                'closed_to_agents': [f'{m} {p}' for m, p in routes() if hub.ask(m, p, AGENT) in REFUSED]}


class Access(unittest.TestCase):
    now: ClassVar[dict[str, list[str]]]
    approved: ClassVar[dict[str, list[str]]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.now = seen()
        with open(LIST, encoding='utf-8') as f:
            cls.approved = json.load(f)

    def test_nothing_new_answers_without_a_login(self) -> None:
        self.assertEqual(sorted(set(self.now['open_to_anyone']) - set(self.approved['open_to_anyone'])), [],
                         'these answer anyone on the network now: ask for a login, or get his OK for the list')

    def test_what_only_he_may_do_still_refuses_an_agent(self) -> None:
        self.assertEqual(sorted(set(self.approved['closed_to_agents']) - set(self.now['closed_to_agents'])), [],
                         "an agent's token may do these now, or they moved: only he may, and a move needs his OK for the list")

    def test_no_new_way_to_ask(self) -> None:
        handler = server.Handler
        self.assertEqual({m for m in dir(handler) if m.startswith('do_')},
                         {'do_GET', 'do_HEAD', 'do_POST', 'do_PUT', 'do_PATCH', 'do_DELETE'})
        for m in (handler.do_PUT, handler.do_PATCH, handler.do_DELETE):  # only handed on to the apps behind the hub
            self.assertIs(m, handler.pass_through)

    def test_the_check_sees_a_login_taken_away(self) -> None:
        with cast(Any, mock.patch).object(server.Handler, 'task_writer', mock.Mock(return_value='owner')):
            self.assertGreater(len(set(seen()['open_to_anyone']) - set(self.approved['open_to_anyone'])), 20)


if __name__ == '__main__':
    if sys.argv[1:] == ['--write']:
        found = seen()
        with open(LIST, 'w', encoding='utf-8') as out:
            json.dump(found, out, indent=1)
            out.write('\n')
    else:
        unittest.main()
