"""A job's safety rows on Workflows (hub/safety.py): each is read from the code that does it, and a rule whose code is
gone says so instead of an old number. The jobs of the owner's setup repo are read from a small copy of their shape."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tasks import ROOT

sys.path.insert(0, os.path.join(ROOT, 'hub'))
import guards
import limits
import safety

EVENTS = """TRIES = 2               # per model run
RETRY_PAUSE = 60        # before the second one
BUDGETS = {'scout': (35 * 60, 55 * 60, 8.0), 'merge': (18 * 60, 30 * 60, 3.0)}
MAX_RUNS_DAY = 3
        return Failed(said, 'the plan is used up for now', False, cost)
        return Failed(said, 'the login was refused', False, cost)
        return Failed(said, 'the AI service was busy', True, cost)
  '--max-budget-usd', claude(prompt, name, int(min(one, end - began)), sessions[key], usd)
        if n == TRIES or not error.retry or usd < 0.5:
        if best(e) >= MIN_SCORE and not told(e, seen):
        if needs_card(e, today) and not told(e, asked):
    if not args.source and runs_today(today) >= MAX_RUNS_DAY:
"""
STORE = '''        p = subprocess.run(["asc", *args], env=env, capture_output=True, text=True, timeout=600)
def fetch(url, attempts=3):
            time.sleep(5 * (i + 1))
    are on disk and verified ({stem}.done); until then it is fetched again whole on the next run."""
                if (folder / f"{stem}.done").exists():
        if not tsv.exists() and not (none.exists() and (yesterday - day).days > 3):
