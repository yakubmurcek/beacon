"""The Beacon map (web/features.json, hub/featuremap.py, task 2497): every reference resolves, every hub and client file
belongs to a feature, and the live readers read what the task agent really runs with."""
import glob
import importlib
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')  # the example settings, never the box's own
sys.path.insert(0, os.path.join(ROOT, 'hub'))

featuremap = importlib.import_module('featuremap')

with open(os.path.join(ROOT, 'web', 'features.json'), encoding='utf-8') as f:
    DOC = json.load(f)
with open(os.path.join(ROOT, 'web', 'ux-map.json'), encoding='utf-8') as f:
    PARTS = {p['id'] for p in json.load(f)['parts']}


CODE_DIRS = ('hub', 'client', 'collector', 'jobsearch')
NOT_FEATURES = {'scripts', 'tests', 'docs', 'examples'}  # dev tools, checks and samples: not something Beacon does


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

    def test_every_code_file_is_on_the_map(self):
        # the point of the map: nothing in Beacon exists that the map (and so he and the agents) does not know about.
        # Every folder that runs (hub, client, collector, jobsearch), not only two: the job-search mail sync in
        # jobsearch/ was missing from the map for a day (2026-12-15)
        claimed = set(DOC['core']) | {c for f in DOC['features'] for c in f.get('code') or []}
        files = [os.path.relpath(p, ROOT).replace(os.sep, '/')  # subfolders too
                 for d in CODE_DIRS for p in glob.glob(os.path.join(ROOT, d, '**', '*.py'), recursive=True)]
        files += [os.path.relpath(p, ROOT).replace(os.sep, '/') for p in glob.glob(os.path.join(ROOT, 'client', '*'))
                  if os.path.isfile(p) and not p.endswith('.pyc') and not p.endswith('.py')]
        for path in sorted(set(files)):
            with self.subTest(path):
                self.assertIn(path, claimed, 'a file no feature names: add it to a feature in web/features.json')

    def test_no_new_code_folder_slips_past(self):
        # a new top-level folder with Python in it must join CODE_DIRS (or be a known non-feature one)
        dirs = {d for d in os.listdir(ROOT) if os.path.isdir(os.path.join(ROOT, d)) and not d.startswith('.')
                and glob.glob(os.path.join(ROOT, d, '*.py'))}
        self.assertEqual(dirs - set(CODE_DIRS) - NOT_FEATURES, set(),
                         'a new code folder: add it to CODE_DIRS here (its files join the map) or NOT_FEATURES with why')


