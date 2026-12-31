"""Outdated copies (hub/freshness.py): a box running an old checkout, file or tool is a problem and an alarm."""
import os
os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')  # the example settings, never the box's own
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, 'collector'), os.path.join(ROOT, 'hub'), os.path.join(ROOT, 'tests')]

import freshness  # noqa: E402
import host  # noqa: E402
from test_machines import Box  # noqa: E402

NOW = time.time()
DAY = 86400


class Fake(freshness.Sources):
    def __init__(self, heads=None, files=None, hist=None, oldest=None):
        super().__init__(gh=lambda repo: (heads or {}).get(repo))
        self.asked = []
        self.oldest = lambda *a: self.asked.append(a) or oldest
        self.files = files or {}
        self.hist = hist or {}

    def file(self, source):
        return self.files.get(source)

    def history(self, source):
        return self.hist.get(source)


def co(sha='old', when=NOW - 3 * DAY, branch='main', dirty=False):
    return {'checkouts': [{'name': 'Agent config', 'sha': sha, 'time': when, 'branch': branch, 'dirty': dirty}]}


class Check(unittest.TestCase):
    src = Fake({'example-user/agent-config': ('new', NOW - DAY)})

    def test_a_checkout_missing_a_day_of_changes(self):
        [p] = freshness.check('laptop', co(), self.src, NOW)
        self.assertEqual((p['key'], p['fix']), ('drift:laptop:Agent config', 'pull'))
        self.assertIn('missing 24 h of changes', p['text'])

    def test_a_repo_that_changes_every_hour_does_not_hide_an_old_checkout(self):
        src = Fake({'example-user/agent-config': ('new', NOW - 600)}, oldest=NOW - 2 * DAY)
        for _ in range(2):
            [p] = freshness.check('laptop', co(), src, NOW)
            self.assertIn('missing 48 h of changes', p['text'])
        self.assertEqual(src.asked, [('example-user/agent-config', 'old', 'new')])  # asked once per pair, then kept

    def test_local_edits_block_the_self_fix(self):
        [p] = freshness.check('laptop', co(dirty=True), self.src, NOW)
        self.assertIsNone(p['fix'])
        self.assertIn('local edits', p['text'])

    def test_quiet_when_current_ahead_on_a_branch_or_in_grace(self):
        self.assertEqual(freshness.check('laptop', co(sha='new'), self.src, NOW), [])
        self.assertEqual(freshness.check('laptop', co(when=NOW), self.src, NOW), [])  # a local commit not pushed yet
        self.assertEqual(freshness.check('laptop', co(branch='fix-x'), self.src, NOW), [])  # an agent's branch
        fresh = Fake({'example-user/agent-config': ('new', NOW - 3600)})
        self.assertEqual(freshness.check('laptop', co(), fresh, NOW), [])  # the source changed an hour ago
        self.assertEqual(freshness.check('laptop', {}, self.src, NOW), [])  # nothing reported: the collector check covers it

    def test_a_box_stuck_on_a_side_branch_where_nobody_works(self):
        freshness.CONFIG['freshness']['checkouts'][0]['strict'] = ['cloud']
        self.addCleanup(freshness.CONFIG['freshness']['checkouts'][0].pop, 'strict')
        [p] = freshness.check('cloud', co(branch='feat/x'), self.src, NOW)
        self.assertEqual(p['text'], 'Agent config is stuck on branch feat/x, not main')
        self.assertEqual(freshness.check('laptop', co(branch='feat/x'), self.src, NOW), [])

    def test_only_the_machines_it_applies_to(self):
        rep = {'files': [{'name': 'tasks CLI', 'sha256': 'abc'}]}
        src = Fake(files={'client/tasks': ('def', NOW - 2 * DAY)})
        [p] = freshness.check('gamer', rep, src, NOW)
        self.assertIn('tasks CLI is an old copy', p['text'])
        self.assertEqual(freshness.check('laptop', rep, src, NOW), [])
        self.assertEqual(freshness.check('gamer', {'files': [{'name': 'tasks CLI', 'sha256': 'def'}]}, src, NOW), [])

    def test_a_copy_is_dated_from_the_first_change_it_lacks(self):
        # The copy is two versions behind; the latest change is inside the grace, the one after the copy is not.
        hist = {'client/tasks': [('v3', NOW - 3600), ('v2', NOW - 2 * DAY), ('v1', NOW - 3 * DAY)]}
        src = Fake(files={'client/tasks': ('v3', NOW - 3600)}, hist=hist)
        [p] = freshness.check('gamer', {'files': [{'name': 'tasks CLI', 'sha256': 'v1'}]}, src, NOW)
        self.assertEqual(p['since'], NOW - 2 * DAY)
        self.assertIn('missing changes from 48 h ago', p['text'])
        # One version behind, and that change is an hour old: still in its grace.
        self.assertEqual(freshness.check('gamer', {'files': [{'name': 'tasks CLI', 'sha256': 'v2'}]}, src, NOW), [])
        # A copy matching no version (a hand edit) counts from the oldest version read.
        [p] = freshness.check('gamer', {'files': [{'name': 'tasks CLI', 'sha256': 'edited'}]}, src, NOW)
        self.assertEqual(p['since'], NOW - 3 * DAY)
        self.assertEqual(p['text'], 'tasks CLI is not a version from main (edited there, or installed from a branch)')
        # No readable history: the latest change, as before.
        bare = Fake(files={'client/tasks': ('v3', NOW - 3600)})
        self.assertEqual(freshness.check('gamer', {'files': [{'name': 'tasks CLI', 'sha256': 'v1'}]}, bare, NOW), [])

    def test_the_hub_file_history(self):
        src = freshness.Sources()
        hist = src.history('client/tasks')
        self.assertEqual(hist[0][0], freshness.Sources.file('client/tasks')[0])
        self.assertEqual(src.history('client/tasks'), hist)  # cached per latest commit
        self.assertIsNone(src.history('no/such/file'))
        if len(hist) > 1:
            self.assertEqual(src.behind('client/tasks', hist[1][0]), hist[0][1])

    def test_inventory(self):
        self.assertEqual([c['name'] for c in freshness.inventory('laptop')['checkouts']], ['Agent config'])
        self.assertEqual(freshness.inventory('devbox')['checkouts'][1]['paths'], ['~/projects/machine-setup'])
        self.assertEqual([f['name'] for f in freshness.inventory('gamer')['files']], ['tasks CLI'])

    def test_a_head_that_cannot_be_read_keeps_the_last_and_is_noted(self):
        heads = {'r': ('a', 1.0)}
        src = freshness.Sources(gh=lambda repo: heads.get(repo))
        self.assertEqual(src.head('r', NOW), ('a', 1.0))
        heads.clear()
        self.assertEqual(src.head('r', NOW + 700), ('a', 1.0))
        self.assertEqual(src.failing, {'r': NOW + 700})

    def test_the_hub_file_source(self):
        digest, changed = freshness.Sources.file('client/tasks')
        self.assertEqual(len(digest), 64)
        self.assertGreater(changed, 0)
        self.assertIsNone(freshness.Sources.file('no/such/file'))


