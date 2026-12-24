"""scripts/demo.py's made-up data on a throwaway hub (scripts/layout_check.py): what the UI review's states draw.

normal (--usage): every page that has a write API shows data; stale (--usage --stale): the collectors went quiet
hours ago and a source fails.
"""
import datetime
import http.client
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))

demo = importlib.import_module('demo')  # scripts/ is no package: imported once it is on the path
layout_check = importlib.import_module('layout_check')
ui_review = importlib.import_module('ui_review')
throwaway_hub, STUB_LOG, STUBS = layout_check.throwaway_hub, layout_check.STUB_LOG, layout_check.STUBS
interleaved, narrowed = ui_review.interleaved, ui_review.narrowed


def reader(hub, env):
    port = urllib.parse.urlsplit(hub).port

    def get(path):
        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=30)
        try:
            conn.request('GET', path, headers={'Authorization': 'Bearer ' + env['TASKS_TOKEN']})
            r = conn.getresponse()
            if r.status != 200:
                raise AssertionError(f'{path}: HTTP {r.status}')
            return json.load(r)
        finally:
            conn.close()
    return get


class TestHubThatKnowsHim(unittest.TestCase):
    def start(self, **env):
        return subprocess.run([sys.executable, os.path.join(ROOT, 'scripts', 'hub_as_him.py')], capture_output=True, text=True,
                              timeout=60, check=False,
                              env={**os.environ, 'HUB_LOOPS': '0', 'USAGE_PORT': str(layout_check.free_port()), **env})

    def test_it_never_starts_on_a_real_database(self):
        with tempfile.TemporaryDirectory(prefix='beacon-layout-') as tmp, tempfile.TemporaryDirectory() as real:
            db = os.path.join(real, 'usage.db')
            os.symlink(db, os.path.join(tmp, 'linked.db'))
            dots = os.path.join(tmp, '..', os.path.basename(real), 'usage.db')
            for folder, path in ((tmp, db), ('', db), (real, db), (tmp, dots), (tmp, os.path.join(tmp, 'linked.db')), (tmp, '')):
                with self.subTest(folder=folder, db=path):
                    r = self.start(LAYOUT_TMP=folder, USAGE_DB=path)
                    self.assertEqual(r.returncode, 1)
                    self.assertIn('only on the throwaway database', r.stderr)
            self.assertEqual(os.listdir(real), [])

    def test_only_his_device_is_him(self):
        with throwaway_hub(him=True) as (hub, _):
            def add(**headers):
                conn = http.client.HTTPConnection('127.0.0.1', urllib.parse.urlsplit(hub).port, timeout=30)
                self.addCleanup(conn.close)
                conn.request('POST', '/api/tasks', json.dumps({'title': 'Water the plants', 'project': 'snow-game'}),
                             {'Content-Type': 'application/json', **headers})
                return conn.getresponse().status
            self.assertEqual(add(**{'X-Forwarded-For': '100.64.0.99'}), 201)
            self.assertEqual(add(**{'X-Forwarded-For': '100.64.0.98'}), 401)
            self.assertEqual(add(), 401)


