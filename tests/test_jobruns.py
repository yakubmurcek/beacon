"""Every job's last runs (hub/jobruns.py, collector/runs.py): read from what a machine keeps, secrets hidden before
they leave it, kept small, readable only by the owner or the token, and one plain sentence on what broke."""
import http.client
import importlib
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')  # the example settings, never the box's own
sys.path[:0] = [os.path.join(ROOT, 'hub'), os.path.join(ROOT, 'collector')]

collect = importlib.import_module('collect')
featuremap = importlib.import_module('featuremap')
host = importlib.import_module('host')
jobruns = importlib.import_module('jobruns')
machines = importlib.import_module('machines')
runs = importlib.import_module('runs')
server = importlib.import_module('server')

# built from parts, so no scanner takes a test for a leaked key
SECRETS = ['sk-' + 'ant-api03-' + 'aB3' * 12, 'gh' + 'p_' + 'aB3d' * 9, 'github_' + 'pat_' + 'aB3d_' * 9,
           'xo' + 'xb-123456789012-abcdEFGH', 'AK' + 'IA' + 'ABCDEFGH12345678', 'AI' + 'za' + 'aB3d5' * 7,
           'glp' + 'at-' + 'aB3d5' * 4, '12345678' + '90:' + 'aB3d5' * 7,
           'ey' + 'JhbGciOiJIUzI1.' + 'eyJzdWIiOiIxMjM0.' + 'c2lnbmF0dXJl', 'ap' + 'ify_api_' + 'aB3d5' * 6,
           'sk_' + 'live_' + 'aB3d5' * 5, '0123456789abcdef' * 4]