class Versions(unittest.TestCase):
    def test_a_tool_far_behind_the_newest(self):
        ms = [{'machine': 'cloud', 'online': True, 'versions': {'claude': '2.1.291 (Claude Code)'}},
              {'machine': 'devbox', 'online': True, 'versions': {'claude': '2.1.330 (Claude Code)'}},
              {'machine': 'laptop', 'online': True, 'versions': {'claude': '2.1.325 (Claude Code)'}},
              {'machine': 'gamer', 'online': False, 'versions': {'claude': '1.0.0'}}]
        out = freshness.version_lag(ms)
        self.assertEqual(list(out), ['cloud'])
        self.assertEqual(out['cloud'][0]['text'], 'claude 2.1.291 is outdated (newest here 2.1.330)')
        self.assertEqual(out['cloud'][0]['fix'], 'update')

    def test_opencode_behind_by_a_minor_or_a_major_release(self):
        ms = [{'machine': 'laptop', 'online': True, 'versions': {'opencode': 'opencode v2.5.1'}},
              {'machine': 'gamer', 'online': True, 'versions': {'opencode': 'opencode v2.1.2'}},
              {'machine': 'devbox', 'online': True, 'versions': {'opencode': '1.19.5'}}]
        out = freshness.version_lag(ms)
        self.assertEqual(sorted(out), ['devbox', 'gamer'])
        self.assertEqual(out['gamer'][0]['text'], 'opencode 2.1.2 is outdated (newest here 2.5.1)')
        self.assertEqual(out['gamer'][0]['fix'], 'update')
        self.assertIsNone(out['devbox'][0]['fix'])  # its own updater stays on 1.x: report, never loop


