"""web/first.js in node: which of his moves, and which card waiting on him, comes first."""
import json
import subprocess
import unittest
from pathlib import Path

FIRST = Path(__file__).resolve().parent.parent / 'web' / 'first.js'
STUBS = """
const nothing = { dataset: {} };
Object.assign(global, { window: { BEACON: { timezone: 'UTC' } }, location: { origin: 'http://hub' },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, addEventListener() {},
  requestAnimationFrame: () => 0, MutationObserver: class { observe() {} },
  document: { documentElement: nothing, querySelector: () => null, getElementById: () => null, addEventListener() {} } });
const { moveOrder, cardOrder, isLongLate } = await import('file://' + process.argv[1]);
"""


def run_js(js):
    args = ['--no-warnings', '--input-type=module', '-e', STUBS + js + '\nprocess.exit(0);', str(FIRST)]
    out = subprocess.run(['node', *args], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


class First(unittest.TestCase):
    def test_an_urgent_move_without_a_day_leads_and_weeks_late_ones_come_last(self):
        # the board of 2027-01-01: the urgent one (the archive disk) has no day and sat under everything with one
        self.assertEqual(run_js("""
const t = (name, o) => ({ id: 1, name, priority: null, due: null, updated_at: 1000, ...o });
const all = [t('weeks late', { due: '2026-11-27' }), t('no day', {}), t('today', { due: '2027-01-01T14:00' }),
  t('high', { priority: 2 }), t('late', { due: '2026-12-29' }), t('next week', { due: '2027-01-07' }),
  t('later', { due: '2027-02-07' }), t('urgent', { priority: 1 }), t('low', { priority: 4 }),
  t('high, weeks late', { priority: 2, due: '2026-12-01' }), t('urgent, weeks late', { priority: 1, due: '2026-11-30' }),
  t('urgent, put off to tomorrow', { priority: 1, due: '2027-01-02' }), t('no day, just touched', { updated_at: 2000 })];
console.log(JSON.stringify(all.sort(moveOrder('2027-01-01')).map((x) => x.name)));"""),
                         ['urgent', 'urgent, weeks late', 'today', 'late', 'high', 'no day, just touched', 'no day',
                          'low', 'urgent, put off to tomorrow', 'next week', 'later', 'high, weeks late', 'weeks late'])

    def test_two_times_on_one_day_go_by_the_clock(self):
        self.assertEqual(run_js("""
const at = (time, updated_at) => ({ id: 1, due: '2027-01-01T' + time, updated_at });
console.log(JSON.stringify([at('16:00', 3000), at('09:30', 1000), at('09:00', 2000)].sort(moveOrder('2027-01-01'))
  .map((x) => x.due.slice(11))));"""), ['09:00', '09:30', '16:00'])

    def test_a_day_passed_two_weeks_ago_is_late_and_one_more_is_long_late(self):
        self.assertEqual(run_js("""
console.log(JSON.stringify(['2026-12-18', '2026-12-17T09:00', '2027-03-01', null].map((due) =>
  isLongLate({ id: 1, due, updated_at: 0 }, '2027-01-01'))));"""), [False, True, False, False])

    def test_the_card_of_an_urgent_task_leads_and_housekeeping_waits(self):
        self.assertEqual(run_js("""
const DAY = 86400, now = 100 * DAY;
const q = (name, days, o) => ({ id: 1, name, blocking: false, task_priority: null, created_at: now - days * DAY, ...o });
const all = [q('chore', 0.1), q('paused', 2, { blocking: true }), q('paused, newer', 1, { blocking: true }),
  q('paused, high', 7, { blocking: true, task_priority: 2 }), q('urgent', 5, { blocking: true, task_priority: 1 }),
  q('paused for weeks', 20, { blocking: true, task_priority: 2 }),
  q('urgent for weeks', 27, { blocking: true, task_priority: 1 })];
console.log(JSON.stringify(all.sort(cardOrder(now)).map((x) => x.name)));"""),
                         ['urgent', 'urgent for weeks', 'paused, high', 'paused, newer', 'paused', 'chore',
                          'paused for weeks'])


if __name__ == '__main__':
    unittest.main()