class RegistryStars(unittest.TestCase):
    """Everything the workflow registry runs is on the map without a hand entry (his ask, 2026-12-15)."""
    REG = '''
[[workflow]]
name = "push-a"
area = "backup"
machine = "laptop"
check = { type = "launchd", label = "com.x.push-a" }

[[workflow]]
name = "push-b"
area = "backup"
machine = "pc"
check = { type = "schtask", task = "Push B" }

[[workflow]]
name = "nightly"
area = "brain"
machine = "server"
check = { type = "systemd", unit = "nightly.service" }

[[workflow]]
name = "by-hand"
area = "brain"
check = { type = "manual" }

[[workflow]]
name = "remote"
area = "home"
machine = "pc"
check = { type = "manual" }
jobs = ["pc:Remote control*", "Night sweep"]

[[workflow]]
name = "card-upkeep"
area = "brain"
check = { type = "manual" }
jobs = ["endings-backstop"]

[[workflow]]
name = "first-run"
area = "home"
machine = "server"
check = { type = "systemd", unit = "first-run.service" }

[[workflow]]
name = "claimed"
area = "brain"
machine = "server"
check = { type = "systemd", unit = "task-agent.service" }

[[pipeline]]
name = "files"
title = "Files for you: every file lands in one place"
why = "So nothing is lost"

[[pipeline.step]]
id = "a"
workflow = "push-a"
next = ["store"]

[[pipeline.step]]
id = "store"
kind = "store"
'''

    def stars(self, jobs=None):
        import tomllib
        boxes = [{'machine': 'mac', 'online': True, 'state': 'ok', 'jobs': jobs if jobs is not None else [
            {'name': 'com.x.push-a', 'status': 'ok', 'last_run': 1}, {'name': 'Push B', 'status': 'failed'}]},
                 {'machine': 'pc', 'online': True, 'state': 'ok', 'jobs': [
                     {'name': 'Push B', 'status': 'failed'}, {'name': 'Remote control a', 'status': 'ok'},
                     {'name': 'Remote control b', 'status': 'failed'}]},
                 {'machine': 'server', 'online': True, 'state': 'ok', 'jobs': [
                     {'name': 'nightly', 'status': 'ok'}, {'name': 'first-run', 'status': 'never'}]}]
        return {s['id']: s for s in featuremap.registry_stars(tomllib.loads(self.REG), boxes, {'task-agent', 'endings-backstop'},
                                                              {'laptop': 'mac'})}

    def test_every_workflow_is_on_a_star(self):
        stars = self.stars()
        shown = {j for s in stars.values() for j in s['jobs']}
        self.assertEqual(set(stars), {'flow-files', 'jobs-backup', 'jobs-brain', 'jobs-home'})
        self.assertIn('com.x.push-a', stars['flow-files']['jobs'])   # in a pipeline: drawn there, not twice
        self.assertEqual(stars['jobs-backup']['jobs'], ['Push B'])    # a Windows task by its name
        self.assertEqual(set(stars['jobs-brain']['jobs']), {'nightly', 'by-hand'})
        self.assertNotIn('task-agent', shown)                         # a feature already shows it
        self.assertNotIn('endings-backstop', shown)                   # ... also when named only in `jobs`
        home = {(r['name'], r['status']) for r in stars['jobs-home']['jobs_live']}
        self.assertEqual(home, {('Remote control a', 'ok'), ('Remote control b', 'bad'),  # a glob, on its own box
                                ('Night sweep', 'missing'), ('first-run', 'ok')})        # 'never' = not due yet
        self.assertEqual(stars['flow-files']['title'], 'Files for you')
        for s in stars.values():
            self.assertEqual(s['area'], featuremap.AUTO_AREA)
            self.assertLessEqual(len(s['title']), 40)
        self.assertIn(featuremap.AUTO_AREA, {a['id'] for a in DOC['areas']})

    def test_states(self):
        stars = self.stars()
        self.assertEqual(stars['flow-files']['state'], 'ok')
        self.assertEqual(stars['jobs-backup']['state'], 'bad')        # a failing job colours its star
        self.assertEqual(stars['jobs-brain']['state'], 'ok')          # a manual one alone never makes it bad
        gone = self.stars(jobs=[])
        self.assertEqual(gone['flow-files']['state'], 'missing')      # the registry has it, no machine reports it

    def test_a_broken_registry_never_takes_the_map_down(self):
        class Boom:
            path = 'x'

            def read(self):
                raise ValueError('bad toml')
        fm = featuremap.FeatureMap(None)
        fm.registry = Boom()
        stars = fm.auto_stars(set())
        self.assertEqual([(x['id'], x['state']) for x in stars], [('jobs-registry', 'bad')])  # said, not silent

    def test_flow_edges_join_nodes(self):
        for f in DOC['features']:
            if not f.get('flow'):
                continue
            nodes = {n['id'] for n in f['flow']['nodes']}
            for e in f['flow']['edges']:
                with self.subTest(feature=f['id'], edge=e):
                    self.assertIn(e[0], nodes)
                    self.assertIn(e[1], nodes)


def read(path):
    with open(os.path.join(ROOT, path), encoding='utf-8') as f:
        return f.read()


def hub_tables():
    return {t for p in glob.glob(os.path.join(ROOT, 'hub', '*.py'))
            for t in re.findall(r'CREATE TABLE IF NOT EXISTS (\w+)', read(p))}


