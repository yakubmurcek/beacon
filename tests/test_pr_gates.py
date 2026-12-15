"""The PR gates GitHub runs from main (scripts/pr_gates.py): the merge window and the owner's OK. No GitHub calls."""
import importlib.machinery
import importlib.util
import json
import os
import unittest
from datetime import UTC, datetime
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_loader = importlib.machinery.SourceFileLoader('pr_gates', os.path.join(ROOT, 'scripts', 'pr_gates.py'))
pr_gates = importlib.util.module_from_spec(importlib.util.spec_from_loader('pr_gates', _loader))
_loader.exec_module(pr_gates)


class Window(unittest.TestCase):
    def setUp(self):
        self.r = pr_gates.rules()

    def test_the_window_is_local_time_of_the_rules_file(self):
        lo, hi = self.r['merge_window']['hours']
        self.assertEqual(self.r['merge_window']['timezone'], 'Europe/Prague')
        winter, summer = datetime(2026, 1, 14, lo - 1, 0, tzinfo=UTC), datetime(2026, 7, 15, lo - 2, 0, tzinfo=UTC)
        self.assertTrue(pr_gates.window_open(winter, self.r))  # lo-1 UTC is lo in Prague in winter (UTC+1)
        self.assertTrue(pr_gates.window_open(summer, self.r))  # lo-2 UTC is lo in Prague in summer (UTC+2)
        self.assertFalse(pr_gates.window_open(datetime(2026, 1, 14, lo - 2, 59, tzinfo=UTC), self.r))
        self.assertFalse(pr_gates.window_open(datetime(2026, 1, 14, hi - 1, 0, tzinfo=UTC), self.r))  # hi:00 Prague
        self.assertEqual(pr_gates.window_words(datetime(2026, 1, 14, 2, 0, tzinfo=UTC), self.r),
                         ('pending', f'Outside merge hours: merges from {lo}:00'))

    def test_the_status_goes_on_the_head_with_the_required_context(self):
        calls = []
        with mock.patch.dict(os.environ, {'GITHUB_REPOSITORY': 'o/r'}):
            state = pr_gates.post_window('abc', datetime(2026, 1, 14, 12, 0, tzinfo=UTC), self.r,
                                         lambda a: calls.append(a) or '')
        self.assertEqual(state, 'success')
        self.assertEqual(calls[0][:4], ['api', '-X', 'POST', 'repos/o/r/statuses/abc'])
        self.assertIn('context=merge-window', calls[0])

    def test_the_schedule_reaches_every_ready_pr_not_drafts(self):
        pages = [[{'head': {'sha': 'a'}, 'draft': False}, {'head': {'sha': 'b'}, 'draft': True}],
                 [{'head': {'sha': 'c'}}]]
        with mock.patch.dict(os.environ, {'GITHUB_REPOSITORY': 'o/r'}):
            self.assertEqual(pr_gates.open_heads(lambda a: json.dumps(pages)), ['a', 'c'])

    def test_the_workflow_runs_at_both_edges_in_summer_and_winter(self):
        with open(os.path.join(ROOT, '.github', 'workflows', 'pr-gates.yml'), encoding='utf-8') as f:
            text = f.read()
        lo, hi = self.r['merge_window']['hours']
        for h in (lo - 1, lo - 2, hi - 1, hi - 2):  # UTC hours of lo:00 and hi:00 Prague in winter and in summer
            self.assertRegex(text, rf"cron: '\d+ [\d,]*\b{h}\b")


