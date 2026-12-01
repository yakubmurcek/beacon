"""beacon-friend: a friend's agents (every agent the collector reads) become a counts-only report for the TV wall."""
import datetime
import http.server
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import ClassVar

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, 'client', 'beacon-friend')
_loader = importlib.machinery.SourceFileLoader('beacon_friend', SCRIPT)
_spec = importlib.util.spec_from_loader(_loader.name, _loader)
bf = importlib.util.module_from_spec(_spec)
_loader.exec_module(bf)
_, _, pricing = bf.collector()

NOW = time.time()
TODAY = datetime.date.today().isoformat()


def call(agent, model, ts=NOW, **tokens):
    return {'kind': 'call', 'agent': agent, 'model': model, 'ts': ts, 'project': 'secret-project', **tokens}


class Totals(unittest.TestCase):
    def test_every_agent_counts_and_only_today(self):
        events = [call('Claude Code', 'claude-opus-4-5', id='c1', input=1_000_000, output=0),
                  call('Codex', 'gpt-5-codex', id='x1', input=500, output=500, reasoning=100),
                  call('OpenCode', 'some-model', id='o1', input=10, cost_reported=0.5),
                  call('Codex', 'gpt-5-codex', id='x0', ts=NOW - 3 * 86400, input=999),   # an older day
                  {'kind': 'prompt', 'agent': 'Codex', 'ts': NOW, 'text': 'secret prompt'}]
        t = bf.add_calls({}, events, pricing, TODAY)
        tokens, spend, agents = bf.summed(t)
        self.assertEqual(tokens, 1_000_000 + 1100 + 10)
        self.assertEqual(agents, {'Claude Code': 1_000_000, 'Codex': 1100, 'OpenCode': 10})
        self.assertAlmostEqual(spend, 5.0 + 0.5)   # Codex has no public price: tokens yes, $ no
        self.assertEqual(bf.summed(bf.add_calls(t, [], pricing, '2999-01-01'))[0], 0)

    def test_a_call_handed_over_twice_counts_once(self):
        # a streamed reply split across two runs, or a log re-read after it moved: same id, larger count wins
        first = call('Claude Code', 'claude-opus-4-5', id='c1', cache_read=100_000, output=30)
        again = call('Claude Code', 'claude-opus-4-5', id='c1', cache_read=100_000, output=60)
        t = bf.add_calls({}, [first], pricing, TODAY)
        t = bf.add_calls(t, [again, first], pricing, TODAY)
        self.assertEqual(bf.summed(t)[0], 100_060)
        t = bf.add_calls(t, [call('Claude Code', 'claude-opus-4-5', id='c2', input=5)], pricing, TODAY)
        self.assertEqual(bf.summed(t)[0], 100_065)

    def test_opencode_zero_cost_on_tokens_is_list_price(self):
        e = call('OpenCode', 'claude-sonnet-4-5', input=1_000_000, cost_reported=0)
        self.assertAlmostEqual(bf.call_cost(pricing, e), 3.0)


class Limits(unittest.TestCase):
    def test_claude_from_the_status_line(self):
        with tempfile.TemporaryDirectory() as d:
            bf.CLAUDE_LIMITS = Path(d) / 'cl.json'
            self.assertIsNone(bf.claude_limits(NOW))
            bf.save(bf.CLAUDE_LIMITS, {'at': NOW, 'five_hour': {'used_percentage': 123, 'resets_at': NOW + 60},
                                       'seven_day': {'used_percentage': 41.24, 'resets_at': NOW - 1}})
            want = {'five_hour': {'pct': 100.0, 'resets_at': int(NOW + 60)}, 'seven_day': None}
            self.assertEqual(bf.claude_limits(NOW), want)
            self.assertIsNone(bf.claude_limits(NOW + 7 * 3600))   # hours without Claude Code: no old number

    def test_codex_from_its_logs_both_formats(self):
        with tempfile.TemporaryDirectory() as d:
            day = Path(d) / '2026' / '12' / '01'
            day.mkdir(parents=True)
            ts = datetime.datetime.fromtimestamp(NOW, datetime.UTC).isoformat().replace('+00:00', 'Z')
            old = {'timestamp': ts, 'type': 'event_msg', 'payload': {'type': 'token_count', 'rate_limits': {
                'primary': {'used_percent': 12.0, 'window_minutes': 300, 'resets_in_seconds': 3600},
                'secondary': {'used_percent': 55.5, 'window_minutes': 10080, 'resets_at': NOW + 86400}}}}
            (day / 'rollout-a.jsonl').write_text('{"type":"session_meta"}\n' + json.dumps(old) + '\nnot json\n')
            got = bf.codex_limits(NOW, Path(d))
            self.assertEqual(got['five_hour']['pct'], 12.0)
            self.assertAlmostEqual(got['five_hour']['resets_at'], NOW + 3600, delta=2)
            self.assertEqual(got['seven_day']['pct'], 55.5)
            self.assertIsNone(bf.codex_limits(NOW, Path(d) / 'none'))


