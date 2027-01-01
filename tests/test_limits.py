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
import guards
import limits
import safety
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
        self.assertEqual(by_id(at(hi))['merge-gate']['now'],
                         f'Outside merge hours · again at {lo}:00 · its switches not reported')

    def test_the_built_in_merge_rule_has_its_own_line(self):
        with open(limits.MERGE_DEFAULT, encoding='utf-8') as f:
            rules = json.load(f)
        lo, hi = rules['hours']
        line = by_id(at(lo))['merge-default']
        self.assertIn('1 project listed as yours', line['rule'])  # the example settings' lists
        self.assertIn(f"at most {rules['per_day']} a day in each", line['rule'])
        self.assertIn(f'Merges {lo}:00 to {hi}:00, every day', line['rule'])
        self.assertIn('client sites (1)', line['rule'])
        self.assertEqual((line['state'], by_id(at(hi))['merge-default']['state']), ('open', 'closed'))
        off = next(x for x in limits.view(at(lo), {'stopped': 'x', 'repos': {}}, at(lo)) if x['id'] == 'merge-default')
        self.assertEqual(off['state'], 'broken')
        with mock.patch.dict(limits.CONFIG, {'agent': {}}):
            self.assertNotIn('merge-default', by_id(at(lo)))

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

    def agent_lines(self, **units):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(limits, 'units_dir', return_value=d):
            for name, env in units.items():
                with open(os.path.join(d, name.replace('_', '-') + '.service'), 'w', encoding='utf-8') as f:
                    f.write('[Service]\n' + ''.join(f'Environment=TASK_AGENT_{k}={v}\n' for k, v in env.items()))
            return by_id(at(12))

    def test_the_task_agents_caps_are_its_units(self):
        got = self.agent_lines(task_agent={'MAX_RUNS': 100000, 'DAILY_USD': 100000, 'WEEK_PCT': 100},
                               task_agent_moves={'TAPPED': 1, 'MAX_RUNS': 10})
        self.assertIn("No daily limit on runs or work · stops when the week's plan is used up", got['agent-cap']['rule'])
        self.assertNotIn('30 runs', got['agent-cap']['rule'])
        self.assertEqual(got['agent-moves']['rule'],
                         'At most 10 runs in 24 h · stops for the day past 25 USD of work at API prices')
        got = self.agent_lines(task_agent={'MAX_RUNS': 12}, task_agent_2={'MAX_RUNS': 12})
        self.assertIn('At most 12 runs in 24 h · stops for the day past 100 USD', got['agent-cap']['rule'])
        self.assertIn('90 % of the week', got['agent-cap']['rule'])
        self.assertNotIn('agent-moves', got)
        self.assertIn("as many at once as fit in the day's money (each sets aside the 40 USD it may spend)",
                      got['agent-cap']['rule'])
        self.assertIn('in free memory: each sets aside what runs on its product took '
                      '(2.0 GB until known), 1.5 GB always stays free', got['agent-cap']['rule'])
        self.assertIn('the 15 USD', self.agent_lines(task_agent={'RUN_USD': 15})['agent-cap']['rule'])
        self.assertIn('3.0 GB until known', self.agent_lines(task_agent={'RUN_MB': 3072})['agent-cap']['rule'])
        self.assertIn('No limit on runs', self.agent_lines(task_agent={'MAX_RUNS': 100000})['agent-cap']['rule'])

    def test_finish_only_shows_on_the_agents_line(self):
        self.assertIn('Only finishes open PRs', self.agent_lines(task_agent={'FINISH_ONLY': 1})['agent-cap']['rule'])
        self.assertNotIn('Only finishes', self.agent_lines(task_agent={'MAX_RUNS': 12})['agent-cap']['rule'])

    def test_the_tries_of_a_failed_run_are_read_from_the_agents_file(self):
        text = limits.source_text(limits.TASK_AGENT)
        self.assertEqual(limits.tries(text), [5, 20])
        other = text.replace('AGAIN = (5 * 60, 20 * 60)', 'AGAIN = (60, 10 * 60, 30 * 60)')
        with mock.patch.object(limits, 'source_text', return_value=other):
            self.assertEqual(guards.tries_words(), '4 tries, then it is yours')
            self.assertIn('Failed: again after 1, 10 and 30 min, the 4th is yours', safety.tasks_again(None))
        with mock.patch.object(limits, 'source_text', return_value=text.replace('(5 * 60, 20 * 60)', '(5 * 60,)')):
            self.assertIn('Failed: again after 5 min, the 2nd is yours', safety.tasks_again(None))
        self.assertEqual([safety.ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 103, 111)],
                         ['1st', '2nd', '3rd', '4th', '11th', '12th', '13th', '21st', '22nd', '103rd', '111th'])

    def test_caps_of_a_machine_not_read_here_are_said_to_be_unknown(self):
        self.assertIn('Its caps are not known here · without its own: at most 30 runs', self.agent_lines()['agent-cap']['rule'])

    def test_the_event_rides_show_the_planners_cap(self):
        cap = limits.constants(limits.TRIPS)['DAILY']
        self.assertIn(f'At most {cap} questions a day', by_id(at(12))['event-rides']['rule'])

    def test_the_job_market_says_when_a_missing_file_alarms(self):
        self.assertIn('not here by 4:00 · or when no change file came for over 2 days', by_id(at(12))['job-market']['rule'])

    def test_the_job_scout_shows_its_nightly_caps(self):
        scout = by_id(at(12))['job-scout']
        self.assertIn('At most 3 model runs a night, 30 openings each', scout['rule'])
        self.assertIn('at most 30 LinkedIn ads, one call every 5 min', scout['rule'])

    def test_the_sales_notice_shows_its_hour(self):
        self.assertIn('from Friday 15:00 to Sunday', by_id(at(12))['sales-week']['rule'])

    def test_the_brain_index_shows_the_cap_of_the_script_that_spends(self):
        with tempfile.TemporaryDirectory() as d:
            script = os.path.join(d, 'embed.py')
            with mock.patch.object(limits, 'BRAIN_EMBED', script):
                self.assertNotIn('brain-embed', by_id(at(12)))  # no such index on this box: no line
                with open(script, 'w', encoding='utf-8') as f:
                    f.write('DAILY_TOKENS = 5_000_000\n')
                self.assertIn('at most 5 million tokens', by_id(at(12))['brain-embed']['rule'])
                with open(script, 'w', encoding='utf-8') as f:
                    f.write('OTHER = 1\n')
                self.assertEqual(by_id(at(12))['brain-embed']['state'], 'broken')

    def test_the_iphone_job_shows_its_hours_and_caps(self):
        with tempfile.TemporaryDirectory() as d:
            script = os.path.join(d, 'iphone-watch.py')
            with mock.patch.object(limits, 'IPHONE_WATCH', script):
                self.assertNotIn('iphone-watch', by_id(at(12)))  # no such job here: no line
                with open(script, 'w', encoding='utf-8') as f:
                    f.write("HOURS = (9, 22)\nGAP_H = 3\nMAX_MIN = 60\nMAX_USD = 10\nTAG = 'iphone-test'\n")
                line = by_id(at(12))['iphone-watch']
                self.assertIn('Only 9:00 to 22:00, only when a task tagged iphone-test waits', line['rule'])
                self.assertIn('3 h apart · each at most 60 min and 10 USD', line['rule'])
                self.assertEqual(line['state'], 'open')
                self.assertEqual(by_id(at(23))['iphone-watch']['state'], 'closed')
                with open(script, 'w', encoding='utf-8') as f:
                    f.write('OTHER = 1\n')
                self.assertEqual(by_id(at(12))['iphone-watch']['state'], 'broken')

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