class Hide(unittest.TestCase):
    def test_every_kind_of_key_is_hidden(self):
        for s in SECRETS:
            with self.subTest(s[:6]):
                out = jobruns.hide(f'call failed with {s} at step 3')
                self.assertNotIn(s, out)
                self.assertTrue(out.startswith('call failed with ') and out.endswith(' at step 3'), out)
                if collect.redact(s) != s:
                    self.assertNotIn(s, jobruns.hide(s), 'whatever the collector masks in prompts is hidden here')

    def test_a_named_secret_a_login_in_a_link_and_a_header(self):
        for text, secret in [('PASSWORD=hunter2 next', 'hunter2'), ('{"api_key": "short1", "n": 2}', 'short1'),
                             ('db_password: "two words"', 'two words'), ('https://me:pa55@example.com/x', 'pa55'),
                             ('Authorization: Bearer abc.def-123', 'abc.def-123'),
                             ('curl -H "Bearer abcd1234efgh"', 'abcd1234efgh'), ('run --token abc123 --fast', 'abc123'),
                             ('SOME_SERVICE_TOKEN=x1y2', 'x1y2'), ('Cookie: sid=1', 'sid=1')]:
            with self.subTest(text):
                self.assertNotIn(secret, jobruns.hide(text))

    def test_shapes_a_reviewer_got_through(self):
        """Each text and what must not be left of it (PR review, 2026-12-23)."""
        hook = 'https://hooks.' + 'slack.com/services/'
        for text, secrets in [
                ('Authorization: Basic ' + 'dXNlcjpwYXNz', ['dXNlcjpwYXNz']),
                ('authorization: Bearer ' + 'abcdefghij', ['abcdefghij']),
                ('> Authorization: Digest username="me", response="abcd"', ['me"', 'abcd']),
                ('sent Bearer ' + 'abcdefghij' + ' to it', ['abcdefghij']),
                ("{'Authorization': b'Basic " + "dXNlcjpwYXNz'}", ['dXNlcjpwYXNz']),
                (r'{\"authorization\": \"Bearer ' + r'abcdefghij\"}', ['abcdefghij']),
                ('Cookie: a=1; session=' + 'qwertz; last=2', ['a=1', 'qwertz', 'last=2']),
                ('Set-Cookie: a="1"; session=' + 'qwertz', ['qwertz']),
                ('Cookie: "a=1"; session=' + 'qwertz', ['a=1', 'qwertz']),
                ("curl -H 'Cookie: a=1; sid=" + "qwertz' x", ['qwertz']),
                ('OPENAI_KEY=' + 'short', ['short']), ('key=' + 'short', ['short']), ('GITHUB_PAT=' + 'short', ['short']),
                ('API_KEY_2=' + 'short', ['short']), ('session=' + 'qwertz', ['qwertz']), ('PASS=' + 'ab,cd&ef', ['cd', 'ef']),
                (r'\"token\": \"' + r'short\"', ['short']), ('password="cut ' + 'off here', ['cut', 'off here']),
                ('curl -u me:' + 'hunter2 https://x.example', ['hunter2']), ('curl -sume:' + 'hunter2', ['hunter2']),
                ('curl --user "me:' + 'two words" x', ['two', 'words']), ('curl --user=me:' + 'hunter2', ['hunter2']),
                ('run --password "' + 'two words" x', ['two', 'words']), ('run --api_key ' + 'short', ['short']),
                ('post ' + hook + 'T000/B000/' + 'abcdef failed', ['T000', 'B000', 'abcdef']),
                ('post https://chat.example/api/webhooks/12/' + 'abcdef', ['abcdef']),
                ('clone https://' + 'x1y2z3@git.example/a', ['x1y2z3']), ('https://me:p@' + 'ss@git.example', ['ss@']),
                ('get https://api.example/bot' + '12345678' + '90:' + 'aB3d5' * 7 + '/send', ['aB3d5']),
                ('abcdefghijklmnop' * 2 + '1234 refused', ['abcdefghijklmnop'])]:
            with self.subTest(text):
                out = jobruns.hide(text)
                for x in secrets:
                    self.assertNotIn(x, out)
                self.assertEqual(jobruns.hide(out), out, 'hidden twice (on the machine, then on the hub) reads the same')

    def test_a_private_key_without_its_first_lines(self):
        end = '-----END ' + 'RSA PRIVATE KEY-----'
        body = ['MIIabcDEF/ghi+' + 'jklMNO12' * 6, 'QWE/rty+' + 'uioPAS34' * 7, 'zxC/vb==']
        out = jobruns.hide('\n'.join([*body, end, 'login failed']))
        self.assertEqual(out, '[hidden]\nlogin failed')
        self.assertEqual(jobruns.hide('\n'.join(['job started', body[0], '', end])), 'job started\n[hidden]')
        self.assertNotIn('MII', jobruns.hide('\n'.join(body[:1])), 'neither end is there')
        self.assertEqual(jobruns.hide(r'{"k": "MIIabc\nzxC==\n' + end + r'\n"} failed'), '[hidden]' + r'\n"} failed')

    def test_a_private_key_block_goes_whole(self):
        block = '-----BEGIN ' + 'OPENSSH PRIVATE KEY-----\nabc\ndef\n-----END ' + 'OPENSSH PRIVATE KEY-----'
        self.assertEqual(jobruns.hide(f'a\n{block}\nb'), 'a\n[hidden]\nb')
        self.assertNotIn('abc', jobruns.hide(block[:45]), 'a block cut in the middle too')

    def test_mail_addresses(self):
        self.assertEqual(jobruns.hide('sent to some.one+x@mail.example.com.'), 'sent to [mail address].')
        self.assertEqual(jobruns.hide('root@devbox alarm@backup.service failed'), 'root@devbox alarm@backup.service failed')

    def test_a_hostile_line_does_not_hang_the_collector(self):
        end = '-----END ' + 'PRIVATE KEY-----'
        for bit in ('a', 'a@', 'token_', 'a-', '-', 'x.', '"', '--key ', 'ab1', 'key="', 'key="\\', 'key=\\"', 'cookie: ',
                    'Bearer ', 'basic a', '-u ', '-u a', 'curl -s', '-ssss', 'http://a', 'http://a/webhooks', 'http://a/b/',
                    '-----BEGIN ', '-----BEGIN PRIVATE KEY-----', end, 'aB3/\n', '\n', end + '\n', 'aB3\n' + end, '\\', ' '):
            with self.subTest(bit):
                start = time.process_time()
                jobruns.hide((bit * 200_000)[:200_000])
                jobruns.hide('\n'.join([(bit * 500)[:500]] * 200))
                self.assertLess(time.process_time() - start, 2)

    def test_ordinary_words_stay(self):
        for text in ('could not push tag archive/some-site-card-refresh-de045bba', 'unit example-nightly@one.service failed',
                     'preview-of-a-really-long-branch-name-in-words is up', '14 mails, none missing from the corpus',
                     'token refreshed', 'Basic checks passed', "KeyError: 'id'", 'oauth: invalid_grant', 'exited, code=1',
                     '/srv/data/projects/example/reports/of/the/last/week is not mounted'):
            self.assertEqual(jobruns.hide(text), text)