class Hooks(unittest.TestCase):
    def test_a_machine_whose_cards_all_came_from_the_backstop(self):
        con = sqlite3.connect(':memory:')
        con.row_factory = sqlite3.Row
        con.execute('CREATE TABLE endings (machine TEXT, source TEXT, created_at REAL)')
        con.executemany('INSERT INTO endings VALUES (?, ?, ?)', [('gamer', 'backstop', NOW)] * 3
                        + [('devbox', 'backstop', NOW)] * 5 + [('devbox', 'hook', NOW)] + [('laptop', 'backstop', NOW)])
        self.assertEqual(list(freshness.deaf_hooks(con, NOW)), ['gamer'])
        self.assertEqual(freshness.deaf_hooks(sqlite3.connect(':memory:'), NOW), {})

    def test_sessions_of_background_jobs_are_not_dead_hooks(self):
        con = sqlite3.connect(':memory:')
        con.row_factory = sqlite3.Row
        con.execute('CREATE TABLE endings (session_id TEXT, machine TEXT, source TEXT, created_at REAL, title TEXT)')
        con.execute('CREATE TABLE job_runs (session TEXT)')
        con.executemany('INSERT INTO endings VALUES (?, ?, ?, ?, ?)',
                        [(f'Claude Code:{m}{i}', m, 'backstop', NOW, 'Judge') for m in ('devbox', 'gamer') for i in range(8)])
        con.executemany('INSERT INTO job_runs VALUES (?)', [(f'Claude Code:devbox{i}',) for i in range(3)] + [(None,)])
        self.assertEqual(list(freshness.deaf_hooks(con, NOW)), ['gamer'])


class OnTheMachinesPage(Box):
    def test_an_outdated_copy_is_a_problem_and_one_alarm_then_fixed(self):
        self.m.sources = Fake({'example-user/agent-config': ('new', NOW - DAY)})
        def push(rep):
            self.m.save('devbox', {'stats': {'disks': []}, 'versions': {}, 'jobs': [], 'jobs_at': time.time(), 'fresh': rep})
            with self.store.connect() as con:
                con.execute('INSERT OR REPLACE INTO live(machine, seen_at, sessions) VALUES (?, ?, ?)', ('devbox', time.time(), '[]'))
        push({})
        self.baseline()
        push(co())
        m = next(x for x in self.m.view()['machines'] if x['machine'] == 'devbox')
        self.assertEqual(m['state'], 'warn')
        self.assertIn('Agent config is outdated', m['problems'][0])
        self.assertEqual(self.m.freshness_for('devbox')['pull'], ['Agent config'])
        self.m.tick(send=self.send)
        self.assertEqual(self.keys(), ['drift:devbox:Agent config'])
        self.sent.clear()
        self.m.tick(send=self.send)
        self.assertEqual(self.sent, [])  # once a day, not every pass
        push(co(sha='new'))
        self.m.tick(send=self.send)
        self.assertEqual(self.keys(), ['drift:devbox:Agent config:ok'])

    def test_a_source_the_hub_cannot_read_is_its_own_problem(self):
        self.m.sources = Fake()
        self.m.sources.failing['example-user/agent-config'] = time.time() - 2 * 3600
        self.m.save('cloud', {'stats': {'disks': []}, 'versions': {}, 'jobs': [], 'jobs_at': time.time()})
        with self.store.connect() as con:
            con.execute('INSERT OR REPLACE INTO live(machine, seen_at, sessions) VALUES (?, ?, ?)', ('cloud', time.time(), '[]'))
        m = next(x for x in self.m.view()['machines'] if x['machine'] == 'cloud')
        self.assertIn("can't read the source of example-user/agent-config", m['problems'][0])


