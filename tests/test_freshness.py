"""Outdated copies (hub/freshness.py): a box running an old checkout, file or tool is a problem and an alarm."""
import os
os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')  # the example settings, never the box's own
import sqlite3
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, 'collector'), os.path.join(ROOT, 'hub'), os.path.join(ROOT, 'tests')]

import freshness  # noqa: E402
import host  # noqa: E402
from test_machines import Box  # noqa: E402

NOW = time.time()
DAY = 86400


class Fake(freshness.Sources):
    def __init__(self, heads=None, files=None, hist=None, compare=None, pushes=None):
        super().__init__(gh=lambda repo: (heads or {}).get(repo), compare=lambda repo, base, head: (compare or {}).get(base),
                         activity=lambda repo: pushes)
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

    def test_a_checkout_is_dated_from_the_first_change_it_lacks(self):
        # Merges keep coming (the newest 10 min ago), but the first one the copy lacks landed 30 h ago: red.
        rows = [('m1', NOW - 30 * 3600, 'old'), ('m2', NOW - 3600, 'm1'), ('new', NOW - 600, 'm2')]
        busy = Fake({'example-user/agent-config': ('new', NOW - 600)}, compare={'old': rows})
        [p] = freshness.check('laptop', co(), busy, NOW)
        self.assertEqual((p['since'], p['fix']), (NOW - 30 * 3600, 'pull'))
        self.assertIn('missing 30 h of changes', p['text'])
        # A merge of a branch whose own commits are days old landed an hour ago: still in its grace (6 h).
        rows = [('b1', NOW - 3 * DAY, 'old'), ('b2', NOW - 2 * DAY, 'b1'), ('new', NOW - 3600, 'old')]
        merged = Fake({'example-user/agent-config': ('new', NOW - 3600)}, compare={'old': rows})
        self.assertEqual(freshness.check('laptop', co(), merged, NOW), [])
        # Commits made 8 h ago and pushed straight to the branch 10 min ago landed 10 min ago: the push log wins.
        rows = [('c1', NOW - 8 * 3600, 'old'), ('new', NOW - 7 * 3600, 'c1')]
        pushed = Fake({'example-user/agent-config': ('new', NOW - 7 * 3600)}, compare={'old': rows},
                      pushes=[('new', 'old', NOW - 600), ('old', 'older', NOW - 2 * DAY)])
        self.assertEqual(freshness.check('laptop', co(), pushed, NOW), [])
        # A push log that doesn't reach back to the copy can't date it: the first-parent line does (red, 8 h).
        short = Fake({'example-user/agent-config': ('new', NOW - 7 * 3600)}, compare={'old': rows},
                     pushes=[('new', 'c1', NOW - 600)])
        self.assertEqual(freshness.check('laptop', co(), short, NOW)[0]['since'], NOW - 8 * 3600)
        # A push newer than the cached head is not mistaken for the log reaching back to the copy.
        later = Fake({'example-user/agent-config': ('new', NOW - 7 * 3600)}, compare={'old': rows},
                     pushes=[('newest', 'new', NOW - 60), ('new', 'c1', NOW - 600)])
        self.assertEqual(freshness.check('laptop', co(), later, NOW)[0]['since'], NOW - 8 * 3600)
        # GitHub finds nothing missing (the copy has the head under an older commit date): not behind.
        same = Fake({'example-user/agent-config': ('new', NOW - 30 * 3600)}, compare={'old': []})
        self.assertEqual(freshness.check('laptop', co(), same, NOW), [])
        # GitHub can't compare (a local commit it never saw): dated from the head, as before.
        self.assertEqual(freshness.check('laptop', co(), Fake({'example-user/agent-config': ('new', NOW - 600)}), NOW), [])

    def test_the_landing_time_is_cached_and_a_failure_retried(self):
        calls = []
        def compare(repo, base, head):
            calls.append(base)
            return None if len(calls) == 1 else [('new', 5.0, base)]
        src = freshness.Sources(gh=lambda repo: None, compare=compare, activity=lambda repo: None)
        self.assertIsNone(src.landed('r', 'old', ('new', 9.0), NOW))
        self.assertIsNone(src.landed('r', 'old', ('new', 9.0), NOW + 60))  # a failure waits like a head lookup
        self.assertEqual(src.landed('r', 'old', ('new', 9.0), NOW + 700), 5.0)
        self.assertEqual(src.landed('r', 'old', ('new', 9.0), NOW + 9 * DAY), 5.0)  # found once, kept
        self.assertEqual(len(calls), 2)
        src.landed('r', 'old', ('newer', 9.0), NOW + 9 * DAY)
        self.assertEqual([k for k in src._heads if k.startswith('landed:')], ['landed:r:old:newer'])  # no pile-up

    def test_a_detached_copy_is_compared_when_its_entry_says_so(self):
        entry = freshness.CONFIG['freshness']['checkouts'][0]
        entry['branch'] = 'HEAD'
        self.addCleanup(entry.pop, 'branch')
        [p] = freshness.check('laptop', co(branch='HEAD'), self.src, NOW)
        self.assertEqual(p['fix'], 'pull')
        self.assertEqual(freshness.check('laptop', co(branch='main'), self.src, NOW), [])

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