class Plain(unittest.TestCase):
    def test_known_causes(self):
        for why, words in [("cannot open 'pool': no such pool", 'disk it writes to'),
                           ('OSError: No space left on device', 'disk is full'), ('HTTP 401', 'sign in again'),
                           ('answered 429', 'too often'), ('curl: (6) Could not resolve host: x', 'no network'),
                           ('Error: getaddrinfo ENOTFOUND host', 'no network'), ('code: ENOTFOUND', 'no network'),
                           ("ModuleNotFoundError: No module named 'x'", 'program it needs'),
                           ("FileNotFoundError: [Errno 2] '/x'", 'It stopped with: FileNotFoundError'),
                           ('curl: (7) Failed to connect to 127.0.0.1 port 1', 'did not answer'),
                           ('page.goto: Timeout 30000ms exceeded', 'too long'),
                           ('bash: foo: command not found', 'program it needs'),
                           ('without `workflow` scope', 'one more permission'), ('Permission denied (publickey)', 'SSH key'),
                           ('ERROR: site: could not push tag archive/x: To…', 'push to the git server did not go through'),
                           ('answered 503', 'error of its own'), ('Report is not available yet', 'not published yet')]:
            with self.subTest(why):
                self.assertIn(words, jobruns.plain(why))

    def test_the_log_answers_when_the_failure_line_does_not(self):
        self.assertIn('did not answer', jobruns.plain('pause library failed',
                                                         ['curl: Failed to connect to x', 'pause library failed']))
        self.assertIn('too long', jobruns.plain('Target page has been closed',
                                                ["x: Failed with result 'timeout'.", 'Target page has been closed']))

    def test_an_unknown_cause_is_quoted_and_a_missing_one_admitted(self):
        self.assertEqual(jobruns.plain('canaries red'), 'It stopped with: canaries red')
        for nothing in (None, '', 'last result 0x1', 'last exit code 1'):
            self.assertEqual(jobruns.plain(nothing), 'It ended with an error and wrote no reason.')
        self.assertEqual(jobruns.plain('its web container keeps restarting (9 times)'),
                         'Its web container keeps restarting (9 times).')
        self.assertEqual(jobruns.plain('{"at": 1.5, "steps": {"check": "ok", "canaries": "red"}}'),
                         'It stopped with: canaries red')

    def test_reason_skips_noise(self):
        chrome = '[1:2:1222/184032.5:INFO:chrome/x.cc:212] Garbage collection failed'
        self.assertEqual(jobruns.reason(['it broke: error 5', chrome, '}']), 'it broke: error 5')
        self.assertIsNone(jobruns.reason([chrome]))
        self.assertEqual(jobruns.reason(['  "message": "run did not succeed, FAILED"']), 'run did not succeed, FAILED')


def entry(t, mid=None, text='', inv='a' * 32):
    who = {'INVOCATION_ID': inv} if mid else {'_SYSTEMD_INVOCATION_ID': inv}
    return {'_SOURCE_REALTIME_TIMESTAMP': str(int(t * 1e6)), 'MESSAGE': text, **who, **({'MESSAGE_ID': mid} if mid else {})}


