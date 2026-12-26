"""The Week page's data (hub/week.py) on a tiny fixture corpus: which sessions he drove, how they ended, which
project they belong to, the week window, and the join with Beacon's tasks."""
import datetime
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')  # the example settings, never the box's own
sys.path.insert(0, os.path.join(ROOT, 'hub'))
import week  # noqa: E402
from store import Store  # noqa: E402
from tasks import Tasks  # noqa: E402

TZ = ZoneInfo('Europe/Prague')
A, B, C, D, E = (f'{i}0000000-0000-4000-8000-000000000000' for i in range(1, 6))


def iso(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.UTC).strftime('%Y-%m-%dT%H:%M:%S.000Z')


def corpus(path, rows):
    con = sqlite3.connect(path)
    con.execute('CREATE TABLE items (id TEXT PRIMARY KEY, source TEXT NOT NULL, kind TEXT NOT NULL, thread_id TEXT, '
                'sender TEXT, recipients TEXT, ts TEXT NOT NULL, text TEXT NOT NULL, meta_json TEXT, original_path TEXT)')
    for i, (tid, sender, ts, text, host, cwd, *kind) in enumerate(rows):
        con.execute('INSERT INTO items VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, NULL)',
                    (str(i), 'claude-sessions', kind[0] if kind else 'session', tid, sender, iso(ts), text,
                     json.dumps({'cwd': cwd, 'host': host})))
    con.commit()
    con.close()


class Rules(unittest.TestCase):
    def test_window_is_the_last_seven_local_days_or_the_week_before(self):
        start, end, dates = week.window('2026-12-04', 0, TZ)
        self.assertEqual(dates, ['2026-11-28', '2026-11-29', '2026-11-30', '2026-12-01', '2026-12-02', '2026-12-03',
                                 '2026-12-04'])
        self.assertEqual(week.iso_utc(start), '2026-11-27T23:00:00')  # Prague midnight
        self.assertEqual(week.iso_utc(end), '2026-12-04T23:00:00')
        _, end1, dates1 = week.window('2026-12-04', 1, TZ)
        self.assertEqual((dates1[0], dates1[-1]), ('2026-11-21', '2026-11-27'))
        self.assertEqual(end1, start)

    def test_a_long_line_ends_at_a_word(self):
        got = week.first_line('word ' * 100)
        self.assertTrue(got.endswith('word…') and len(got) <= week.LINE_MAX, got)
        self.assertEqual(week.first_line('Short and whole.'), 'Short and whole.')

    def test_the_last_reply_first_line_is_the_state(self):
        self.assertEqual(week.outcome('**✅ Done: the build is up.**\n\nmore'), ('done', 'Done: the build is up.'))
        self.assertEqual(week.outcome('⚠️ Not yet: [the PR](https://x) waits.'), ('stuck', 'Not yet: the PR waits.'))
        self.assertEqual(week.outcome('⚠ No selector'), ('stuck', 'No selector'))
        self.assertEqual(week.outcome('\n❓ Which one?'), ('needs', 'Which one?'))
        self.assertEqual(week.outcome('🟢 Live'), ('done', 'Live'))
        self.assertEqual(week.outcome('Now reading the logs.'), ('none', 'Now reading the logs.'))
        self.assertEqual(week.outcome(''), ('none', ''))

    def test_the_last_line_is_the_next_step(self):
        self.assertEqual(week.next_step('✅ Done.\n\nmore\n\nNext: **play it**', 'more\n\nNext: **play it**\n'),
                         'Next: play it')
        self.assertIsNone(week.next_step('✅ Done.', '✅ Done.'))
        self.assertIsNone(week.next_step('', ''))

    def test_automation_markers_and_harness_notices(self):
        marks = week.markers()
        self.assertIn('[structured-output-enforce]', marks)
        self.assertTrue(week.is_automation('[structured-output-enforce] You MUST call', marks))
        self.assertTrue(week.is_automation('<system-reminder>x</system-reminder>\n<channel source="beacon">', marks))
        self.assertFalse(week.is_automation('fix the login page', marks))
        self.assertFalse(week.is_automation('anything', ()))
        self.assertTrue(week.is_typed('ye but i dont see the sessions'))
        self.assertFalse(week.is_typed('<task-notification>\n<task-id>1</task-id>'))
        self.assertFalse(week.is_typed('<command-name>/clear</command-name>'))
        self.assertFalse(week.is_typed('<system-reminder>only this</system-reminder>'))

    def test_folders_map_like_usage(self):
        self.assertEqual(week.project_of('/home/x/projects/snow-game'), 'snow-game')
        self.assertEqual(week.project_of('C:\\Users\\x\\Projects\\snow-game\\src'), 'snow-game')
        self.assertEqual(week.project_of('/Users/x/Library/Application Support/Claude/scratch-workspaces/a/b'), 'scratch')
        self.assertEqual(week.project_of(''), '(no project)')