class Collector(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(__import__('shutil').rmtree, self.dir, True)
        env = {'GIT_AUTHOR_NAME': 'Test', 'GIT_AUTHOR_EMAIL': 'test@example.com', 'GIT_COMMITTER_NAME': 'Test',
               'GIT_COMMITTER_EMAIL': 'test@example.com', 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
        self.env = {**os.environ, **env}
        self.origin, self.work, self.copy = (os.path.join(self.dir, n) for n in ('origin.git', 'work', 'copy'))
        self.git(self.dir, 'init', '-q', '--bare', '-b', 'main', self.origin)
        self.git(self.dir, 'clone', '-q', self.origin, self.work)
        self.commit('one')
        self.git(self.dir, 'clone', '-q', self.origin, self.copy)

    def git(self, cwd, *args):
        import subprocess
        return subprocess.run(['git', *args], cwd=cwd, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, msg):
        self.git(self.work, 'checkout', '-q', '-B', 'main')
        self.git(self.work, 'commit', '-q', '--allow-empty', '-m', msg)
        self.git(self.work, 'push', '-q', 'origin', 'main')
        return self.git(self.work, 'rev-parse', 'HEAD')

    def test_a_detached_copy_moves_to_the_newest_main(self):
        self.git(self.copy, 'checkout', '-q', '--detach')
        newest = self.commit('two')
        self.assertTrue(host.update(self.copy))
        self.assertEqual(self.git(self.copy, 'rev-parse', 'HEAD'), newest)
        self.assertEqual(host.checkout(self.copy)['branch'], 'HEAD')  # still detached, as its owner keeps it

    def test_a_copy_on_its_branch_pulls_and_a_failed_move_is_not_counted(self):
        newest = self.commit('two')
        self.assertTrue(host.update(self.copy))
        self.assertEqual(self.git(self.copy, 'rev-parse', 'HEAD'), newest)
        self.git(self.copy, 'checkout', '-q', '--detach')
        self.git(self.copy, 'remote', 'set-url', 'origin', os.path.join(self.dir, 'gone.git'))
        self.assertFalse(host.update(self.copy))  # the fetch fails: not recorded as pulled

    def test_a_detached_copy_keeps_its_own_commits(self):
        self.git(self.copy, 'checkout', '-q', '--detach')
        self.git(self.copy, 'commit', '-q', '--allow-empty', '-m', 'local')
        mine = self.git(self.copy, 'rev-parse', 'HEAD')
        self.commit('two')
        self.assertFalse(host.update(self.copy))  # moving would orphan the local commit
        self.assertEqual(self.git(self.copy, 'rev-parse', 'HEAD'), mine)

    def test_a_detached_copy_without_a_known_default_branch_uses_main(self):
        self.git(self.copy, 'checkout', '-q', '--detach')
        self.git(self.copy, 'remote', 'set-head', 'origin', '-d')
        newest = self.commit('two')
        self.assertTrue(host.update(self.copy))
        self.assertEqual(self.git(self.copy, 'rev-parse', 'HEAD'), newest)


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
        from unittest import mock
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