class OldPython(unittest.TestCase):
    def test_what_a_collector_imports_reads_on_python_3_9(self):
        """`str | None` in a signature stops 3.9 at import, and with it the whole collector of that machine."""
        for path in ('hub/jobruns.py', 'collector/runs.py'):
            with open(os.path.join(ROOT, path), encoding='utf-8') as f:
                self.assertIn('\nfrom __future__ import annotations', f.read(), path)


class Journal(unittest.TestCase):
    def test_runs_with_start_length_result_and_hidden_log(self):
        good, bad, now = 'b' * 32, 'c' * 32, 'd' * 32
        got = runs.from_journal([
            entry(90, None, 'the tail of an older run'),
            entry(100, runs.STARTING, inv=good), entry(101, None, 'did it', good), entry(103, runs.ENDED, inv=good),
            entry(103, runs.STARTED, inv=good), entry(200, runs.STARTING, inv=bad), entry(201, None, 'token=abc1 error: no', bad),
            entry(204, runs.FAILED, "x: Failed with result 'exit-code'.", bad),
            entry(204, runs.JOB_FAILED, 'Failed to start x', bad),
            entry(300, runs.STARTING, inv=now)])
        self.assertEqual([(r['id'], r['at'], r['seconds'], r['ok']) for r in got],
                         [('b' * 12, 100, 3.0, True), ('c' * 12, 200, 4.0, False), ('d' * 12, 300, None, None)])
        self.assertEqual(got[0]['lines'], ['did it'])
        self.assertEqual(got[1]['why'], 'token=[hidden] error: no')
        self.assertNotIn('abc1', json.dumps(got))

    def test_binary_and_coloured_output_reads_as_text(self):
        self.assertEqual(runs.said(list('\x1b[31mčau\x1b[0m'.encode())), 'čau')

    def gather(self, cache, jobs, now):
        read = []
        with mock.patch.object(runs, 'journal', lambda u: read.append(u) or [entry(5, runs.STARTING), entry(6, runs.ENDED)]):
            runs.gather(cache, jobs, now)
        return read

    def test_failed_jobs_first_a_few_a_scan_and_never_the_same_run_twice(self):
        def j(n, state='ok', last=1):
            return {'id': f'systemd:{n}', 'name': n, 'state': state, 'own': True, 'last_run': last, 'last_start': last}
        jobs = [j(f'j{i}') for i in range(runs.PER_SCAN + 3)] + [j('broken', 'failed'), j('x.socket')]
        cache = {}
        first = self.gather(cache, jobs, 1000)
        self.assertEqual((first[0], len(first)), ('broken.service', runs.PER_SCAN))
        self.assertEqual(len(self.gather(cache, jobs, 1120)), 4, 'the rest next time, the socket never')
        self.assertEqual(self.gather(cache, jobs, 1240), [], 'nothing ran since')
        cache['runs_out'] = {}
        jobs[-2]['last_run'] = 2
        self.assertEqual(self.gather(cache, jobs, 1300), [], 'read again after EVERY seconds at the soonest')
        self.assertEqual(self.gather(cache, jobs, 5000), ['broken.service'])
        self.assertEqual(cache['runs_out'], {}, 'its run was sent already')


class Observed(unittest.TestCase):
    """launchd and Windows keep no history: a run is written down when its counter or start time moves."""
    def test_a_run_when_the_mark_moves_with_what_the_log_gained(self):
        with tempfile.TemporaryDirectory() as d:
            log, cache = os.path.join(d, 'l.log'), {}
            with open(log, 'w') as f:
                f.write('old line\n')

            def seen(mark, at, ok):
                cache['runs_out'] = {}
                runs.observe(cache, 'a', {'mark': mark, 'at': at, 'ok': ok, 'why': None if ok else 'last exit code 1'}, log)
                return (cache['runs_out'].get('a') or [None])[0]
            self.assertEqual(seen(3, 100, True)['lines'], ['old line'])
            self.assertIsNone(seen(3, 100, True))
            with open(log, 'a') as f:
                f.write('error: the new one\n')
            r = seen(4, 200, False)
            self.assertEqual((r['at'], r['ok'], r['why'], r['lines'], r['seconds']),
                             (200, False, 'error: the new one', ['error: the new one'], None))
            self.assertEqual(seen(5, 300, False)['why'], 'last exit code 1')

    def test_a_windows_task(self):
        row = {'name': '\\Copy', 'state': 'Ready', 'code': 1, 'last': 50, 'next': 99, 'run': 'conhost.exe --headless x'}
        cache = {}
        with mock.patch.object(host, 'run', lambda *a, **k: json.dumps([row])):
            host.windows_jobs(cache)
            host.windows_jobs(cache)
        self.assertEqual([(r['at'], r['ok']) for r in cache['runs_out']['Copy']], [(50, False)])


