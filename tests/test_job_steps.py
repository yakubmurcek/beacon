"""Workflows (web/job-steps.js): every step of every job says something when it is tapped, and only a step that really
broke is red. The owner on the page before: "clicking on the parts of the steps does nothing", and a failing job was
"all just red". The jobs here go through the hub's own words (hub/plainwords.py), one for each step it can name."""
import importlib
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'hub'))
plainwords = importlib.import_module('plainwords')

# what the page's shared modules touch while they load
DOM = '''globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.document = { documentElement: {}, querySelector: () => null, getElementById: () => null };
globalThis.addEventListener = globalThis.requestAnimationFrame = () => 0;
'''
JS = DOM + '''const { line, failedStep, stepResult } = await import(process.argv[1]);
const jobs = JSON.parse((await import('node:fs')).readFileSync(0, 'utf8'));
console.log(JSON.stringify(jobs.map((j) => { const seq = line(j), broke = failedStep(j, seq, j.fail);
  return { seq, broke, went: seq.map((x, i) => stepResult(j, seq, i, broke)) }; })));'''
STATES = ('ok', 'running', 'bad', 'down', 'missing', 'asleep', 'unwatched', 'off')


def job(parts, **more):
    return {'name': 'fruit-count', 'title': 'Fruit count', 'steps': plainwords.steps(parts), 'gives': ['A short report'],
            'when': 'Daily 18:30', 'state': 'ok', 'last_run': 1, 'fail': None,
            'raw': {'trigger': 'timer 18:30', 'parts': parts, 'outputs': 'report'}, **more}


def run(jobs):
    out = subprocess.run(['node', '--no-warnings', '--input-type=module', '-e', JS, os.path.join(ROOT, 'web', 'job-steps.js')],
                         input=json.dumps(jobs), capture_output=True, text=True, timeout=60, check=False)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


class NoStepIsDead(unittest.TestCase):
    def test_every_step_says_what_it_does_and_how_it_went_in_every_state(self):
        steps = [{'t': t, 's': '', 'says': says, 'by': '', 'raw': [t], 'icon': 'gear', 'phase': 'do', 'ext': False}
                 for t, says in plainwords.SAYS.items()]
        jobs = [job(['Counts pears'], steps=steps, state=st) for st in STATES]
        jobs += [job([], state=st, gives=[], when='', last_run=None) for st in STATES]  # a job the registry says nothing about
        for j, got in zip(jobs, run(jobs), strict=True):
            self.assertGreaterEqual(len(got['seq']), 1)
            for x, (mark, words) in zip(got['seq'], got['went'], strict=True):
                with self.subTest(state=j['state'], step=x['t']):
                    self.assertTrue(x['t'] and x['says'] and words)
                    self.assertIn(mark, ('ok', 'bad', 'run', 'wait'))

    def test_an_older_hub_without_the_sentences_still_opens_its_steps(self):
        old = {'t': 'Counts pears', 's': '', 'icon': 'gear', 'phase': 'do', 'ext': False}
        got = run([job([], steps=[old], what='Counts fruit.')])[0]
        self.assertEqual(got['seq'][1]['says'], 'Counts fruit.')


class OnlyWhatBrokeIsRed(unittest.TestCase):
    PARTS = ('asc CLI (read-only key)', 'SQLite /data/metrics.db', '⇄ notify: Telegram')

    def broke(self, fail, parts=PARTS, **more):
        got = run([job(list(parts), state='bad', fail=fail, **more)])[0]
        red = [i for i, (mark, _) in enumerate(got['went']) if mark == 'bad']
        self.assertEqual(red, [got['broke']] if got['broke'] >= 0 else [])
        return got['seq'][got['broke']]['t'] if got['broke'] >= 0 else None

    def test_the_step_whose_tool_the_error_names(self):
        self.assertEqual(self.broke('ERROR asc analytics: no report yet'), 'Reads App Store numbers')

    def test_nobody_knows_is_said_not_guessed(self):
        self.assertIsNone(self.broke('last exit code 1'))
        self.assertIsNone(self.broke(None))
        self.assertIsNone(self.broke('asc and sqlite both unhappy'))
        self.assertIsNone(self.broke('asc: paused', name='asc-numbers'))  # the job's own name is in every error it writes
        self.assertIsNone(self.broke('[12:34:1222/1.5:INFO:asc/extensions.cc] done'))  # a program's chatter

    def test_a_job_with_one_working_step_failed_there(self):
        self.assertEqual(self.broke('last exit code 1', ['tar over ssh', '⇄ notify: Telegram']), 'Copies files')


RULES_JS = DOM + """const { rules } = await import(process.argv[1]);
const cases = JSON.parse((await import('node:fs')).readFileSync(0, 'utf8'));
console.log(JSON.stringify(cases.map((r) => rules(r).map((x) => x[1]))));"""


class RuleChips(unittest.TestCase):
    """A chip only for a rule the hub's data shows: none is ever drawn from a guess."""

    def test_each_rule_needs_its_data(self):
        cases = [None, {'phase': 'fixed', 'queued': False},
                 {'phase': 'looking', 'queued': True, 'limit': {'min': 20, 'usd': 2}},
                 {'phase': 'retrying', 'attempt': {'n': 2, 'of': 3}}, {'phase': 'needs_you', 'attempt': {'n': 3}}]
        got = subprocess.run(['node', '--input-type=module', '-e', RULES_JS, os.path.join(ROOT, 'web', 'job-steps.js')],
                             input=json.dumps(cases), capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(got.stdout), [[], [], ['In the queue', 'Stops after 20 min or $2'],
                                                  ['Attempt 2 of 3'], ['Set aside for you']])


if __name__ == '__main__':
    unittest.main()