class TestDemoData(unittest.TestCase):
    def test_normal_fills_every_collector_page(self):
        with throwaway_hub(seed=['--usage']) as (hub, env):
            get = reader(hub, env)
            machines = {m['machine']: m for m in get('/api/machines')['machines']}
            for box in demo.boxes():
                self.assertTrue(machines[box]['online'], box)
                self.assertTrue(machines[box]['jobs'], box)
                self.assertEqual(machines[box]['problems'], [], box)
            ai = get('/api/ai')
            self.assertEqual(ai['total']['jobs'], 2)
            self.assertTrue(all(j['measured'] and j['runs'] for j in ai['jobs']))
            live = [s for m in get('/api/live')['machines'] for s in m['sessions']]
            self.assertEqual({s['state'] for s in live}, {'working', 'waiting', 'idle'})
            self.assertTrue(get('/api/buildlog')['games'])
            self.assertEqual(len(get('/api/notify')['notices']), len(demo.notices(stale=False)))
            self.assertFalse(get('/api/outcomes')['stale'])
            week = get(f'/api/range?from={datetime.date.today() - datetime.timedelta(days=6)}&to={datetime.date.today()}')
            self.assertGreater(len(week['sessions']), 20)
            self.assertEqual(len(week['by_machine']), len(demo.boxes()))

    def test_stale_reads_as_quiet_hours_ago(self):
        with throwaway_hub(seed=['--usage', '--stale']) as (hub, env):
            get = reader(hub, env)
            machines = {m['machine']: m for m in get('/api/machines')['machines']}
            for box in demo.boxes():
                self.assertFalse(machines[box]['online'], box)
                self.assertTrue(machines[box]['jobs'], box)  # the last scan's jobs stay, none of them "gone"
                self.assertNotIn('gone', {j['status'] for j in machines[box]['jobs']}, box)
            self.assertEqual(machines[demo.box_of(demo.FAILS)]['failing'], 1)  # said on its job, once
            self.assertEqual(len(get('/api/notify')['notices']), len(demo.notices(stale=True)))
            self.assertFalse(any(m['sessions'] for m in get('/api/live')['machines']))
            self.assertTrue(get('/api/outcomes')['stale'])
            sources = {x['name']: x for x in get('/api/rank')['sources']}
            self.assertFalse(sources['App Store']['ok'])
            self.assertTrue(sources['Roblox']['ok'])

    def test_boxes_are_the_example_settings(self):
        with open(demo.EXAMPLE, encoding='utf-8') as f:
            example = json.load(f)['machines']
        self.assertTrue(demo.boxes())
        self.assertLessEqual(set(demo.boxes()), set(example))

    def test_stale_only_ages_a_throwaway_database(self):
        out = subprocess.run([sys.executable, '-c', 'import demo; demo.age("/var/lib/beacon/usage.db", 60)'],
                             cwd=os.path.join(ROOT, 'scripts'), capture_output=True, text=True, check=False)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn('throwaway', out.stderr)

    def test_usage_never_writes_to_the_default_hub(self):
        env = {k: v for k, v in os.environ.items() if k != 'HUB'}
        for hub in (None, demo.DEFAULT_HUB):
            out = subprocess.run([sys.executable, 'demo.py', '--usage'], cwd=os.path.join(ROOT, 'scripts'),
                                 env={**env, 'TASKS_TOKEN': 'x', 'USAGE_TOKEN': 'x', **({'HUB': hub} if hub else {})},
                                 capture_output=True, text=True, check=False, timeout=30)
            self.assertNotEqual(out.returncode, 0, hub)
            self.assertIn('throwaway hub', out.stderr, hub)

    def test_a_capped_review_covers_every_state(self):
        sizes = {'empty': (13, 2), 'full': (15, 2), 'normal': (13, 1), 'stale': (7, 1)}
        todo = [{'state': state, 'page': f'/p{i}', 'look': f'look{j}'}
                for state, (pages, looks) in sizes.items() for i in range(pages) for j in range(looks)]
        first = interleaved(todo)[:60]
        for state, (pages, _) in sizes.items():
            self.assertEqual(len({g['page'] for g in first if g['state'] == state}), pages, state)
        self.assertEqual(len(interleaved(todo)), len(todo))

    def test_only_narrows_a_states_own_pages(self):
        self.assertEqual(narrowed(['--looks', 'paper-en'], None), '')
        self.assertEqual(narrowed(['--looks', 'paper-en'], ['/ai']), '/ai')
        self.assertEqual(narrowed(['--pages', '/ai,/team', '--probe'], ['/team', '/tasks']), '/team')
        self.assertEqual(narrowed(['--pages', '/ai,/team'], None), '/ai,/team')
        self.assertIsNone(narrowed(['--pages', '/ai'], ['/tasks']))
        self.assertEqual(narrowed([], ['/ai; rm -rf ~']), '')  # only page names reach the browser
        self.assertEqual(ui_review.own_flags(['--looks', 'x', '--pages', '/ai', '--probe']), ['--looks', 'x', '--probe'])


def files(folder):
    return {os.path.join(d, f) for d, _, fs in os.walk(folder) for f in fs}


class TestThrowawayHub(unittest.TestCase):
    def test_nothing_real_is_read_written_or_called(self):
        data = files(os.path.join(ROOT, 'data'))
        with throwaway_hub() as (hub, env):
            tmp = os.path.dirname(env['USAGE_DB']) + os.sep
            get = reader(hub, env)
            self.assertEqual(get('/api/outreach')['leads'], [])  # not the box's own lists
            get('/api/machines')
            for name in STUBS:  # every program that leaves the box is a stub here
                self.assertTrue(shutil.which(name, path=env['PATH']).startswith(tmp), name)
            for k in ('TITLES_CLAUDE', 'LABS_CLAUDE', 'RULES_CLAUDE', 'OUTREACH_BRAIN', 'OUTREACH_PROJECTS',
                      'OUTREACH_LOGOS', 'LOGINS_DIR', 'BRAIN_DIR', 'CORPUS_DIR', 'CORPUS_DB', 'GBRAIN_BIN', 'BEACON_CONFIG'):
                self.assertTrue(env[k].startswith(tmp), k)
            with open(env['BEACON_CONFIG'], encoding='utf-8') as f:
                config = json.load(f)
            for key, path in config['paths'].items():
                self.assertTrue(path.startswith(tmp), key)
            self.assertNotIn('node_exporter', json.dumps(config['machines']))  # /machines would ask that address
            log, end = os.path.join(tmp, STUB_LOG), time.time() + 15
            while time.time() < end and not os.path.exists(log):  # the sign-in watch's ssh, at start
                time.sleep(0.2)
            with open(log, encoding='utf-8') as f:
                called = {line.split()[0] for line in f}
            self.assertIn('ssh', called)
            self.assertIn('tailscale', called)
        self.assertEqual(files(os.path.join(ROOT, 'data')), data)


if __name__ == '__main__':
    unittest.main()