class Pending(unittest.TestCase):
    def test_runs_wait_until_the_hub_says_it_has_them(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'c.json')
            with open(path, 'w') as f:
                json.dump({'jobs_at': 1000, 'jobs': [], 'runs_out': {'a': [{'id': 'x', 'at': 1}]}}, f)
            with mock.patch.object(host, 'versions', dict):
                self.assertIn('job_runs', host.report(path, now=1001))
                self.assertIn('job_runs', host.report(path, now=1002), 'not taken yet: sent again')
                runs.sent(path)
                self.assertNotIn('job_runs', host.report(path, now=1003))


def unit(name='a', status='ok', kind='timer', **kw):
    return {'machine': 'box', 'name': name, 'kind': kind, 'status': status, 'why': None, 'bad_since': None, **kw}


def ran(i, ok=True, lines=('x',), **kw):
    return {'id': f'r{i}', 'at': i, 'seconds': 1, 'ok': ok, 'why': 'error: no' if ok is False else None,
            'lines': list(lines), **kw}


class Store(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = jobruns.JobRuns(os.path.join(self.dir.name, 'job-runs'))

    def test_newest_first_at_most_twenty(self):
        self.store.save('box', {'a': [ran(i) for i in range(15)]})
        self.store.save('box', {'a': [ran(i) for i in range(10, 30)]})
        got = self.store.view('job', [unit()])
        self.assertEqual([r['at'] for r in got['runs']], list(range(29, 9, -1)))
        self.assertEqual((got['failing_since'], got['plain']), (None, None))

    def test_a_log_is_capped_and_says_so(self):
        self.store.save('box', {'a': [ran(1, lines=[f'line {i} ' + 'y' * 900 for i in range(500)])]})
        got = self.store.log([unit()], self.store.view('job', [unit()])['runs'][0]['id'])
        self.assertTrue(got['cut'])
        self.assertLessEqual(len('\n'.join(got['lines'])), jobruns.MAX_BYTES)
        self.assertTrue(got['lines'][-1].startswith('line 499'), 'the end is kept, where it broke')

    def test_the_hub_hides_again(self):
        self.store.save('box', {'a': [ran(1, False, ['password=hunter2']) | {'why': 'PASSWORD=hunter2'}]})
        with open(os.path.join(self.store.folder, os.listdir(self.store.folder)[0])) as f:
            self.assertNotIn('hunter2', f.read())

    def test_failing_since_reaches_back_to_the_first_failure(self):
        self.store.save('box', {'a': [ran(1), ran(2, False), ran(3, False), ran(4, None)]})
        got = self.store.view('job', [unit(status='failed', bad_since=3)])
        self.assertEqual((got['failing_since'], got['plain']), (2, 'It stopped with: error: no'))

    def test_a_job_fine_now_is_not_failing_whatever_ran_before(self):
        self.store.save('box', {'a': [ran(1, False)]})
        self.assertIsNone(self.store.view('job', [unit()])['plain'])

    def test_failing_before_any_run_was_recorded(self):
        got = self.store.view('job', [unit(status='failed', why='no such pool', bad_since=7)])
        self.assertEqual((got['runs'], got['failing_since']), ([], 7))
        self.assertIn('disk', got['plain'])
        self.assertIn('No run recorded yet', got['note'])

    def test_a_log_only_through_its_own_job(self):
        self.store.save('box', {'a': [ran(1)], 'b': [ran(1)]})
        rid = self.store.view('job', [unit('b')])['runs'][0]['id']
        self.assertIsNone(self.store.log([unit('a')], rid))
        self.assertIsNone(self.store.log([unit('a')], '../../etc/passwd'))
        self.assertEqual(self.store.log([unit('b')], rid)['lines'], ['x'])

    def test_garbage_is_dropped_not_stored(self):
        self.store.save('box', {'a': [None, 5, {'id': '../x', 'at': 1}, {'id': 'ok1'}, {'id': 'ok2', 'at': 'soon'}], 'b': 'no'})
        self.store.save('box', ['no'])
        self.assertEqual(self.store.view('job', [unit()])['runs'], [])

    def test_a_job_long_gone_is_pruned(self):
        self.store.save('box', {'a': [ran(1)]})
        self.store.prune(time.time() + jobruns.OLD_SEC - 60)
        self.assertEqual(len(os.listdir(self.store.folder)), 1)
        self.store.prune(time.time() + jobruns.OLD_SEC + 60)
        self.assertEqual(os.listdir(self.store.folder), [])


REGISTRY = {'workflow': [
    {'name': 'copy', 'machine': 'box', 'check': {'type': 'systemd', 'unit': 'copy.service'}, 'jobs': ['copy', 'copy-check']},
    {'name': 'claim', 'machine': 'box', 'check': {'type': 'cmd', 'run': 'true'}},
    {'name': 'nobody', 'machine': 'box', 'check': {'type': 'manual', 'how': 'look'}}]}
BOXES = [{'machine': 'box', 'online': True, 'state': 'bad', 'jobs': [
    {'name': n, 'kind': 'timer', 'status': s, 'why': w} for n, s, w in
    [('copy', 'ok', None), ('copy-check', 'failed', 'HTTP 401'), ('claim', 'failed', '{"steps": {"canaries": "red"}}')]]}]


class Units(unittest.TestCase):
    def names(self, job):
        got = featuremap.job_units(REGISTRY, BOXES, job, {})
        return got if got is None else [u['name'] for u in got]

    def test_every_unit_of_a_job_once(self):
        self.assertEqual(self.names('copy'), ['copy', 'copy-check'])
        self.assertEqual(self.names('claim'), ['claim'], 'a command check: the job with its own name')
        self.assertEqual(self.names('nobody'), [])
        self.assertIsNone(self.names('no-such-job'))

    def test_each_job_knows_its_workflow(self):
        """Machines asks for a job's runs by its workflow's name and counts a failing workflow once (task 2710)."""
        got = featuremap.job_owners(REGISTRY, BOXES, {})
        self.assertEqual({k[1]: (v['name'], v['jobs']) for k, v in got.items()},
                         {'copy': ('copy', 2), 'copy-check': ('copy', 2), 'claim': ('claim', 1)})

    def test_the_workflows_page_says_it_in_words(self):
        by = {j['name']: j for j in featuremap.automations(REGISTRY, BOXES, {})['jobs']}
        self.assertEqual((by['claim']['state'], by['claim']['fail']), ('bad', 'It stopped with: canaries red'))
        self.assertEqual(by['nobody']['state'], 'unwatched')


class Http(unittest.TestCase):
    """The routes answer only the owner's login or the token."""
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        store = jobruns.JobRuns(self.dir.name)
        store.save('box', {'copy': [ran(1, False, ['private words'])]})
        fm = featuremap.FeatureMap(None, mock.Mock(runs=store, view=lambda: {'machines': BOXES}))
        fm.registry = mock.Mock(read=lambda: REGISTRY)
        handler = type('H', (server.Handler,), {'featuremap': fm, 'caller': lambda self: None, 'log_message': lambda *a: None})
        self.http = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        p = mock.patch.object(server, 'TASKS_TOKEN', 'test-token')
        p.start()
        self.addCleanup(p.stop)

    def get(self, path, token=None):
        con = http.client.HTTPConnection('127.0.0.1', self.http.server_port, timeout=10)
        self.addCleanup(con.close)
        con.request('GET', path, headers={'Authorization': 'Bearer ' + token} if token else {})
        r = con.getresponse()
        return r.status, json.loads(r.read())

    def test_a_stranger_gets_nothing(self):
        for path in ('/api/job-runs?job=copy', '/api/job-runs/log?job=copy&id=x'):
            for token in (None, 'wrong'):
                status, body = self.get(path, token)
                self.assertEqual(status, 401)
                self.assertEqual(body, {'error': 'unauthorized'})

    def test_the_token_reads_runs_and_a_log(self):
        status, got = self.get('/api/job-runs?job=copy', 'test-token')
        self.assertEqual((status, got['job'], len(got['runs'])), (200, 'copy', 1))
        self.assertNotIn('private', json.dumps(got), 'the list carries no log')
        status, log = self.get(f"/api/job-runs/log?job=copy&id={got['runs'][0]['id']}", 'test-token')
        self.assertEqual((status, log['lines'], log['cut']), (200, ['private words'], False))
        self.assertAlmostEqual(log['read'], time.time(), delta=60)  # when it came, not when the run began (at)
        for unit, n in (('copy', 1), ('copy-check', 0)):  # one job asked about: never its sibling's runs
            self.assertEqual(len(self.get(f'/api/job-runs?job=copy&machine=box&unit={unit}', 'test-token')[1]['runs']), n)
        self.assertEqual(self.get('/api/job-runs?job=nope', 'test-token')[0], 404)
        self.assertEqual(self.get('/api/job-runs/log?job=copy&id=nope', 'test-token')[0], 404)


class OpenPages(unittest.TestCase):
    """/api/machines and /api/automations need no login: a failure line there is hidden too, whoever sent it."""
    def test_a_failure_line_from_an_old_collector_is_hidden(self):
        with tempfile.TemporaryDirectory() as folder:
            store = importlib.import_module('store').Store(os.path.join(folder, 'u.db'), 'Europe/Prague')
            m = machines.Machines(store, alarms=False)
            m._ts = (time.time() + 10 ** 6, {})  # no tailscale in tests
            now = time.time()
            m.save('box', {'stats': {}, 'versions': {}, 'jobs_at': now, 'jobs': [
                {'id': 'systemd:copy', 'name': 'copy', 'kind': 'timer', 'state': 'failed', 'own': True, 'last_run': now,
                 'why': 'call broke with Cookie: a=1; session=' + 'qwertz'}]})
            with m.store.connect() as con:
                con.execute('INSERT INTO live(machine, seen_at, sessions) VALUES (?, ?, ?)', ('box', now, '[]'))
            view = m.view()
            fm = featuremap.FeatureMap(None, mock.Mock(view=lambda: view))
            fm.registry = mock.Mock(read=lambda: REGISTRY, error=None)
            for name, got in (('view', view), ('machines', machines.public(view)), ('automations', fm.automations())):
                with self.subTest(name):
                    self.assertIn('call broke with', json.dumps(got), 'the failure itself still shows')
                    self.assertNotIn('qwertz', json.dumps(got))


class Once(unittest.TestCase):
    def test_a_broken_job_is_in_the_page_data_once(self):
        view = {'now': 1, 'machines': [{'machine': 'box', 'problems': ['copy keeps failing', 'main disk 95% full'],
                                        'job_problems': ['copy keeps failing'], 'drift': [], 'jobs_at': 1, 'versions': {},
                                        'jobs': [{'name': 'copy', 'status': 'failed', 'why': 'HTTP 401'}]}]}
        m = machines.public(view)['machines'][0]
        self.assertEqual((m['problems'], m['failing']), (['main disk 95% full'], 1))
        self.assertEqual(json.dumps(m).count('copy'), 1)
        self.assertEqual(m['jobs'][0]['why'], 'Its login expired or was refused: sign in again.')
        self.assertEqual(len(view['machines'][0]['problems']), 2, 'the alarms still read them all')


if __name__ == '__main__':
    unittest.main()
