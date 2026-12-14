"""The Beacon map (web/features.json, hub/featuremap.py, task 2497): every reference resolves, every hub and client file
belongs to a feature, and the live readers read what the task agent really runs with."""
import glob
import importlib
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')  # the example settings, never the box's own
sys.path.insert(0, os.path.join(ROOT, 'hub'))

featuremap = importlib.import_module('featuremap')

with open(os.path.join(ROOT, 'web', 'features.json'), encoding='utf-8') as f:
    DOC = json.load(f)
with open(os.path.join(ROOT, 'web', 'ux-map.json'), encoding='utf-8') as f:
    PARTS = {p['id'] for p in json.load(f)['parts']}


class Features(unittest.TestCase):
    def test_ids_unique_and_areas_known(self):
        ids = [f['id'] for f in DOC['features']]
        self.assertEqual(len(ids), len(set(ids)), 'two features share an id')
        areas = {a['id'] for a in DOC['areas']}
        for f in DOC['features']:
            with self.subTest(f['id']):
                self.assertIn(f['area'], areas)
                self.assertTrue(f['title'] and f['what'], 'a feature says what it does for him')
                self.assertLessEqual(len(f['title']), 40, 'a star label is a few words')

    def test_references_resolve(self):
        for f in DOC['features']:
            for p in f.get('parts') or []:
                with self.subTest(feature=f['id'], part=p):
                    self.assertIn(p, PARTS, 'not a part in web/ux-map.json')
            for c in f.get('code') or []:
                with self.subTest(feature=f['id'], code=c):
                    self.assertTrue(os.path.exists(os.path.join(ROOT, c)), 'no such file: a rename must fix the map too')
        for c in DOC['core']:
            self.assertTrue(os.path.exists(os.path.join(ROOT, c)), c)

    def test_every_hub_and_client_file_is_on_the_map(self):
        # the point of the map: nothing in Beacon exists that the map (and so he and the agents) does not know about
        claimed = set(DOC['core']) | {c for f in DOC['features'] for c in f.get('code') or []}
        files = [os.path.relpath(p, ROOT) for p in glob.glob(os.path.join(ROOT, 'hub', '*.py'))]
        files += [os.path.relpath(p, ROOT) for p in glob.glob(os.path.join(ROOT, 'client', '*'))
                  if os.path.isfile(p) and not p.endswith('.pyc')]
        for path in sorted(files):
            with self.subTest(path):
                self.assertIn(path, claimed, 'a file no feature names: add it to a feature in web/features.json')

    def test_flow_edges_join_nodes(self):
        for f in DOC['features']:
            if not f.get('flow'):
                continue
            nodes = {n['id'] for n in f['flow']['nodes']}
            for e in f['flow']['edges']:
                with self.subTest(feature=f['id'], edge=e):
                    self.assertIn(e[0], nodes)
                    self.assertIn(e[1], nodes)


