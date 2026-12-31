"""beacon-friend: a friend's agents (every agent the collector reads) become a counts-only report for the TV wall."""
import contextlib
import datetime
import http.server
import importlib.machinery
import importlib.util
import io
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
from unittest import mock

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
        # the hub's sum: Codex's reasoning is already inside its output, never added again
        self.assertEqual(tokens, 1_000_000 + 1000 + 10)
        self.assertEqual(agents, {'Claude Code': 1_000_000, 'Codex': 1000, 'OpenCode': 10})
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
            utc = datetime.timezone(datetime.timedelta(0))   # datetime.UTC is 3.11+, friends run 3.9
            ts = datetime.datetime.fromtimestamp(NOW, utc).isoformat().replace('+00:00', 'Z')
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
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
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
        self.assertEqual(set(sent), {'v', 'day', 'tokens_today', 'spend_today', 'open', 'working', 'agents', 'limits',
                                     'machine'})
        self.assertRegex(sent['machine'], r'^[0-9a-f]{12}$')   # random per install, never the host name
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

    def test_empty_settings_and_an_install_from_before_machine_ids(self):
        self.settings.write_text('\ufeff{ \n}')   # empty JSON with a BOM is still valid settings
        self.run_cli('install', '--url', self.url, '--token', 'tok', '--no-schedule')
        self.assertIn('beacon-friend', json.loads(self.settings.read_text())['statusLine']['command'])
        config = Path(self.env['BEACON_FRIEND_HOME'], 'config.json')
        old = json.loads(config.read_text())
        del old['machine']   # an install from before ids existed
        config.write_text(json.dumps(old))
        self.assertEqual(self.run_cli('send').returncode, 0)
        self.assertRegex(Sink.got[-1][1]['machine'], r'^[0-9a-f]{12}$')
        self.assertEqual(json.loads(config.read_text())['machine'], Sink.got[-1][1]['machine'])   # kept from now on

    def test_uninstall_without_config_restores_from_the_backup(self):
        self.run_cli('install', '--url', self.url, '--token', 'tok', '--no-schedule')
        import shutil
        shutil.rmtree(self.env['BEACON_FRIEND_HOME'])   # config lost: the original is only in the backup
        self.assertEqual(self.run_cli('uninstall').returncode, 0)
        self.assertEqual(json.loads(self.settings.read_text())['statusLine']['command'], 'echo MINE')
        self.assertFalse(self.settings.with_name('settings.json.before-beacon-friend').exists())


