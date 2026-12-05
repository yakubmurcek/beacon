"""Canaries plant a known bug by replacing one line of the real code. When that line changes, the canary must say so
on the push that changed it, not crash the nightly run and every canary after it (2026-12-04: a shortened Czech
placeholder stopped the nightly for three nights)."""

import importlib.util
import json
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location('canaries', os.path.join(ROOT, 'scripts', 'canaries.py'))
if _spec is None or _spec.loader is None:
    raise ImportError('scripts/canaries.py did not load')
canaries = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(canaries)


def load():
    with open(os.path.join(ROOT, 'canaries.json'), encoding='utf-8') as f:
        return json.load(f)['canaries']


class CanaryTargets(unittest.TestCase):
    def test_every_replaced_line_is_still_in_its_file(self):
        planted = os.environ.get('CANARY_PLANTED')  # inside a canary's own run its line is gone on purpose
        for c in load():
            if 'replace' not in c or c['name'] == planted:
                continue
            with self.subTest(canary=c['name']), open(os.path.join(ROOT, c['file']), encoding='utf-8') as f:
                self.assertTrue(c['replace'][0] in f.read(),
                              f"{c['file']} changed: point the canary '{c['name']}' in canaries.json at the new line")

    def test_every_file_a_canary_reads_is_there(self):
        for c in load():
            if 'create' in c:  # it makes its file
                continue
            for name in ((c['copy'],) if 'copy' in c else (c['file'],)):  # a copy canary writes its 'file'
                with self.subTest(canary=c['name'], file=name):
                    self.assertTrue(os.path.exists(os.path.join(ROOT, name)),
                                    f"{name} is gone: point the canary '{c['name']}' in canaries.json at its new place")

    def test_a_line_that_moved_is_a_missed_canary_not_a_crash(self):
        gone = {'name': 'gone', 'check': 'test', 'run': 'fast', 'expect': 'x', 'file': 'README.md',
                'replace': ['this line was never in the readme 7f3c', 'y']}
        result = canaries.try_one(gone)
        self.assertFalse(result['caught'])
        self.assertEqual(result['result'], 'could not plant')
        self.assertIn('no longer holds the line', result['tail'])


if __name__ == '__main__':
    unittest.main()
