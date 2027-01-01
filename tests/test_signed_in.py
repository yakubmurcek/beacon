"""The page check's way into the hub (scripts/signed_in.mjs): signed in as an agent, only reading, and the token stays
out of the browser. Without a login it says so at once: on 2026-12-31 the nightly run on live data had none, saw empty
pages and called 19 right selectors stale."""
import http.server
import json
import os
import shutil
import subprocess
import threading
import unittest
from typing import ClassVar

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = 'made-up-key'
WALK = """
const { signedIn } = await import(process.argv[1]);
let door;
try { door = await signedIn(process.argv[2]); } catch (e) { console.log(JSON.stringify({ refused: e.message }));
  process.exit(0); }
const mine = { cookie: `a=b; ${door.cookie.name}=${door.cookie.value}` };
const ask = async (path, o = {}) => { const r = await fetch(door.url + path, o); return [r.status, await r.text()]; };
const got = { stranger: await ask('/api/week'), read: await ask('/api/week?back=1', { headers: mine }),
  write: await ask('/api/tasks', { method: 'POST', headers: mine, body: '{}' }), cookie: door.cookie };
door.close();
console.log(JSON.stringify(got));
"""


class Hub(http.server.BaseHTTPRequestHandler):
    """Answers his pages' reads only to the key, and keeps what reached it."""
    asked: ClassVar[list] = []

    def do_GET(self):
        self.asked.append((self.command, self.path, self.headers.get('Cookie')))
        known = self.headers.get('Authorization') == f'Bearer {KEY}'
        body = json.dumps({'path': self.path} if known else {'error': 'unauthorized'}).encode()
        self.send_response(200 if known else 401)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_POST = do_GET

    def log_message(self, *args):
        pass


class SignedIn(unittest.TestCase):
    def setUp(self):
        Hub.asked = []
        self.hub = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Hub)
        threading.Thread(target=self.hub.serve_forever, daemon=True).start()
        self.addCleanup(self.hub.server_close)
        self.addCleanup(self.hub.shutdown)
        self.url = f'http://127.0.0.1:{self.hub.server_address[1]}'

    def node(self, args, key):
        env = {k: v for k, v in os.environ.items() if k != 'TASKS_TOKEN'}
        env['PATH'] = os.path.dirname(shutil.which('node') or '')  # the box's own vault is never asked
        return subprocess.run(['node', *args], env={**env, **({'TASKS_TOKEN': key} if key else {})}, cwd=ROOT,
                              capture_output=True, text=True, timeout=60, check=False)

    def walk(self, key, hub=''):
        r = self.node(['--input-type=module', '-e', WALK, f'file://{ROOT}/scripts/signed_in.mjs', hub or self.url], key)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_the_runs_own_browser_reads_as_an_agent_and_nobody_writes(self):
        got = self.walk(KEY)
        self.assertEqual(got['read'], [200, '{"path": "/api/week?back=1"}'])
        self.assertEqual((got['stranger'][0], got['write'][0]), (403, 403))
        self.assertEqual(Hub.asked, [('GET', '/api/tasks/auth', None), ('GET', '/api/week?back=1', None)])
        self.assertNotIn(KEY, json.dumps(got))

    def test_a_wrong_or_missing_key_is_the_problem_named(self):
        self.assertIn('the hub refused TASKS_TOKEN', self.walk('wrong')['refused'])
        self.assertIn('no TASKS_TOKEN in the env or the vault', self.walk('')['refused'])

    def test_the_key_goes_to_a_hub_on_this_box_only(self):
        self.assertIn('is not on this box', self.walk(KEY, 'http://hub.example.com')['refused'])

    def test_the_page_check_stops_there_and_blames_no_selector(self):
        r = self.node(['scripts/layout_check.mjs', self.url], '')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('not signed in', r.stderr)
        self.assertNotIn('ux-map', r.stdout + r.stderr)


if __name__ == '__main__':
    unittest.main()