def api_routes():
    """Every GET /api route the hub serves: GET_ROUTES keys and GET_PREFIXES, read from hub/server.py."""
    text = read('hub/server.py')
    exact = re.search(r'^GET_ROUTES = \{(.*?)^\}', text, re.M | re.S).group(1)
    prefixes = re.search(r'^GET_PREFIXES = \((.*?)^\)', text, re.M | re.S).group(1)
    special = re.findall(r"url\.path == '(/api/[^']*)'", text)  # served before the route tables (the power meter)
    return (set(re.findall(r"^    '(/api/[^']*)':", exact, re.M)) | set(re.findall(r"\('(/api/[^']*)',", prefixes))
            | set(special))


class Feeds(unittest.TestCase):
    """Data Beacon makes (task 2543): a new table or API answer lands on the map in the same commit."""
    FEEDS = DOC['feeds']
    PLUMBING = DOC['plumbing']

    def test_every_table_is_a_feed(self):
        claimed = {t for f in self.FEEDS for t in f['tables']} | set(self.PLUMBING['tables'])
        for t in sorted(hub_tables()):
            with self.subTest(t):
                self.assertIn(t, claimed, 'a table no feed names: add it to a feed (or plumbing) in web/features.json')
        for t in sorted(claimed - hub_tables()):
            with self.subTest(gone=t):
                self.fail(f'{t}: no such table in hub/ any more: fix web/features.json')

    def test_every_api_route_is_a_feed(self):
        routes = api_routes()
        for r in ('/api/live', '/api/buildlog', '/api/power'):
            self.assertIn(r, routes, 'the route reader no longer reads hub/server.py: fix it')
        block = read('hub/server.py').split('GET_ROUTES = {')[1].split('\n}')[0]
        self.assertNotIn('"/api/', block, 'a double-quoted route the reader would miss: use single quotes')
        claimed = {a.partition('#')[0] for f in self.FEEDS for a in f['api']} | set(self.PLUMBING['api'])
        for r in sorted(routes):
            with self.subTest(r):
                self.assertIn(r, claimed, 'an API answer no feed names: add it to a feed (or plumbing) in web/features.json')
        for r in sorted(claimed - routes):
            with self.subTest(gone=r):
                self.fail(f'{r}: the hub serves no such route: fix web/features.json')

    def test_feed_references_resolve(self):
        ids = [f['id'] for f in self.FEEDS]
        self.assertEqual(len(ids), len(set(ids)), 'two feeds share an id')
        features = {f['id'] for f in DOC['features']}
        sources = featuremap.labs_sources(read('hub/labs.py'))
        self.assertIn('beacon_map', sources, 'the Labs source reader no longer reads hub/labs.py: fix it')
        for f in self.FEEDS:
            with self.subTest(f['id']):
                self.assertIn(f['from'], features, 'a feed is made by a feature on the map')
                self.assertTrue(f['title'] and f['what'])
                self.assertLessEqual(len(f['title']), 40)
                self.assertTrue(f['api'], 'a feed says where it is served')
                for x in f.get('labs') or []:
                    self.assertIn(x, sources, 'no such Labs source')
                for x in f.get('elsewhere') or []:
                    self.assertIn(x, featuremap.ELSEWHERE)

    def test_a_route_named_only_in_a_comment_or_docstring_is_no_reader(self):
        script = {
            'line': "// api('/api/x')\nrun();",
            'line after code': "run(); // api('/api/x')",
            'block': "/* api('/api/x') */ run();",
            'block after code': "run();/* api('/api/x') */",
            'JSDoc': "/**\n * Reads '/api/x'.\n * It's the owner's.\n */\nfunction a() {}",
        }
        python = {
            'comment': "# get('/api/x')\nrun()",
            'comment after code': "run()  # get('/api/x')",
            'module docstring': '"""Reads /api/x."""\nrun()',
            'function docstring': 'def a():\n    """Reads\n    /api/x."""\n    run()',
            'class docstring': "class A:\n    'Reads /api/x.'",
        }
        kept = {
            'a.js': "const u = 'https://example.com/*'; api('/api/x'); /* and */ api(`/api/y//${k}`); // '/api/z'",
            'a.py': '"""Doc."""\nU = "https://example.com/#a"\nget("/api/x")  # one\nget(f"/api/y/{k}")',
            'tool': '#!/usr/bin/env python3\n"""/api/z"""\nget("/api/x")\nget("/api/y")',
        }
        with tempfile.TemporaryDirectory() as d:
            def text(name, body):
                with open(os.path.join(d, name), 'w', encoding='utf-8') as f:
                    f.write(body)
                return featuremap.code(os.path.join(d, name))
            for name, cases in (('a.js', script), ('a.py', python)):
                for kind, body in cases.items():
                    with self.subTest(name, kind=kind):
                        got = text(name, body)
                        self.assertFalse(featuremap.reads(got, '/api/x'))
                        self.assertEqual('run()' in got, 'run()' in body, 'the code beside it stays')
            for name, body in kept.items():
                with self.subTest('kept', name=name):
                    got = text(name, body)
                    self.assertEqual([featuremap.reads(got, a) for a in ('/api/x', '/api/y', '/api/z')], [True, True, False])

    def test_readers_found_in_the_code(self):
        with tempfile.TemporaryDirectory() as d:
            web = os.path.join(d, 'web')
            os.makedirs(web)
            files = {
                'a.html': '<script src="hub.js"></script><script type="module" src="a.js"></script>',
                'b.html': '<script type="module" src="b.js"></script>',
                'hub.js': "api('/api/questions?x=1')",
                'a.js': "import { x } from './part.js';\n// fetch('/api/role') in a comment reads nothing\n",
                'part.js': "api('/api/live').then((r) => r.now); api(`/api/know/${k}`); api('/api/gate/x'); Date.now()",
                'b.js': "api('/api/lively')",
                'server.py': "PAGE_FILES = {'/a': 'a.html', '/b': 'b.html'}\n",
                'ux.json': json.dumps({'pages': {'a': {'label': 'A', 'href': '/a'}, 'b': {'label': 'B', 'href': '/b'}}}),
            }
            for n, t in files.items():
                with open(os.path.join(web, n), 'w', encoding='utf-8') as f:
                    f.write(t)
            pages = featuremap.page_texts(web, os.path.join(web, 'server.py'), os.path.join(web, 'ux.json'))
        doc = {'features': [{'id': 'team', 'title': 'Team'}], 'feeds': [
            {'id': 'line', 'from': 'team', 'api': ['/api/live#now']},
            {'id': 'role', 'from': 'team', 'api': ['/api/live#role', '/api/role']},
            {'id': 'cards', 'from': 'team', 'api': ['/api/questions']},
            {'id': 'notes', 'from': 'team', 'api': ['/api/know/'], 'tables': ['notes']},
            {'id': 'gate', 'from': 'team', 'api': ['/api/gate'], 'labs': ['gone']},
            {'id': 'clock', 'from': 'team', 'api': ['/api/live#when'], 'tables': []},
            {'id': 'wall', 'from': 'team', 'api': ['/api/wall'], 'elsewhere': ['wall']},
        ]}
        agents = [{'label': 'tasks', 'text': "get('/api/gate')"}]
        by = {f['id']: f for f in featuremap.feeds_view(doc, pages, agents, {'beacon_map'})}
        self.assertEqual([v['id'] for v in by['line']['views']], ['a'], 'imports followed; /api/lively is not /api/live')
        self.assertEqual(by['line']['made_by'], 'Team')
        self.assertEqual(by['role']['state'], 'unplugged', 'a field nothing reads, a route named only in a comment')
        self.assertEqual([v['id'] for v in by['cards']['views']], ['shell'], 'the header every page has')
        self.assertEqual(by['notes']['state'], 'ok', 'a prefix route reads on into its path')
        self.assertEqual(by['notes']['stored'], 'tables')
        self.assertEqual((by['gate']['state'], by['gate']['agents']), ('agents', ['tasks']),
                         'a dead Labs name is no reader, nor is the page that reads only /api/gate/x')
        self.assertEqual(by['clock']['state'], 'unplugged', 'a field no page reads')
        self.assertFalse(featuremap.reads("api('/api/live'); Date.now()", '/api/live#now'), 'the clock is not the narrator')
        self.assertFalse(featuremap.reads("post('/api/rank/ingest')", '/api/rank'), 'a sub-route is another answer')
        self.assertTrue(featuremap.reads("api(`/api/tasks/${id}`)", '/api/tasks'))
        self.assertEqual([v['label'] for v in by['wall']['views']], ['TV wall'])