class WeekView(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, 'u.db'), 'Europe/Prague')
        self.tasks = Tasks(self.store)
        self.db = os.path.join(self.tmp.name, 'corpus.db')
        now = time.time()
        h = 3600
        proj = '/home/x/projects/'
        corpus(self.db, [
            # A: he drove it on the laptop, finished; linked to a task in "habit-app"
            (A, 'user', now - 5 * h, 'make the icon', 'laptop', proj + 'snow-game'),
            (A, 'user', now - 4 * h, 'bigger', 'laptop', proj + 'snow-game'),
            (A, 'assistant', now - 4.5 * h, '⚠️ halfway', 'laptop', proj + 'snow-game'),
            (A, 'assistant', now - 3.9 * h, '✅ The new icon is in the build.', 'laptop', proj + 'snow-game'),
            # B: he drove it on the devbox, it waits on him; no task, project from its folder
            (B, 'user', now - 3 * h, 'which plan', 'devbox', proj + 'snow-game'),
            (B, 'user', now - 2.5 * h, 'go on', 'devbox', proj + 'snow-game'),
            (B, 'user', now - 2.4 * h, '<task-notification>done</task-notification>', 'devbox', proj + 'snow-game',
             'session-harness'),
            (B, 'assistant', now - 2 * h, '❓ Pick the plan: A or B?\n\n- A: fast\n\n**Say A to go on.**', 'devbox',
             proj + 'snow-game'),
            # C: a script with a marker: an agent run, even with two messages
            (C, 'user', now - 2 * h, '[structured-output-enforce] You MUST', 'devbox', proj + 'beacon'),
            (C, 'user', now - 1.9 * h, 'again', 'devbox', proj + 'beacon'),
            (C, 'assistant', now - 1.8 * h, '✅ ok', 'devbox', proj + 'beacon'),
            # D: one message only (a headless run): an agent run
            (D, 'user', now - 1 * h, 'Classify the lines', 'devbox', proj + 'beacon'),
            (D, 'assistant', now - 0.9 * h, 'done', 'devbox', proj + 'beacon'),
            # E: driven, but in the week before
            (E, 'user', now - 9 * 86400, 'old work', 'gamer', proj + 'beacon'),
            (E, 'user', now - 9 * 86400 + 60, 'more', 'gamer', proj + 'beacon'),
            (E, 'assistant', now - 9 * 86400 + 120, '✅ Old work done.', 'gamer', proj + 'beacon'),
        ])
        t = self.tasks.create({'title': 'New app icon', 'project': 'habit-app', 'status': 'doing'})
        self.tasks.link(t['id'], 'Claude Code:' + A)
        self.icon = t['id']
        done = self.tasks.create({'title': 'Ship the menu', 'project': 'habit-app', 'status': 'todo'})
        self.tasks.update(done['id'], {'status': 'done'})
        today = self.store.today()
        self.tasks.create({'title': 'Send the form', 'project': 'weddings', 'status': 'todo', 'due': today})
        self.tasks.create({'title': 'Far away', 'project': 'weddings', 'status': 'todo', 'due': '2099-01-01'})

    def tearDown(self):
        self.tmp.cleanup()

    def test_this_week(self):
        v = week.Week(self.store, self.tasks, corpus_db=self.db).view(0)
        self.assertTrue(v['corpus']['ok'])
        hero = v['hero']
        self.assertEqual(hero['sessions'], 2)
        self.assertEqual(dict(hero['by_machine']), {'laptop': 1, 'devbox': 1})
        self.assertEqual(hero['agent_runs'], 2)
        self.assertEqual(hero['states'], {'done': 1, 'stuck': 0, 'needs': 1, 'none': 0})
        self.assertEqual(hero['tasks_done'], 1)
        self.assertEqual(len(hero['days']), 7)
        # the session's task decides its project; the other one keeps its folder
        names = {p['key']: p for p in v['projects']}
        self.assertEqual(set(names), {'habit-app', 'snow-game'})
        habit = names['habit-app']
        self.assertEqual((habit['done_n'], habit['open_n'], habit['tracked']), (1, 1, True))
        self.assertEqual([r['text'] for r in habit['done']], ['The new icon is in the build.', 'Ship the menu'])
        self.assertTrue(habit['open'][0]['stale'])  # still "doing" though its session finished
        self.assertFalse(names['snow-game']['tracked'])
        # needs: the date due today, the session that asks him; do now = the date already due
        self.assertEqual([r['text'] for r in v['needs']['dates']], ['Send the form'])
        self.assertFalse(v['needs']['dates'][0]['late'])  # due today is not late yet
        self.assertEqual([r['text'] for r in v['needs']['waiting']], ['Pick the plan: A or B?'])
        self.assertEqual(v['gaps'], {'untracked': [('devbox', 1)], 'stale_doing': 1})
        self.assertEqual(v['now']['text'], 'Send the form')  # due today: its date has come, it goes first
        self.assertEqual(v['needs']['waiting'][0]['next'], 'Say A to go on.')

    def test_the_week_before(self):
        v = week.Week(self.store, self.tasks, corpus_db=self.db).view(1)
        self.assertEqual(v['hero']['sessions'], 1)
        self.assertEqual(v['hero']['by_machine'], [('gamer', 1)])
        self.assertEqual(v['hero']['tasks_done'], 0)
        self.assertEqual([p['key'] for p in v['projects']], ['beacon'])

    def test_no_corpus_is_an_empty_state_not_a_crash(self):
        v = week.Week(self.store, self.tasks, corpus_db=os.path.join(self.tmp.name, 'missing.db')).view(0)
        self.assertFalse(v['corpus']['ok'])
        self.assertEqual(v['hero']['sessions'], 0)
        self.assertEqual(v['hero']['tasks_done'], 1)
        self.assertEqual([p['key'] for p in v['projects']], ['habit-app'])

    def test_store_project_wins_over_the_folder(self):
        self.store.ingest('devbox', [{'id': 'e1', 'machine': 'devbox', 'agent': 'Claude Code',
                                      'session': 'Claude Code:' + B, 'project': 'weddings', 'ts': time.time() - 7000,
                                      'kind': 'prompt', 'text': 'x'}])
        v = week.Week(self.store, self.tasks, corpus_db=self.db).view(0)
        self.assertIn('weddings', {p['key'] for p in v['projects']})
        self.assertNotIn('snow-game', {p['key'] for p in v['projects']})