class GateSwitches(unittest.TestCase):
    """The merge gate's switches, sent by its box's collector (collector/host.py gate), on the card."""

    def setUp(self):
        with open(os.path.join(ROOT, '.agent', 'automerge.json'), encoding='utf-8') as f:
            self.rules = json.load(f)
        self.repo, (self.lo, self.hi), self.cap = self.rules['repo'], self.rules['hours'], self.rules['per_day']

    def line(self, hour, gate, seen_ago=60):
        t = at(hour)
        return next(x for x in limits.view(t, gate, t - seen_ago) if x['id'] == 'merge-gate')

    def report(self, merged=0, breaker='', stopped=''):
        return {'stopped': stopped, 'every': '', 'repos': {self.repo: {'merged_24h': merged, 'breaker': breaker}}}

    def test_merging_only_when_its_box_says_nothing_stops_it(self):
        got = self.line(self.lo, self.report(merged=2))
        self.assertEqual((got['state'], got['now']), ('open', f'Merging · until {self.hi}:00 · 2 of {self.cap} in 24 h'))
        self.assertEqual(self.line(self.lo, self.report(stopped='x'))['now'],
                         'Switched off · nothing merges until it is started again')
        self.assertEqual(self.line(self.lo, self.report(breaker='reverted'))['state'], 'broken')
        self.assertEqual(self.line(self.lo, self.report(merged=self.cap))['now'],
                         f'Done for now: {self.cap} of {self.cap} in 24 h')

    def test_an_old_or_missing_report_claims_only_the_hours(self):
        for got in (self.line(self.lo, None), self.line(self.lo, self.report(), seen_ago=3600)):
            self.assertEqual(got['now'], f'Inside merge hours · until {self.hi}:00 · its switches not reported')

    def test_the_collector_reads_the_gates_files(self):
        sys.path.insert(0, os.path.join(ROOT, 'collector'))
        import host
        with tempfile.TemporaryDirectory() as d, mock.patch.object(host, 'GATE_STATE', d), \
                mock.patch.object(host, 'GATE_CONTROL', d):
            self.assertIsNone(host.gate(1000.0))  # never merged here: not the gate's box
            with open(os.path.join(d, 'automerged.json'), 'w', encoding='utf-8') as f:
                json.dump({'o/a': [{'at': 99000.0}, {'at': 1.0}], '_stopped': {'o/b': 'reverted "x"'}}, f)
            with open(os.path.join(d, 'stopped'), 'w', encoding='utf-8') as f:
                f.write('stop\n')
            self.assertFalse(host.gate(100000.0)['paused'])
            with open(os.path.join(d, 'paused'), 'w', encoding='utf-8') as f:
                f.write('2026-01-01 10:00\n')
            got = host.gate(100000.0)
        self.assertTrue(got['paused'])
        self.assertEqual(got['stopped'], 'stop')
        self.assertEqual(got['repos']['o/a'], {'merged_24h': 1, 'breaker': ''})
        self.assertEqual(got['repos']['o/b']['breaker'], 'reverted "x"')

    def test_the_collector_looks_where_the_gate_writes(self):
        with open(os.path.join(ROOT, 'collector', 'host.py'), encoding='utf-8') as f:
            collector = f.read()
        with open(limits.TASK_AGENT, encoding='utf-8') as f:
            agent = f.read()
        for name, mine in (('STATE', 'GATE_STATE'), ('CONTROL', 'GATE_CONTROL')):
            theirs = re.search(rf"^{name} = (.+)$", agent, re.M)
            ours = re.search(rf"^{mine} = (.+)$", collector, re.M)
            self.assertIsNotNone(theirs and ours)
            self.assertEqual(theirs.group(1), ours.group(1).replace('GATE_STATE', 'STATE'))


# An hour window or a daily cap: a comparison with the clock's hour or weekday, a QUIET/WAKE hours constant, a
# *_A_DAY or DAY_CAP constant, or a rules file's per_day.
LIMIT = re.compile(r"\bhour\s*(<|>|<=|>=|==|!=|in\b)|(<|>|<=|>=)\s*[\w.]*\bhour\b|tm_hour|\.weekday\(\)\s*(==|!=|<|>|in)"
                   r"|^(QUIET|WAKE|[A-Z_]*_A_DAY|[A-Z_]*_PER_DAY|[A-Z_]*DAILY[A-Z_]*|DAY_CAP)\s*=|rules\.get\('per_day'")


class NothingHides(unittest.TestCase):
    """His rule (2026-12-13): a job's hours and caps show on Beacon. A new one in the hub or the task agent fails
    here until hub/limits.py shows it (add its function or constant to COVERS and a line to view())."""

    def test_every_hour_window_and_daily_cap_is_shown(self):
        files = [os.path.join(ROOT, 'client', 'task-agent'), *sorted(glob.glob(os.path.join(ROOT, 'hub', '*.py'))),
                 *sorted(glob.glob(os.path.join(ROOT, 'jobsearch', '*.py')))]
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