class Readers(unittest.TestCase):
    TEXT = ("MAX_RUNS_A_DAY = int(os.environ.get('TASK_AGENT_MAX_RUNS', '15'))  # a guard\n"
            "TIMEOUT = int(os.environ.get('TASK_AGENT_TIMEOUT', str(80 * 60)))\n"
            "ROUTE_MODEL = os.environ.get('TASK_AGENT_ROUTE_MODEL', 'sonnet')\n"
            "    cmd = [CLAUDE, '-p', x, '--model', ROUTE_MODEL]\n"
            "    subprocess.run([CLAUDE, '-p', 'ok', '--model', 'haiku'])\n")

    def test_code_defaults(self):
        self.assertEqual(featuremap.code_default(self.TEXT, 'MAX_RUNS_A_DAY'), '15')
        self.assertEqual(featuremap.code_default(self.TEXT, 'TIMEOUT'), '4800')
        self.assertEqual(featuremap.code_default(self.TEXT, 'ROUTE_MODEL'), 'sonnet')
        self.assertEqual(featuremap.env_name(self.TEXT, 'MAX_RUNS_A_DAY'), 'TASK_AGENT_MAX_RUNS')

    def test_worker_model_only_when_pinned(self):
        self.assertIsNone(featuremap.worker_model(self.TEXT))
        self.assertEqual(featuremap.worker_model(self.TEXT + "    run([CLAUDE, '--model', 'opus'])\n"), 'opus')

    def test_the_real_agent_reads(self):
        with open(featuremap.TASK_AGENT, encoding='utf-8') as f:
            text = f.read()
        for name in ('MAX_RUNS_A_DAY', 'TIMEOUT', 'ROUTE_MODEL'):
            with self.subTest(name):
                self.assertIsNotNone(featuremap.code_default(text, name), 'client/task-agent changed shape: fix the reader')

    def test_units_beat_the_code_default(self):
        with tempfile.TemporaryDirectory() as d:
            for n in ('task-agent', 'task-agent-2'):
                with open(os.path.join(d, n + '.service'), 'w', encoding='utf-8') as f:
                    f.write('[Service]\nEnvironment=TASK_AGENT_MAX_RUNS=100000\nEnvironment=TASK_AGENT_WEEK_PCT=100\n')
            m = featuremap.FeatureMap(Store(), units=lambda: d)
            caps = m.task_agent({}, time.time())['caps']
        self.assertIsNone(caps['runs_a_day'], 'a cap of 100000 is no cap')
        self.assertEqual(caps['runs_code_default'], '15')
        self.assertEqual(caps['week_pct'], '100')


class Store:
    def __init__(self):
        self.con = sqlite3.connect(':memory:', check_same_thread=False)
        self.con.execute('CREATE TABLE tasks (id INTEGER, status TEXT, tags TEXT, updated_at REAL)')

    def connect(self):
        return self.con


class Machines:
    def view(self):
        return {'machines': [{'machine': 'home', 'online': True, 'jobs': [
            {'name': 'task-agent', 'status': 'ok', 'last_run': 1}, {'name': 'task-agent-2', 'status': 'failed', 'last_run': 2},
            {'name': 'answer-dispatcher', 'status': 'ok', 'last_run': 3},
            {'name': 'tasks-sweep', 'status': 'ok', 'last_run': 4}]}]}


class View(unittest.TestCase):
    def test_live_state(self):
        store = Store()
        old = time.time() - 72 * 3600
        store.con.executemany('INSERT INTO tasks VALUES (?, ?, ?, ?)', [
            (1, 'doing', '["claude"]', old), (2, 'doing', '["claude", "awaiting-merge"]', old),
            (3, 'todo', '["claude"]', old), (4, 'todo', '["claude", "parked"]', old), (5, 'doing', '[]', old)])
        v = featuremap.FeatureMap(store, Machines(), units=lambda: '').view()
        by = {f['id']: f for f in v['features']}
        live = by['agent-tasks']['live']
        self.assertEqual(live['tasks'], {'queue': 1, 'agent_doing': 2, 'stuck': 1, 'stuck_all': 2, 'stuck_hours': 48})
        self.assertEqual(live['workers']['count'], 2)
        self.assertEqual(live['workers']['bad'], 1)
        self.assertEqual(by['agent-tasks']['state'], 'bad')
        self.assertEqual(by['answers-resume']['state'], 'ok')
        self.assertEqual(by['task-sweep']['state'], 'warn', 'the sweep job runs, yet work sits stuck: not green')
        self.assertEqual(by['endings']['state'], 'missing', 'a job no machine reports reads as gone, not fine')
        self.assertEqual(by['search']['state'], 'unwatched')
        self.assertFalse(by['money']['used']['measured'], 'no parts: "not measured", never "unused"')
        self.assertEqual(v['mapped'], 1)

    def test_labs_rows(self):
        rows = featuremap.FeatureMap(Store(), units=lambda: '').labs()
        self.assertEqual(rows['kind'], 'items')
        self.assertEqual(rows['count'], len(DOC['features']))


if __name__ == '__main__':
    unittest.main()