class ReviewFixes(unittest.TestCase):
    """Each case here broke once: typed text hidden behind a reminder, a broken corpus file, finished tasks lost."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, 'u.db'), 'Europe/Prague')
        self.tasks = Tasks(self.store)
        self.db = os.path.join(self.tmp.name, 'corpus.db')

    def tearDown(self):
        self.tmp.cleanup()

    def view(self):
        return week.Week(self.store, self.tasks, corpus_db=self.db).view(0)

    def test_typed_text_after_a_reminder_counts_as_his(self):
        now, h, cwd = time.time(), 3600, '/home/x/projects/snow-game'
        corpus(self.db, [
            # the ingestor files a typed message that opens with a reminder as session-harness
            (A, 'user', now - 3 * h, 'fix the menu', 'laptop', cwd),
            (A, 'user', now - 2 * h, '<system-reminder>ctx</system-reminder>\nand the icon too', 'laptop', cwd,
             'session-harness'),
            (A, 'assistant', now - 1.5 * h, '✅ Both fixed.', 'laptop', cwd),
            # a reminder with nothing typed after it is still not his
            (B, 'user', now - 3 * h, 'one run', 'laptop', cwd),
            (B, 'user', now - 2 * h, '<system-reminder>only this</system-reminder>', 'laptop', cwd, 'session-harness'),
            (B, 'assistant', now - 1.5 * h, '✅ ok', 'laptop', cwd),
            # the first message itself behind a reminder: driven, and the reminder is not the opener
            (C, 'user', now - 3 * h, '<system-reminder>ctx</system-reminder>\nstart the game', 'laptop', cwd,
             'session-harness'),
            (C, 'user', now - 2 * h, 'go on', 'laptop', cwd),
            (C, 'assistant', now - 1.5 * h, '⚠️ Half there.', 'laptop', cwd),
        ])
        hero = self.view()['hero']
        self.assertEqual(hero['sessions'], 2)
        self.assertEqual(hero['states'], {'done': 1, 'stuck': 1, 'needs': 0, 'none': 0})

    def test_a_broken_corpus_file_is_the_empty_state(self):
        with open(self.db, 'wb') as f:
            f.write(b'this is not a database' * 100)
        with self.assertLogs(week.log, 'ERROR'):
            v = self.view()
        self.assertFalse(v['corpus']['ok'])
        self.assertEqual(v['hero']['sessions'], 0)

    def test_a_corpus_without_items_is_the_empty_state(self):
        sqlite3.connect(self.db).execute('CREATE TABLE other (x)').connection.close()
        with self.assertLogs(week.log, 'ERROR'):
            self.assertFalse(self.view()['corpus']['ok'])

    def test_only_a_finished_session_hides_its_finished_task(self):
        now, h, cwd = time.time(), 3600, '/home/x/projects/habit-app'
        corpus(self.db, [
            (A, 'user', now - 5 * h, 'ship it', 'laptop', cwd), (A, 'user', now - 4 * h, 'go', 'laptop', cwd),
            (A, 'assistant', now - 3.9 * h, '✅ Shipped the menu.', 'laptop', cwd),
            (B, 'user', now - 3 * h, 'the form', 'laptop', cwd), (B, 'user', now - 2.9 * h, 'go', 'laptop', cwd),
            (B, 'assistant', now - 2.8 * h, '⚠️ The form needs a key.', 'laptop', cwd),
            (C, 'user', now - 2 * h, 'the docs', 'laptop', cwd), (C, 'user', now - 1.9 * h, 'go', 'laptop', cwd),
            (C, 'assistant', now - 1.8 * h, 'Reading the docs now.', 'laptop', cwd),
        ])
        for title, sid in (('Ship the menu task', A), ('Send the form task', B), ('Write the docs task', C)):
            t = self.tasks.create({'title': title, 'project': 'habit-app', 'status': 'todo'})
            self.tasks.link(t['id'], 'Claude Code:' + sid)
            self.tasks.update(t['id'], {'status': 'done'})
        habit = {p['key']: p for p in self.view()['projects']}['habit-app']
        done = [r['text'] for r in habit['done']]
        self.assertIn('Shipped the menu.', done)
        self.assertNotIn('Ship the menu task', done)  # its session said it, once is enough
        self.assertIn('Send the form task', done)  # the session stopped, but the task got finished
        self.assertIn('Write the docs task', done)


if __name__ == '__main__':
    unittest.main()
