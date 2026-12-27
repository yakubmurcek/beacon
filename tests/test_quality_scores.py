"""The quality baseline only moves one way: lint and type-error counts down, coverage and mutation scores up."""

import importlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))

ratchet = importlib.import_module('ratchet')
scores = importlib.import_module('scores')


class BaselineDirection(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()) / 'quality-baseline.json'
        self.old = {'lint': {'C901': 10}, 'at_most': {'pyright hub': 5}, 'at_least': {'coverage hub %': 70.0}}

    def raised(self, now, before=None):
        self.tmp.write_text(json.dumps(now))
        shown = mock.Mock(returncode=0, stdout=json.dumps(before or self.old))
        with mock.patch.object(ratchet, 'BASELINE', self.tmp), mock.patch.object(ratchet.subprocess, 'run', return_value=shown):
            return ratchet.baseline_raised('HEAD~1')

    def test_better_numbers_are_not_loosening(self):
        self.assertFalse(self.raised({'lint': {'C901': 9}, 'at_most': {'pyright hub': 4}, 'at_least': {'coverage hub %': 71.0}}))

    def test_each_way_of_loosening_is_caught(self):
        for now in (
            {'lint': {'C901': 11}, 'at_most': {'pyright hub': 5}, 'at_least': {'coverage hub %': 70.0}},
            {'lint': {'C901': 10}, 'at_most': {'pyright hub': 6}, 'at_least': {'coverage hub %': 70.0}},
            {'lint': {'C901': 10}, 'at_most': {'pyright hub': 5}, 'at_least': {'coverage hub %': 69.9}},
            {'lint': {'C901': 10}, 'at_most': {}, 'at_least': {'coverage hub %': 70.0}},
            {'lint': {'C901': 10}, 'at_most': {'pyright hub': 5}, 'at_least': {}},
        ):
            with self.subTest(now=now):
                self.assertTrue(self.raised(now))

    def test_the_old_flat_file_reads_as_lint_counts(self):
        self.assertTrue(self.raised({'lint': {'C901': 11}}, before={'C901': 10}))
        self.assertFalse(self.raised({'lint': {'C901': 10}}, before={'C901': 10}))

    def test_a_value_that_is_no_finite_number_is_refused(self):
        """NaN compares as neither worse nor better: it passed as "not raised" (review of #225)."""
        for bad in (float('nan'), float('inf'), float('-inf'), '36', None, True, [36]):
            for section, key in (('lint', 'C901'), ('at_most', 'pyright hub'), ('at_least', 'coverage hub %')):
                now = json.loads(json.dumps(self.old))
                now[section][key] = bad
                with self.subTest(section=section, bad=bad), self.assertRaisesRegex(SystemExit, 'not a finite number'):
                    self.raised(now)
        with self.assertRaisesRegex(SystemExit, 'not a finite number'):
            self.raised(self.old, before={'lint': {'C901': float('nan')}})


class LintRatchet(unittest.TestCase):
    def run_main(self, found, baseline, *argv):
        tmp = Path(tempfile.mkdtemp()) / 'quality-baseline.json'
        tmp.write_text(json.dumps({'lint': baseline, 'at_least': {}, 'at_most': {}}))
        counted = {rule: ratchet.Counter({'hub/a.py': n}) for rule, n in found.items()}
        with mock.patch.object(ratchet, 'BASELINE', tmp), mock.patch.object(ratchet, 'ruff_findings', return_value=counted), \
                mock.patch.object(ratchet, 'biome_findings', return_value={}), \
                mock.patch.object(ratchet, 'changed_files', return_value=set()), \
                mock.patch.object(sys, 'argv', ['ratchet.py', *argv]), mock.patch('builtins.print') as shown:
            code = ratchet.main()
        said = ' '.join(str(call.args[0]) for call in shown.call_args_list)
        return code, json.loads(tmp.read_text())['lint'], said

    def test_a_count_at_its_baseline_passes_and_one_above_fails(self):
        self.assertEqual(self.run_main({'C901': 10}, {'C901': 10})[0], 0)
        code, _, said = self.run_main({'C901': 11}, {'C901': 10})
        self.assertEqual(code, 1)
        self.assertIn('adds lint findings', said)

    def test_9999_findings_against_nan_do_not_pass(self):
        with self.assertRaisesRegex(SystemExit, 'C901 is nan'):
            self.run_main({'C901': 9999}, {'C901': float('nan')})

    def test_a_baseline_behind_the_count_fails_until_updated(self):
        # Two findings of slack let the 'too complex function' canary slip under C901.
        code, held, said = self.run_main({'C901': 8, 'B015': 1}, {'C901': 10, 'B015': 1})
        self.assertEqual((code, held), (1, {'C901': 10, 'B015': 1}))
        self.assertIn('C901 10 → 8', said)
        self.assertNotIn('B015', said)
        self.assertEqual(self.run_main({'C901': 8, 'B015': 1}, {'C901': 10, 'B015': 1}, '--update')[:2],
                         (0, {'B015': 1, 'C901': 8}))

    def test_a_new_finding_wins_over_behind(self):
        code, _, said = self.run_main({'C901': 8, 'B015': 2}, {'C901': 10, 'B015': 1})
        self.assertEqual(code, 1)
        self.assertIn('adds lint findings', said)


