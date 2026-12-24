"""His own hours (hub/hours.py): spans from his typed messages back to the reply each answers, a cap for time away,
wall-clock merging across sessions, an even split between projects worked at once, and local days."""
import datetime
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tasks import ROOT  # sets the example settings, never the box's own

sys.path.insert(0, os.path.join(ROOT, 'hub'))
import hours
from store import Store

TZ = ZoneInfo('Europe/Prague')
MIN = 60
A, B, C = (f'{i}0000000-0000-4000-8000-000000000000' for i in range(1, 4))


def at(day, hh, mm=0):
    return datetime.datetime.fromisoformat(f'{day}T{hh:02d}:{mm:02d}:00').replace(tzinfo=TZ).timestamp()


def iso(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.UTC).strftime('%Y-%m-%dT%H:%M:%S.000Z')


def corpus(path, rows):
    con = sqlite3.connect(path)
    con.execute('CREATE TABLE items (id TEXT PRIMARY KEY, source TEXT NOT NULL, kind TEXT NOT NULL, thread_id TEXT, '
                'sender TEXT, recipients TEXT, ts TEXT NOT NULL, text TEXT NOT NULL, meta_json TEXT, original_path TEXT)')
    for i, (tid, sender, ts, text, cwd) in enumerate(rows):
        con.execute('INSERT INTO items VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, NULL)',
                    (str(i), 'claude-sessions', 'session', tid, sender, iso(ts), text,
                     json.dumps({'cwd': cwd, 'host': 'box-a'})))
    con.commit()
    con.close()


class OnDay(Store):
    def today(self):
        return '2026-12-14'


class Spans(unittest.TestCase):
    RULE = (15 * MIN, 2 * MIN, hours.rules()['not_his'])

    def test_a_message_counts_back_to_the_reply_it_answers(self):
        items = [(0, 'assistant', 'Done.'), (5 * MIN, 'user', 'now the next one')]
        self.assertEqual(hours.spans(items, *self.RULE), [(0, 5 * MIN)])

    def test_after_a_long_break_or_as_a_first_message_only_the_writing_counts(self):
        items = [(0, 'user', 'start'), (MIN, 'assistant', 'ok'), (61 * MIN, 'user', 'back again')]
        self.assertEqual(hours.spans(items, *self.RULE), [(-2 * MIN, 0), (59 * MIN, 61 * MIN)])

    def test_scripts_and_harness_notices_are_not_him(self):
        items = [(0, 'assistant', 'x'), (MIN, 'user', 'Your response above was cut off mid-stream. Resume'),
                 (2 * MIN, 'user', '<task-notification> agent done'), (3 * MIN, 'user', '<channel source="beacon">'),
                 (4 * MIN, 'user', '<system-reminder>x</system-reminder>\n<side-sessions-event>None is working'),
                 (5 * MIN, 'user', '<ci-monitor-event>"Auto-fix" is watching')]
        self.assertEqual(hours.spans(items, *self.RULE), [])


class Split(unittest.TestCase):
    def test_overlapping_time_counts_once_and_is_shared(self):
        out = hours.split({'beacon': [(0, 10 * MIN)], 'app': [(5 * MIN, 15 * MIN)], 'x': [(20 * MIN, 20 * MIN)]})
        self.assertEqual(sum(b - a for a, b, _ in out), 15 * MIN)
        mins = {}
        for a, b, shares in out:
            for p, s in shares.items():
                mins[p] = mins.get(p, 0) + (b - a) * s / MIN
        self.assertEqual(mins, {'beacon': 7.5, 'app': 7.5})

    def test_two_sessions_in_one_project_count_the_union(self):
        out = hours.split({'beacon': [(0, 10 * MIN), (5 * MIN, 12 * MIN)]})
        self.assertEqual(sum(b - a for a, b, _ in out), 12 * MIN)

    def test_a_slice_over_midnight_goes_to_both_days(self):
        days = hours.per_day([(at('2026-12-01', 23, 50), at('2026-12-02', 0, 10), {'beacon': 1.0})],
                             ['2026-12-01', '2026-12-02'], TZ)
        self.assertEqual([d['projects'] for d in days], [{'beacon': 10}, {'beacon': 10}])

    def test_a_day_is_the_sum_of_its_projects(self):
        thirds = {'a': 1 / 3, 'b': 1 / 3, 'c': 1 / 3}
        day = hours.per_day([(0, 4.5 * MIN, thirds), (10 * MIN, 10.5 * MIN, {'d': 1.0})], ['1970-01-01'], TZ)[0]
        self.assertEqual(day['minutes'], sum(day['projects'].values()))
        self.assertEqual(day['projects'], {'a': 2, 'b': 2, 'c': 2})


class View(unittest.TestCase):
    def test_his_hours_per_project_per_day_from_the_corpus(self):
        with tempfile.TemporaryDirectory() as tmp:
            day = '2026-12-14'
            corpus(os.path.join(tmp, 'corpus.db'), [
                # he drives Beacon: 10 min reading and typing
                (A, 'user', at(day, 9), 'fix the nav', '/root/projects/beacon'),
                (A, 'assistant', at(day, 9, 5), 'Fixed.', '/root/projects/beacon'),
                (A, 'user', at(day, 9, 15), 'now the footer', '/root/projects/beacon'),
                # meanwhile the app: 9:04 -> 9:06 and 9:08 -> 9:20, partly at the same time as Beacon
                (B, 'user', at(day, 9, 6), 'paywall copy', '/root/projects/iDontVapeApp'),
                (B, 'assistant', at(day, 9, 8), 'Draft ready.', '/root/projects/iDontVapeApp'),
                (B, 'user', at(day, 9, 20), 'shorter', '/root/projects/iDontVapeApp'),
                # an agent run: one prompt, never his time
                (C, 'user', at(day, 10), 'You clean the task list.', '/root/projects/beacon'),
                (C, 'assistant', at(day, 10, 30), 'Cleaned.', '/root/projects/beacon'),
            ])
            store = OnDay(os.path.join(tmp, 'usage.db'))
            v = hours.Hours(store, corpus_db=os.path.join(tmp, 'corpus.db')).view(2)
        self.assertTrue(v['corpus']['ok'])
        self.assertEqual([d['date'] for d in v['days']], ['2026-12-13', day])
        # wall clock 8:58-9:00 and 9:04-9:20 = 18 min; 9:05-9:06 and 9:08-9:15 are shared half and half
        self.assertEqual(v['days'][1]['minutes'], 18)
        self.assertEqual(v['days'][1]['projects'], {'iDontVapeApp': 10, 'beacon': 8})
        self.assertEqual(v['minutes'], 18)
        self.assertEqual([p['key'] for p in v['projects']], ['iDontVapeApp', 'beacon'])

    def test_no_corpus_says_so(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, 'usage.db'))
            v = hours.Hours(store, corpus_db=os.path.join(tmp, 'missing.db')).view(7)
        self.assertFalse(v['corpus']['ok'])
        self.assertEqual(len(v['days']), 7)
        self.assertEqual(v['minutes'], 0)


if __name__ == '__main__':
    unittest.main()