class Schedule(unittest.TestCase):
    """Every minute on each kind of machine, and gone again on uninstall (commands recorded, nothing run)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.ran = []
        self.crontab = 'MAILTO=x\n'

        def run(cmd, **kw):
            self.ran.append(cmd)
            if cmd[:2] == ['crontab', '-']:
                self.crontab = kw['input']
            out = self.crontab if cmd == ['crontab', '-l'] else ''
            return subprocess.CompletedProcess(cmd, self.systemd_rc if 'show-environment' in cmd else 0, out, '')

        self.systemd_rc = 0
        self.patches = [mock.patch.object(bf.subprocess, 'run', run),
                        mock.patch.object(bf.Path, 'home', return_value=self.home),
                        mock.patch.object(bf, 'HOME', self.home / 'bf')]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_mac_launchd_agent(self):
        with mock.patch.object(bf.sys, 'platform', 'darwin'):
            self.assertIn('launchd', bf.schedule())
            plist = self.home / 'Library' / 'LaunchAgents' / f'{bf.LABEL}.plist'
            self.assertIn('<integer>60</integer>', plist.read_text())
            self.assertIn(['launchctl', 'load', '-w', str(plist)], self.ran)
            bf.unschedule()
            self.assertFalse(plist.exists())

    def test_linux_systemd_user_timer(self):
        with mock.patch.object(bf.sys, 'platform', 'linux'), mock.patch.object(bf.shutil, 'which', return_value='/x'):
            self.assertIn('systemd', bf.schedule())
            units = self.home / '.config' / 'systemd' / 'user'
            self.assertIn('OnUnitActiveSec=1min', (units / 'beacon-friend.timer').read_text())
            self.assertIn(['systemctl', '--user', 'enable', '--now', 'beacon-friend.timer'], self.ran)
            bf.unschedule()
            self.assertFalse((units / 'beacon-friend.timer').exists())

    def test_cron_when_there_is_no_user_systemd(self):
        self.systemd_rc = 1
        with mock.patch.object(bf.sys, 'platform', 'linux'), mock.patch.object(bf.shutil, 'which', return_value='/x'):
            self.assertIn('crontab', bf.schedule())
            bf.schedule()   # twice: still one line
            self.assertEqual(sum('beacon-friend' in x for x in self.crontab.splitlines()), 1)
            self.assertTrue(self.crontab.startswith('MAILTO=x'))
            bf.unschedule()
            self.assertNotIn('beacon-friend', self.crontab)
            self.assertIn('MAILTO=x', self.crontab)


    def test_a_hung_scheduler_does_not_freeze_install_or_uninstall(self):
        def hang(cmd, **kw):
            self.assertIn('timeout', kw)   # every scheduler call has a limit (task 2092)
            raise subprocess.TimeoutExpired(cmd, kw['timeout'])
        with mock.patch.object(bf.subprocess, 'run', hang), mock.patch.object(bf.sys, 'platform', 'darwin'), \
                mock.patch.object(bf, 'SETTINGS', self.home / 'settings.json'), \
                mock.patch.object(bf, 'BACKUP', self.home / 'settings.json.before-beacon-friend'):
            config = mock.patch.object(bf, 'CONFIG', self.home / 'bf' / 'config.json')
            with mock.patch.object(bf, 'send', return_value=0), mock.patch.object(bf, 'wrap_statusline', return_value='x'), \
                    config, contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(bf.install('http://x', 'tok', no_schedule=False), 1)
            self.assertIn('schedule failed', out.getvalue())
            with mock.patch.object(bf, 'unwrap_statusline') as unwrap, config, contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(bf.uninstall(), 1)
            unwrap.assert_called_once()
            self.assertIn('may not be fully removed', out.getvalue())
            self.assertFalse((self.home / 'Library' / 'LaunchAgents' / f'{bf.LABEL}.plist').exists())   # cleanup went on
            self.assertFalse((self.home / 'bf').exists())   # the token is gone even so

    def test_a_hung_user_systemd_falls_back_to_crontab(self):
        def run(cmd, **kw):
            self.assertIn('timeout', kw)
            if cmd[:2] == ['systemctl', '--user']:
                raise subprocess.TimeoutExpired(cmd, kw['timeout'])
            return subprocess.CompletedProcess(cmd, 0, '', '')
        with mock.patch.object(bf.subprocess, 'run', side_effect=run) as r, mock.patch.object(bf.sys, 'platform', 'linux'), \
                mock.patch.object(bf.os, 'name', 'posix'), mock.patch.object(bf.shutil, 'which', return_value='/bin/systemctl'):
            self.assertEqual(bf.schedule(), 'crontab line (every minute)')
        self.assertEqual(r.call_args_list[-1].args[0], ['crontab', '-'])

class Imports(unittest.TestCase):
    def test_repo_modules_never_shadow_the_standard_library(self):
        # the reporter puts hub/ and collector/ first on sys.path on a friend's machine
        names = {f[:-3] for d in ('hub', 'collector') for f in os.listdir(os.path.join(ROOT, d)) if f.endswith('.py')}
        stdlib = getattr(sys, 'stdlib_module_names', sys.builtin_module_names)   # the full list is 3.10+ (CI)
        self.assertEqual(names & set(stdlib), set())

    def test_the_reporter_and_what_it_imports_parse_on_python_3_9(self):
        import ast
        for path in [SCRIPT, *(os.path.join(ROOT, d, m + '.py') for d, m in
                               (('collector', 'collect'), ('collector', 'live'), ('hub', 'pricing')))]:
            with open(path, encoding='utf-8') as f:
                self.assertTrue(ast.parse(f.read(), path, feature_version=(3, 9)).body, path)  # newer syntax raises


class Shell(unittest.TestCase):
    def test_wrapped_status_line_runs_in_bash_else_sh(self):
        with mock.patch.object(bf.shutil, 'which', return_value='/usr/bin/bash'):
            self.assertEqual(bf.shell_for('echo hi'), ['/usr/bin/bash', '-c', 'echo hi'])
        with mock.patch.object(bf.shutil, 'which', return_value=None):
            self.assertEqual(bf.shell_for('echo hi'), ['/bin/sh', '-c', 'echo hi'])
        with mock.patch.object(bf.os, 'name', 'nt'), mock.patch.dict(bf.os.environ, {'CLAUDE_CODE_GIT_BASH_PATH': ''}):
            with mock.patch.object(bf.shutil, 'which', return_value='C:\\Windows\\System32\\bash.exe'):
                self.assertEqual(bf.shell_for('x')[0], 'cmd')   # WSL's bash: never
            with mock.patch.object(bf.shutil, 'which', return_value='C:\\Git\\usr\\bin\\bash.exe'):
                self.assertEqual(bf.shell_for('x')[0], 'C:\\Git\\usr\\bin\\bash.exe')

    def test_codex_windows_by_length(self):
        self.assertEqual(bf.codex_window({'used_percent': 5, 'window_minutes': 300}, NOW, NOW)[0], 'five_hour')
        self.assertEqual(bf.codex_window({'used_percent': 5, 'window_minutes': 10080}, NOW, NOW)[0], 'seven_day')
        self.assertIsNone(bf.codex_window('junk', NOW, NOW)[0])


if __name__ == '__main__':
    unittest.main()