class ScoreJudge(unittest.TestCase):
    def judge(self, now, section, held, update=False):
        tmp = Path(tempfile.mkdtemp()) / 'quality-baseline.json'
        tmp.write_text(json.dumps({'lint': {}, section: held}))
        with mock.patch.object(scores, 'BASELINE', tmp), mock.patch('builtins.print'):
            code = scores.judge(now, section, update)
        return code, json.loads(tmp.read_text())[section]

    def test_a_score_against_nan_or_infinity_does_not_pass(self):
        for section, bad in (('at_least', float('nan')), ('at_least', float('-inf')), ('at_most', float('inf'))):
            with self.subTest(section=section, bad=bad), self.assertRaisesRegex(SystemExit, 'not a finite number'):
                self.judge({'x': 1.0}, section, {'x': bad})

    def test_coverage_may_only_go_up(self):
        self.assertEqual(self.judge({'coverage hub %': 69.9}, 'at_least', {'coverage hub %': 70.0})[0], 1)
        code, held = self.judge({'coverage hub %': 72.5}, 'at_least', {'coverage hub %': 70.0}, update=True)
        self.assertEqual((code, held), (0, {'coverage hub %': 72.5}))

    def test_type_errors_may_only_go_down(self):
        self.assertEqual(self.judge({'pyright hub': 6}, 'at_most', {'pyright hub': 5})[0], 1)
        code, held = self.judge({'pyright hub': 3}, 'at_most', {'pyright hub': 5}, update=True)
        self.assertEqual((code, held), (0, {'pyright hub': 3}))

    def test_a_machine_dependent_floor_moves_only_in_ci(self):
        held = {'coverage collector %': 50.0}
        with mock.patch.dict(os.environ, {'GITHUB_ACTIONS': ''}):
            self.assertEqual(self.judge({'coverage collector %': 52.7}, 'at_least', held, update=True), (0, held))
        with mock.patch.dict(os.environ, {'GITHUB_ACTIONS': 'true'}):
            self.assertEqual(self.judge({'coverage collector %': 52.7}, 'at_least', held, update=True)[1],
                             {'coverage collector %': 52.7})

    def test_without_update_the_file_is_left_alone(self):
        self.assertEqual(self.judge({'pyright hub': 3}, 'at_most', {'pyright hub': 5})[1], {'pyright hub': 5})
        self.assertEqual(self.judge({'pyright hub': 5}, 'at_most', {'pyright hub': 5}), (0, {'pyright hub': 5}))

    def test_a_type_baseline_behind_the_count_fails_until_updated(self):
        # One error of slack is one new error nobody sees (the 'type error' canary stayed green that way).
        self.assertEqual(self.judge({'pyright hub': 4}, 'at_most', {'pyright hub': 5})[0], 1)
        self.assertEqual(self.judge({'pyright hub': 4}, 'at_most', {'pyright hub': 5}, update=True), (0, {'pyright hub': 4}))

    def test_a_coverage_floor_may_lag_by_the_slack_and_no_more(self):
        held = {'coverage hub %': 70.0}
        self.assertEqual(self.judge({'coverage hub %': 70.0 + scores.COVERAGE_SLACK}, 'at_least', held)[0], 0)
        self.assertEqual(self.judge({'coverage hub %': 70.1 + scores.COVERAGE_SLACK}, 'at_least', held)[0], 1)
        self.assertEqual(self.judge({'coverage hub %': 75.0}, 'at_least', held, update=True), (0, {'coverage hub %': 75.0}))

    def test_the_behind_message_gives_the_command_for_its_section(self):
        for section, key, now, what in (('at_least', 'coverage hub %', 75.0, 'coverage'), ('at_most', 'pyright hub', 3, 'types')):
            tmp = Path(tempfile.mkdtemp()) / 'quality-baseline.json'
            tmp.write_text(json.dumps({'lint': {}, section: {key: 70.0 if section == 'at_least' else 5}}))
            with mock.patch.object(scores, 'BASELINE', tmp), mock.patch('builtins.print') as shown:
                self.assertEqual(scores.judge({key: now}, section, False), 1)
            said = ' '.join(str(call.args[0]) for call in shown.call_args_list)
            self.assertIn(f'python scripts/scores.py {what} --update', said)

    def test_a_machine_dependent_floor_is_never_behind(self):
        # The runner's tools move it, and off CI `--update` would not write it: "behind" would have no way out.
        held = {'coverage collector %': 50.0}
        for ci in ('', 'true'):
            with self.subTest(ci=ci), mock.patch.dict(os.environ, {'GITHUB_ACTIONS': ci}):
                self.assertEqual(self.judge({'coverage collector %': 54.1}, 'at_least', held), (0, held))
                self.assertEqual(self.judge({'coverage collector %': 49.9}, 'at_least', held)[0], 1)

    def test_worse_wins_over_behind(self):
        # The canaries expect the "adds type errors" text even while another area's baseline is behind.
        tmp = Path(tempfile.mkdtemp()) / 'quality-baseline.json'
        tmp.write_text(json.dumps({'lint': {}, 'at_most': {'pyright hub': 5, 'pyright client': 9}}))
        with mock.patch.object(scores, 'BASELINE', tmp), mock.patch('builtins.print') as shown:
            code = scores.judge({'pyright hub': 6, 'pyright client': 1}, 'at_most', False)
        said = ' '.join(str(call.args[0]) for call in shown.call_args_list)
        self.assertEqual(code, 1)
        self.assertIn('adds type errors', said)
        self.assertNotIn('baseline is behind', said)


class Areas(unittest.TestCase):
    def test_paths_map_to_their_area(self):
        self.assertEqual(scores.area_of('hub/store.py'), 'hub')
        self.assertEqual(scores.area_of(os.path.join(ROOT, 'collector', 'collect.py')), 'collector')
        self.assertEqual(scores.area_of('client/tasks'), 'client')
        self.assertIsNone(scores.area_of('web/app.js'))


if __name__ == '__main__':
    unittest.main()
