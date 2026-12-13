"""When the jobs may act (hub/limits.py): the page reads the jobs' own files, and no hour window or daily cap hides."""
import glob
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tasks import ROOT

sys.path.insert(0, os.path.join(ROOT, 'hub'))
import limits
from settings import TIMEZONE


def at(hour):
    return datetime(2026, 12, 13, hour, 30, tzinfo=ZoneInfo(TIMEZONE)).timestamp()


def by_id(now):
    return {x['id']: x for x in limits.view(now)}


class Limits(unittest.TestCase):
    def test_the_merge_window_is_the_rules_file(self):
        with open(os.path.join(ROOT, '.agent', 'automerge.json'), encoding='utf-8') as f:
            rules = json.load(f)
        lo, hi = rules['hours']
        gate = by_id(at(lo))['merge-gate']
        self.assertIn(f'Only {lo}:00 to {hi}:00', gate['rule'])
        self.assertIn(f"at most {rules['per_day']} a day", gate['rule'])
        self.assertEqual(gate['state'], 'open')
        self.assertEqual(by_id(at(hi))['merge-gate']['state'], 'closed')
        self.assertEqual(by_id(at(hi))['merge-gate']['now'], f'Outside merge hours · again at {lo}:00')

    def test_the_gate_defaults_are_the_gates_own(self):
        with open(limits.TASK_AGENT, encoding='utf-8') as f:
            hours, cap = limits.gate_defaults(f.read())
        self.assertIsNotNone(hours, 'merge_hours no longer reads rules.get("hours", [..]): update limits.gate_defaults')
        self.assertIsNotNone(cap, 'the gate no longer reads rules.get("per_day", n): update limits.gate_defaults')

    def test_each_window_is_tested_as_its_job_tests_it(self):
        self.assertFalse(limits.merge_open(22, 6, 23))  # the gate never wraps: 22-6 never merges
        self.assertTrue(limits.agent_quiet((22, 8), 3))
        self.assertTrue(limits.agent_quiet((1, 6), 12))  # quiet_now's own test: (1, 6) is quiet all day
        self.assertFalse(limits.notify_awake((8, 22), 22))
        self.assertIn('Mondays from 9:00', by_id(at(12))['agent-cap']['now'])
        quiet = by_id(at(23))['agent-quiet']
        self.assertEqual(quiet['state'], 'closed')
        self.assertEqual(by_id(at(12))['agent-quiet']['state'], 'open')

    def test_phone_and_labs_read_their_modules(self):
        sys_notify = limits.constants(limits.NOTIFY)
        phone = by_id(at(12))['phone']
        self.assertIn(f"at most {sys_notify['DAY_CAP']} a day", phone['rule'])
        with mock.patch.dict(os.environ, {'LABS_DAY_CAP': '7'}):
            self.assertIn('At most 7 answers a day', by_id(at(12))['labs']['rule'])

    def test_no_rules_file_means_no_merge_line_and_a_bad_one_says_so(self):
        with mock.patch.object(limits, 'AUTOMERGE', '/nonexistent/automerge.json'):
            self.assertNotIn('merge-gate', by_id(at(12)))
        with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False) as f:
            f.write('{not json')
        try:
            with mock.patch.object(limits, 'AUTOMERGE', f.name):
                line = by_id(at(12))['merge-gate']
            self.assertEqual(line['state'], 'broken')
            self.assertIn('could not be read', line['rule'])
            with open(f.name, 'w', encoding='utf-8') as g:
                g.write('[1, 2]')  # parses, but not a rules object: still one broken line, not a broken page
            with mock.patch.object(limits, 'AUTOMERGE', f.name):
                self.assertEqual(by_id(at(12))['merge-gate']['state'], 'broken')
        finally:
            os.unlink(f.name)


# An hour window or a daily cap: a comparison with the clock's hour or weekday, a QUIET/WAKE hours constant, a
# *_A_DAY or DAY_CAP constant, or a rules file's per_day.
LIMIT = re.compile(r"\bhour\s*(<|>|<=|>=|==|!=|in\b)|(<|>|<=|>=)\s*[\w.]*\bhour\b|tm_hour|\.weekday\(\)\s*(==|!=|<|>|in)"
                   r"|^(QUIET|WAKE|[A-Z_]*_A_DAY|[A-Z_]*_PER_DAY|[A-Z_]*DAILY[A-Z_]*|DAY_CAP)\s*=|rules\.get\('per_day'")


class NothingHides(unittest.TestCase):
    """His rule (2026-12-13): a job's hours and caps show on Beacon. A new one in the hub or the task agent fails
    here until hub/limits.py shows it (add its function or constant to COVERS and a line to view())."""

    def test_every_hour_window_and_daily_cap_is_shown(self):
        files = [os.path.join(ROOT, 'client', 'task-agent'), *sorted(glob.glob(os.path.join(ROOT, 'hub', '*.py')))]
        hidden = []
        for path in files:
            name = os.path.basename(path)
            if name == 'limits.py':
                continue
            owner = None
            with open(path, encoding='utf-8') as f:
                for i, line in enumerate(f, 1):
                    m = re.match(r'\s*(?:async\s+)?def\s+(\w+)', line)
                    if m:  # the nearest function or method above names the line
                        owner = m.group(1)
                    if not LIMIT.search(line):
                        continue
                    const = re.match(r'([A-Z_]+)\s*=', line)
                    key = const.group(1) if const else owner
                    if key not in limits.COVERS.get(name, set()):
                        hidden.append(f'{name}:{i} ({key}): {line.strip()[:80]}')
        self.assertEqual(hidden, [], 'an hour window or daily cap Beacon does not show (hub/limits.py)')


if __name__ == '__main__':
    unittest.main()