class Automations(unittest.TestCase):
    """The Workflows page (GET /api/automations): a star per registry workflow, grouped by area, lines only for real
    hand-offs, every word from the registry and every state from the machines."""
    REG = '''
[[workflow]]
name = "chats-push"
title = "Chats to corpus"
area = "brain"
machine = "laptop"
purpose = "Copies chats to the corpus hub; corpus-intake files them."
trigger = "launchd every 5 min + at login"
check = { type = "launchd", label = "com.x.chats" }

[[workflow]]
name = "corpus-intake"
title = "Corpus intake"
area = "brain"
machine = "server"
purpose = "Files every new chat."
check = { type = "systemd", unit = "intake.service" }

[[workflow]]
name = "nightly-backup"
title = "Database backup"
area = "backup"
machine = "server"
purpose = "Copies the database."
check = { type = "systemd", unit = "nightly.service" }

[[workflow]]
name = "disk-watch"
title = "Disk space watch"
area = "watch"
machine = "server"
purpose = "Alarms when a disk is nearly full."
state = "off"
check = { type = "manual" }

[[workflow]]
name = "tv-page"
title = "TV wall"
area = "home"
kind = "service"
machine = "server"
purpose = "Serves the wall page."
check = { type = "manual" }

[[workflow]]
name = "remote"
title = "Remote control"
area = "home"
machine = "server"
check = { type = "manual" }
jobs = ["server:Remote control*"]

[[pipeline]]
name = "p"
title = "P"

[[pipeline.step]]
id = "a"
workflow = "nightly-backup"
next = ["cloud"]

[[pipeline.step]]
id = "cloud"
kind = "service"
next = ["b"]

[[pipeline.step]]
id = "b"
workflow = "disk-watch"
'''

    def view(self):
        import tomllib
        chats = {'name': 'com.x.chats', 'status': 'running', 'last_run': 5}
        boxes = [{'machine': 'mac', 'online': True, 'state': 'ok', 'jobs': [chats]},
                 {'machine': 'server', 'online': True, 'state': 'ok', 'jobs': [
                     {'name': 'intake', 'status': 'ok', 'last_run': 7, 'next_run': 9},
                     {'name': 'nightly', 'status': 'failed', 'why': 'disk full'},
                     {'name': 'Remote control a', 'status': 'ok', 'last_run': 3}]}]
        return featuremap.automations(tomllib.loads(self.REG), boxes, {'laptop': 'mac'})

    def test_every_workflow_is_a_star_in_its_area(self):
        v = self.view()
        jobs = {j['name']: j for j in v['jobs']}
        self.assertEqual(set(jobs), {'chats-push', 'corpus-intake', 'nightly-backup', 'disk-watch', 'tv-page', 'remote'})
        self.assertEqual([(a['id'], a['count'], a['bad']) for a in v['areas']],
                         [('brain', 2, 0), ('home', 2, 0), ('backup', 1, 1), ('watch', 1, 0)])
        self.assertEqual(jobs['chats-push']['machine'], 'mac')        # Beacon's name for the box
        self.assertEqual(jobs['chats-push']['when'], 'Every 5 min + at login')  # no scheduler names
        self.assertEqual([featuremap.plain_when(x) for x in ('launchd KeepAlive', 'Scheduled task every 5 min + boot (SYSTEM)')],
                         ['Always running', 'Every 5 min + boot'])  # no scheduler words either

    def test_states_come_from_the_machines(self):
        jobs = {j['name']: j for j in self.view()['jobs']}
        self.assertEqual(jobs['chats-push']['state'], 'running')
        self.assertEqual((jobs['nightly-backup']['state'], jobs['nightly-backup']['fail']), ('bad', 'The disk is full.'))
        self.assertEqual(jobs['disk-watch']['state'], 'off')          # off on purpose: said, no alarm
        self.assertEqual(jobs['tv-page']['state'], 'unwatched')       # nothing reports it
        self.assertEqual((jobs['remote']['state'], jobs['remote']['last_run']), ('ok', 3))  # by its `jobs` names

    def test_a_job_says_where_it_is_set_up_and_which_units_it_is(self):
        jobs = {j['name']: j for j in self.view()['jobs']}
        self.assertEqual(jobs['nightly-backup']['units'], [{'machine': 'server', 'name': 'nightly'}])
        self.assertEqual(jobs['tv-page']['units'], [])
        self.assertTrue(all(isinstance(j['code'], str) for j in jobs.values()))

    def test_a_job_on_a_machine_that_is_off_is_down_not_broken(self):
        import tomllib
        boxes = [{'machine': 'mac', 'online': True, 'state': 'ok', 'jobs': []},
                 {'machine': 'server', 'online': False, 'state': 'bad',
                  'jobs': [{'name': 'intake', 'status': 'ok', 'last_run': 7}]}]
        jobs = {j['name']: j for j in featuremap.automations(tomllib.loads(self.REG), boxes, {'laptop': 'mac'})['jobs']}
        self.assertEqual(jobs['corpus-intake']['state'], 'down')     # one cause, its machine; no red star per job
        self.assertTrue(jobs['corpus-intake']['fail'])

    def test_lines_are_real_handoffs(self):
        lines = self.view()['handoffs']
        self.assertIn(['chats-push', 'corpus-intake'], lines)        # named in its purpose
        self.assertIn(['nightly-backup', 'disk-watch'], lines)       # a pipeline, through a step that is no job
        self.assertEqual(len(lines), 2)                              # nothing made up

    def test_roles_are_the_cards_columns(self):
        jobs = {j['name']: j['role'] for j in self.view()['jobs']}
        self.assertEqual(jobs, {'chats-push': 'collects', 'corpus-intake': 'collects', 'nightly-backup': 'keeps',
                                'disk-watch': 'tells', 'tv-page': 'serves', 'remote': 'works'})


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
        self.assertEqual(caps['runs_code_default'], '30')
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
        self.assertEqual(v['mapped'], 2)  # agent tasks and results draw their flow
        self.assertEqual(len(v['feeds']), len(DOC['feeds']))
        self.assertEqual(v['unplugged'], sum(f['state'] == 'unplugged' for f in v['feeds']))
        self.assertIn('narrator-line', by['team']['feeds'], 'a feature lists the feeds it makes')

    def test_the_feeds_come_from_the_hubs_cache_when_it_gives_one(self):
        kept = []

        def cached(build):
            kept[:] = kept or [build()]
            return kept[0]
        m = featuremap.FeatureMap(Store(), units=lambda: '')
        m.cached = cached
        first = m.view()['feeds']
        with mock.patch.object(featuremap, 'page_texts', side_effect=AssertionError('read again')):
            self.assertEqual(m.view()['feeds'], first)

    def test_labs_rows(self):
        m = featuremap.FeatureMap(Store(), units=lambda: '')
        feeds = [{'title': 'Kinds of work', 'made_by': 'Team', 'state': 'unplugged'},
                 {'title': 'Task list', 'made_by': 'Tasks', 'state': 'ok'},
                 {'title': 'Risky steps', 'made_by': 'Gate', 'state': 'agents'}]
        with mock.patch.object(m, 'view', return_value=dict(m.view(), feeds=feeds)):
            rows = m.labs()
        self.assertEqual(rows['kind'], 'items')
        self.assertEqual(rows['count'], len(DOC['features']) + 2, 'every feature, then each feed no page shows')
        self.assertEqual([r['title'] for r in rows['items'][:-2]], [f['title'] for f in DOC['features']])
        self.assertEqual(rows['items'][-2:], [
            {'icon': '🔌', 'title': 'Data: Kinds of work', 'sub': 'made by Team · plugged into nothing', 'tone': 'bad'},
            {'icon': '🔌', 'title': 'Data: Risky steps', 'sub': 'made by Gate · only agents read it, no page shows it',
             'tone': 'warn'}])


if __name__ == '__main__':
    unittest.main()