class Owner(unittest.TestCase):
    def setUp(self):
        self.r = pr_gates.rules()

    @staticmethod
    def f(name, patch='', **kw):
        return dict({'filename': name, 'patch': patch}, **kw)

    def test_only_the_standard_owner_paths_and_exception_lines_need_him(self):
        why, f = pr_gates.owner_reasons, self.f
        self.assertEqual(why([f(x) for x in ('web/team.js', 'hub/team.py', 'CLAUDE.md', 'client/task-agent',
                                             'quality-baseline.json')], ['Team: x\n\nsome text'], self.r), [])
        self.assertEqual(why([f('.github/workflows/ci.yml'), f('hub/auth.py'), f('x.sql')], [], self.r),
                         ['touches .github/workflows/ci.yml', 'touches hub/auth.py', 'touches x.sql'])
        self.assertEqual(why([], ['Loosen\n\nQuality-exception: flaky'], self.r), ['a commit says Quality-exception:'])
        self.assertEqual(why([f('scripts/pr_gates.py'), f('.github/merge-rules.json')], [], self.r)[:1],
                         ['touches .github/merge-rules.json'])  # the gates' own files are his
        self.assertEqual(why([f('hub/new.py', previous_filename='hub/logins.py')], [], self.r),
                         ['touches hub/logins.py'])  # a rename away from an owner path counts

    def test_every_check_config_needs_him_through_the_quality_exception_line(self):
        """Lint and type configs, baselines and ratchets merge on green checks alone only because scripts/check fails
        a change to any of them without a Quality-exception line, and that line needs his label."""
        with open(os.path.join(ROOT, 'scripts', 'check'), encoding='utf-8') as fh:
            check = fh.read()
        self.assertIn('the checks themselves were not loosened', check)
        self.assertIn('Quality-exception:', check)
        self.assertIn('^Quality-exception:', self.r['owner_commit_lines'])
        for own in ('scripts/check', 'scripts/ratchet.py', 'scripts/fail_first.py', 'scripts/pr_gates.py',
                    '.github/workflows/pr-gates.yml', '.github/workflows/ai-review.yml', 'client/tasks-jail',
                    'hub/logins.py', 'hub/whois.py', 'hub/gate.py', 'scripts/sqlite_ddl.py',
                    'ts/packages/db/src/sqlite-ddl.ts'):
            self.assertTrue(pr_gates.owner_reasons([self.f(own)], [], self.r), own)

    def test_lines_that_touch_keys_data_or_the_database_shape_need_him(self):
        held = ['con.execute("CREATE INDEX IF NOT EXISTS i ON t(a)")', 'DROP VIEW v', 'DROP TRIGGER t',
                'CREATE UNIQUE INDEX u ON t(a)', "db.execute('UPDATE tasks SET status=?')", 'os.remove(path)',
                'shutil.rmtree(d)', 'Path(p).unlink()', "vault('x')", "os.environ['GITHUB_TOKEN']", 'GH_TOKEN',
                'AGENT_USAGE_TOKEN', 'PLAYTESTS_TOKEN', 'OPENAI_API_KEY', "h['Authorization'] = 'Bearer ' + k",
                'hmac.compare_digest(a, b)', 'KEEP_DAYS = 7', 'KEEP = {"done": 86400}', 'GONE_KEEP_SEC = 60',
                'DELETE FROM notes', 'ALTER TABLE t ADD c', 'x = 1  # noqa']
        for line in held:
            got = pr_gates.owner_reasons([self.f('hub/x.py', f'+{line}')], [], self.r)
            self.assertTrue(got and got[0].startswith('adds '), line)
        removed = pr_gates.owner_reasons([self.f('hub/x.py', '-    if not hmac.compare_digest(a, b):')], [], self.r)
        self.assertTrue(removed and removed[0].startswith('removes '))
        cleanup = self.f('tests/test_x.py', '+        self.addCleanup(shutil.rmtree, d, True)')
        self.assertEqual(pr_gates.owner_reasons([cleanup], [], self.r), [])  # a test's temp folder is no data
        for line in ['keep = [x for x in xs]', 'updated = row["updated_at"]', '# delete the old line']:
            self.assertEqual(pr_gates.owner_reasons([self.f('hub/x.py', f'+{line}')], [], self.r), [], line)

    def run_check(self, files, labels, pushed=False):
        calls = []

        def gh(args):
            calls.append(args)
            url = args[-1]
            if '/files' in url:
                return json.dumps([[{'filename': f, 'patch': '+x'} for f in files]])
            if '/commits' in url:
                return json.dumps([[{'commit': {'message': 'x'}}]])
            if args[1] == '-X':
                return ''
            return json.dumps({'labels': [{'name': x} for x in labels]})
        with mock.patch.dict(os.environ, {'GITHUB_REPOSITORY': 'o/r'}):
            return pr_gates.owner_check(4, pushed, self.r, gh), calls

    def test_a_pr_on_an_owner_path_waits_for_his_label(self):
        (ok, why), _ = self.run_check(['.github/workflows/ci.yml'], [])
        self.assertFalse(ok)
        self.assertIn("needs the owner's owner-ok label", why)
        (ok, _why), _ = self.run_check(['.github/workflows/ci.yml'], ['owner-ok'])
        self.assertTrue(ok)
        (ok, _why), _ = self.run_check(['web/team.js'], [])
        self.assertTrue(ok)

    def test_a_push_takes_his_label_off_so_his_ok_covers_the_head_he_saw(self):
        (ok, _why), calls = self.run_check(['.github/workflows/ci.yml'], ['owner-ok'], pushed=True)
        self.assertFalse(ok)
        self.assertIn(['api', '-X', 'DELETE', 'repos/o/r/issues/4/labels/owner-ok'], calls)
        (ok, _why), calls = self.run_check(['web/team.js'], ['owner-ok'], pushed=True)
        self.assertTrue(ok)  # no owner path: a label left on it is never touched
        self.assertFalse([c for c in calls if '-X' in c])


if __name__ == '__main__':
    unittest.main()
