"""quality/checks/existing.json (Beacon's checks in the quality kit's terms) names only canaries that exist."""
import json
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return json.load(f)


class QualityChecksTest(unittest.TestCase):
    def test_every_named_canary_is_in_canaries_json(self):
        known = {c['name'] for c in load('canaries.json')['canaries']}
        for check in load('quality', 'checks', 'existing.json')['checks']:
            for name in check.get('canaries', []):
                self.assertIn(name, known, f"{check['concern']} names a canary canaries.json does not have")

    def test_each_concern_once_with_a_tool_and_a_cadence(self):
        checks = load('quality', 'checks', 'existing.json')['checks']
        concerns = [c['concern'] for c in checks]
        self.assertEqual(len(concerns), len(set(concerns)))
        for check in checks:
            self.assertTrue(check['tool'] and check['runs'], check)


if __name__ == '__main__':
    unittest.main()