'''


class Safety(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.setup = tmp.name
        self.put('apps/event-scout/event-scout', EVENTS)
        self.put('hosts/box/files/app-store-metrics.py', STORE)
        self.put('hosts/box/files/app-store-metrics.service', '[Service]\nTimeoutStartSec=30min\n')
        self.own_pr: list[int] | None = []  # what hub/loose.py says
        self.con = sqlite3.connect(':memory:')
        self.addCleanup(self.con.close)
        self.con.execute('CREATE TABLE questions (status TEXT, applied_at REAL)')
        self.con.execute('CREATE TABLE tasks (id INTEGER PRIMARY KEY, status TEXT, tags TEXT, body TEXT)')

    def put(self, path, text):
        path = os.path.join(self.setup, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)

    def rows(self, name):
        return {r['kind']: r for r in safety.view(name, self.setup, mock.Mock(connect=lambda: self.con),
                                               mock.Mock(own_pr=lambda: self.own_pr))}

    def test_every_rule_still_has_its_code(self):
        for name in safety.RULES:
            for kind, row in self.rows(name).items():
                with self.subTest(job=name, rule=kind):
                    self.assertEqual(row['state'], 'ok', 'the code of this rule is gone or changed: fix hub/safety.py')

    def test_the_queue_is_counted_now(self):
        self.assertIn('Nothing waiting', self.rows('answer-dispatcher')['queue']['text'])
        self.con.executemany('INSERT INTO questions VALUES (?, ?)', [
            ('answered', None), ('answered', None), ('answered', 1), ('open', None)])
        self.con.executemany('INSERT INTO tasks (status, tags, body) VALUES (?, ?, ?)', [
            ('todo', '["claude"]', ''), ('todo', '["claude"]', 'Not before 2999-01-01'), ('todo', '["claude", "parked"]', ''),
            ('todo', '[]', ''), ('doing', '["claude"]', '')])
        self.assertIn('2 waiting', self.rows('answer-dispatcher')['queue']['text'])
        self.assertIn('1 waiting, 1 for later', self.rows('task-agent')['queue']['text'])
        self.con.execute("INSERT INTO tasks (status, tags, body) VALUES ('todo', '[\"claude\"]', '')")
        mine = self.con.execute('SELECT max(id) FROM tasks').fetchone()[0]
        with mock.patch.object(safety.limits, 'agent_units', return_value=[{'TASK_AGENT_FINISH_ONLY': '1'}]):
            self.own_pr = [mine]
            self.assertIn('1 waiting, 1 for later, 1 held until the open PRs are finished',
                          self.rows('task-agent')['queue']['text'])
            self.own_pr = None
            self.assertEqual(self.rows('task-agent')['queue']['state'], 'unread')

    def test_the_boxs_own_values_win(self):
        self.assertIn('30 runs a day', self.rows('task-agent')['limit']['text'])
        self.put('apps/task-agent/task-agent.service', '[Service]\n'
                 'Environment=TASK_AGENT_MAX_RUNS=100000\n'
                 'Environment=TASK_AGENT_DAILY_USD=100000\nEnvironment=TASK_AGENT_TIMEOUT=600\n')
        text = self.rows('task-agent')['limit']['text']
        self.assertIn('10 min', text)
        self.assertIn('no daily limit', text)
        self.put('apps/claude-remote-control/answer-dispatcher.service', 'Environment=APPLIER_RUNS_PER_HOUR=7\n'
                 'Environment=BEACON_AGENTS_MAX=2\nEnvironment=BEACON_AGENTS_IDLE_H=0.5\n')
        self.assertIn('7 runs an hour', self.rows('answer-dispatcher')['limit']['text'])
        self.assertIn('2 at most, closed after 0.5 h', self.rows('answer-dispatcher')['limit']['text'])

    def test_a_number_follows_the_file(self):
        self.assertIn('Each scout 55 min and $8', self.rows('event-scout')['limit']['text'])
        self.put('apps/event-scout/event-scout', EVENTS.replace('55 * 60, 8.0', '20 * 60, 4.5'))
        self.assertIn('Each scout 20 min and $4.5', self.rows('event-scout')['limit']['text'])
        self.assertEqual(self.rows('job-scout')['limit']['text'], limits.job_scout(0, {})[0]['rule'])

    def test_code_that_is_gone_reads_as_not_read(self):
        self.put('apps/event-scout/event-scout', EVENTS.replace('TRIES = 2 ', 'ATTEMPTS = 2 ')
                 .replace('not told(e, seen)', 'True'))
        with self.assertLogs('beacon.safety', 'WARNING'):
            got = self.rows('event-scout')
        self.assertEqual([got[k]['state'] for k in ('once', 'again', 'limit')], ['unread', 'unread', 'ok'])
        self.assertNotRegex(got['again']['text'], r'\d')

    def test_the_run_policy_moving_is_seen(self):
        with mock.patch.object(guards, 'AGENTRUN', limits.NOTIFY), self.assertLogs('beacon.safety', 'WARNING'):
            self.assertEqual(self.rows('answer-dispatcher')['limit']['state'], 'unread')

    def test_a_missing_rule_and_an_unknown_job(self):
        with mock.patch.dict(safety.RULES, {'copy': {'again': None}}):
            self.assertEqual(self.rows('copy')['again'], {'kind': 'again', 'text': 'Not there yet', 'state': 'none'})
        self.assertEqual(self.rows('some-backup'), {})


JS = """globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.document = { documentElement: {}, querySelector: () => null, getElementById: () => null };
globalThis.addEventListener = globalThis.requestAnimationFrame = () => 0;
const { safety } = await import(process.argv[1]);
const cases = JSON.parse((await import('node:fs')).readFileSync(0, 'utf8'));
console.log(JSON.stringify(cases.map(([j, got]) => safety(j, got, (t) => `t${t}`))));"""


class Rows(unittest.TestCase):
    def test_logged_comes_from_the_run_history(self):
        rule = {'kind': 'once', 'text': 'Taken once', 'state': 'ok'}
        runs = [{'at': 9, 'log': True}, {'at': 5, 'log': False}]
        cases = [[{'safety': [rule]}, {'runs': runs}], [{}, {'runs': runs[1:]}],
                 [{}, {'runs': []}], [{}, {'off': 'login'}],
                 [{}, None],
                 [{'safety': [{**rule, 'state': 'unread'}]}, None]]
        got = subprocess.run(['node', '--input-type=module', '-e', JS, os.path.join(ROOT, 'web', 'job-steps.js')],
                             input=json.dumps(cases), capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(got.stdout), [
            [['once', 'Taken once', True], ['logged', 'Last 2 runs with the log, since t5', True]],
            [['logged', 'Last run, since t5', True]], [['logged', 'Not there yet', False]], [], [],
            [['once', 'Taken once', False]]])


if __name__ == '__main__':
    unittest.main()