class RunningCode(Box):
    """The hub knows which code it started from: a pull without a restart is told, once it lasted."""
    def setUp(self):
        super().setUp()
        for path in ('hub/server.py', 'hub/idle.py', 'web/tasks.js', 'client/tasks'):
            self.write(path, 'old')
        self.m.code = freshness.Running(self.dir.name, loaded=lambda: {'hub/server.py', 'client/tasks'})
        self.hub = freshness.CONFIG['hub']['machine']
        self.push(self.hub, [])
        self.baseline()

    def write(self, path, text):
        full = os.path.join(self.dir.name, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'w', encoding='utf-8') as f:
            f.write(text)

    def tick(self, after):
        self.sent.clear()
        self.push(self.hub, [], at=NOW + after)
        self.m.tick(now=NOW + after, send=self.send)
        return self.sent

    def test_a_pull_without_a_restart_alarms_after_ten_minutes(self):
        self.write('hub/server.py', 'newer')
        self.assertEqual(self.tick(0), [])
        self.assertEqual(self.tick(540), [])
        (key, text), = self.tick(660)
        self.assertEqual(key, f'drift:{self.hub}:hub-code')
        self.assertIn('Beacon runs older code than its checkout holds: restart it', text)
        self.assertEqual(self.tick(720), [])  # once a day, not every pass
        self.m.code = freshness.Running(self.dir.name, loaded=lambda: {'hub/server.py'})  # the restart
        self.assertEqual([k for k, _ in self.tick(780)], [f'drift:{self.hub}:hub-code:ok'])

    def test_pages_and_code_it_does_not_run_need_no_restart(self):
        self.write('web/tasks.js', 'newer')
        self.write('hub/idle.py', 'newer')
        self.write('hub/added.py', 'newer')
        self.tick(0)
        self.assertEqual(self.tick(3600), [])

    def test_a_pull_put_back_starts_the_clock_again(self):
        self.write('client/tasks', 'newer')
        self.tick(0)
        self.write('client/tasks', 'old')
        self.tick(500)
        self.write('client/tasks', 'newer')
        self.tick(700)
        self.assertEqual(self.tick(1200), [])
        self.assertEqual(len(self.tick(1400)), 1)

    def test_the_real_hub_knows_its_commit_and_its_own_files(self):
        code = freshness.Running()
        self.assertRegex(code.commit or '', r'^[0-9a-f]{40}$')
        self.assertIn('hub/freshness.py', code.loaded())
        self.assertNotIn('tests/test_machines.py', code.had)
        self.assertEqual(code.view(NOW)['changed'], [])
        self.assertIsNone(freshness.Running(self.dir.name).commit)  # a copy with no git still starts

    def test_meta_says_what_code_runs(self):
        import server
        self.write('hub/server.py', 'newer')
        with mock.patch.multiple(server.Handler, create=True, store=self.store, machines=self.m):
            code = server.Handler.meta()['code']
        self.assertEqual(code['changed'], ['hub/server.py'])
        self.assertTrue(code['started_at'] and code['changed_since'])


class Collector(unittest.TestCase):
    def test_local_facts_of_a_real_checkout_and_file(self):
        got = host.checkout(ROOT)
        self.assertEqual(len(got['sha']), 40)
        self.assertIn('branch', got)
        self.assertEqual(len(host.file_hash(os.path.join(ROOT, 'client', 'tasks'))), 64)
        self.assertIsNone(host.checkout(tempfile.gettempdir()))
        self.assertEqual(host.existing(['~/no-such-dir-x', ROOT]), os.path.realpath(ROOT))

    def test_a_tool_update_is_not_started_again_within_its_cooldown(self):
        import io
        import json
        started = []

        def answer(*_a, **_k):
            return io.BytesIO(json.dumps({'update': ['opencode']}).encode())
        with mock.patch('urllib.request.urlopen', answer), mock.patch.object(host.shutil, 'which', lambda c: '/bin/' + c), \
                mock.patch.object(host.subprocess, 'Popen', lambda cmd, **k: started.append(cmd)):
            seen = {}
            self.assertEqual(host.fresh('http://hub', 'devbox', seen)['updated'], ['opencode'])
            self.assertNotIn('updated', host.fresh('http://hub', 'devbox', seen))  # the next round, minutes later
            seen['opencode'] -= host.UPDATE_EVERY
            host.fresh('http://hub', 'devbox', seen)
        self.assertEqual(started, [['/bin/opencode', 'upgrade']] * 2)


if __name__ == '__main__':
    unittest.main()