class Sink(http.server.BaseHTTPRequestHandler):
    got: ClassVar[list] = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        Sink.got.append((self.headers['Authorization'], json.loads(body)))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"ok":true}')

    def log_message(self, *a):
        pass


class EndToEnd(unittest.TestCase):
    """Install into a throwaway home (no schedule), run the status line like Claude Code does, uninstall."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        home = Path(self.tmp.name)
        (home / '.claude').mkdir()
        self.settings = home / '.claude' / 'settings.json'
        line = {'type': 'command', 'command': 'echo MINE', 'padding': 1}
        self.settings.write_text(json.dumps({'model': 'opus', 'statusLine': line}))
        self.env = {**os.environ, 'HOME': str(home), 'USERPROFILE': str(home),
                    'BEACON_FRIEND_HOME': str(home / 'bf'), 'BEACON_FRIEND_SETTINGS': str(self.settings)}
        self.server = http.server.HTTPServer(('127.0.0.1', 0), Sink)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f'http://127.0.0.1:{self.server.server_port}/friend'
        Sink.got = []

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def run_cli(self, *args, stdin=None):
        return subprocess.run([sys.executable, SCRIPT, *args], input=stdin, capture_output=True, text=True,
                              env=self.env, timeout=60, check=False)

    def test_install_statusline_send_uninstall(self):
        out = self.run_cli('install', '--url', self.url, '--token', 'tok', '--no-schedule')
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        line = json.loads(self.settings.read_text())['statusLine']
        self.assertIn('beacon-friend', line['command'])
        self.assertEqual((line['padding'], line['refreshInterval']), (1, 60))
        auth, sent = Sink.got[0]
        self.assertEqual(auth, 'Bearer tok')
        self.assertEqual(set(sent), {'v', 'day', 'tokens_today', 'spend_today', 'open', 'working', 'agents', 'limits'})
        self.assertEqual(Path(self.env['BEACON_FRIEND_HOME'], 'config.json').stat().st_mode & 0o077, 0)

        # Claude Code runs the status line: the old one still prints, its limits are kept for the next report
        lim = {'seven_day': {'used_percentage': 12, 'resets_at': time.time() + 9999}}
        blob = json.dumps({'session_id': 's', 'cwd': '/secret', 'rate_limits': lim})
        out = self.run_cli('statusline', stdin=blob)
        self.assertEqual(out.stdout.strip(), 'MINE')
        self.assertEqual(self.run_cli('send').returncode, 0)
        sent = Sink.got[-1][1]
        self.assertEqual(sent['limits']['claude']['seven_day']['pct'], 12.0)
        self.assertNotIn('secret', json.dumps(sent))

        self.assertEqual(self.run_cli('uninstall').returncode, 0)
        after = json.loads(self.settings.read_text())
        self.assertEqual(after['statusLine'], {'type': 'command', 'command': 'echo MINE', 'padding': 1})
        self.assertEqual(after['model'], 'opus')
        self.assertFalse(Path(self.env['BEACON_FRIEND_HOME']).exists())
        # an open Claude Code still runs the old status line command after uninstall: it leaves nothing behind
        self.run_cli('statusline', stdin=blob)
        self.assertFalse(Path(self.env['BEACON_FRIEND_HOME']).exists())

    def test_reinstall_without_config_keeps_the_original_status_line(self):
        self.run_cli('install', '--url', self.url, '--token', 'tok', '--no-schedule')
        import shutil
        shutil.rmtree(self.env['BEACON_FRIEND_HOME'])   # config lost, settings still wrapped
        self.run_cli('install', '--url', self.url, '--token', 'tok', '--no-schedule')
        self.assertEqual(self.run_cli('statusline', stdin='{}').stdout.strip(), 'MINE')
        self.run_cli('uninstall')
        self.assertEqual(json.loads(self.settings.read_text())['statusLine']['command'], 'echo MINE')


if __name__ == '__main__':
    unittest.main()
