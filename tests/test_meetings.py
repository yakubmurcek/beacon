"""The Meetings page's data (hub/meetings.py) on a tiny calls folder and corpus: who and what each recording is,
its suggested tasks, the tasks that name it, the sessions that talked it through (not a listing, not a job, not a
passing mention hours later), his Done mark, and "Make task" linking back."""
import importlib
import json
import os
import pathlib
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')  # the example settings, never the box's own
sys.path.insert(0, os.path.join(ROOT, 'hub'))
meetings = importlib.import_module('meetings')
Store = importlib.import_module('store').Store
Tasks = importlib.import_module('tasks').Tasks

TALK = 'roadmap-review-with-sam_2026-12-13_14-03-05'
NOTE = 'wispr_2026-12-12_09-00-00'
TINY = 'brief-pause_2026-12-11_10-40-43'

WISPR_MD = """# Roadmap Review With Sam

- Wispr: https://notes.wisprflow.ai/shared/AbCdEfGhIjKlMnOpQrStUv
- Start: 2026-12-13T13:03:05.748000Z  End: 2026-12-13T13:50:00.000000Z

## Wispr summary

Agreed to ship the beta first and ask Sam about pricing.

### Beta
- Ship it

### Next Steps
- (Speaker 1) Ask Sam about pricing this week
- (Speaker 2) Send the beta link
"""


def write(folder, base, txt, meta=None, wispr=None):
    out = pathlib.Path(folder) / 'output-scribe'
    out.mkdir(parents=True, exist_ok=True)
    (out / f'{base}.txt').write_text(txt, encoding='utf-8')
    if meta is not None:
        (out / f'{base}.meta.json').write_text(json.dumps(meta), encoding='utf-8')
    if wispr is not None:
        (out / f'{base}.wispr.md').write_text(wispr, encoding='utf-8')


def corpus(path, rows):
    con = sqlite3.connect(path)
    con.execute('CREATE TABLE items (id TEXT PRIMARY KEY, source TEXT NOT NULL, kind TEXT NOT NULL, thread_id TEXT, '
                'sender TEXT, recipients TEXT, ts TEXT NOT NULL, text TEXT NOT NULL, meta_json TEXT, original_path TEXT)')
    con.execute("CREATE VIRTUAL TABLE items_fts USING fts5(text, sender, thread_id, content='items', content_rowid='rowid')")
    for i, (tid, sender, ts, text) in enumerate(rows):
        con.execute('INSERT INTO items VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, NULL)',
                    (str(i), 'claude-sessions', 'session', tid, sender, ts, text, '{}'))
    con.execute("INSERT INTO items_fts(items_fts) VALUES ('rebuild')")
    con.commit()
    con.close()


class Parts(unittest.TestCase):
    def test_wispr_parts(self):
        w = meetings.wispr_parts(WISPR_MD)
        self.assertEqual(w['title'], 'Roadmap Review With Sam')
        self.assertEqual(w['gist'], 'Agreed to ship the beta first and ask Sam about pricing.')
        self.assertEqual(w['steps'], ['Ask Sam about pricing this week', 'Send the beta link'])
        self.assertTrue(w['link'].startswith('https://notes.wisprflow.ai/shared/'))

    def test_suggestions_keep_his_items_and_drop_duplicates(self):
        meta = {'follow_ups': [{'what': 'Ask Sam about pricing this week'}],
                'action_items': ['Alex: book the venue', 'Sam: send the contract']}
        self.assertEqual(meetings.suggestions(meta, ['Ask Sam about pricing this week.', 'Send the beta link']),
                         ['Ask Sam about pricing this week', 'book the venue', 'Send the beta link'])

    def test_short_titles_never_search(self):
        self.assertEqual(meetings.phrase('i need to'), '')
        self.assertEqual(meetings.phrase('Roadmap Review With Sam'), '"roadmap review with sam"')


class Page(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.folder = os.path.join(d, 'calls')
        write(self.folder, TALK, '[00:00:00.00 --> 00:40:00.00] speaker_0: hello\n' * 40,
              {'source': 'wispr', 'speakers': {'speaker_0': 'Alex', 'speaker_1': 'Sam Rivers'},
               'summary': 'Roadmap. Beta first.', 'action_items': ['Alex: book the venue']}, WISPR_MD)
        write(self.folder, NOTE, '[00:00:00.00 --> 00:11:00.00] speaker_0: thinking aloud\n' * 30,
              {'source': 'wispr', 'speakers': {'speaker_0': 'Alex', 'speaker_1': 'Vedlejší hlas'}, 'summary': 'Plans.'})
        write(self.folder, TINY, '[00:00:00.00 --> 00:00:20.00] speaker_0: hm\n', {'source': 'wispr'})
        self.db = os.path.join(d, 'corpus.db')
        corpus(self.db, [
            # he drove this one, about the meeting from the start
            ('t-talk', 'user', '2026-12-13T16:00:00.000Z', 'look at my last wispr recording'),
            ('t-talk', 'assistant', '2026-12-13T16:01:00.000Z', 'Your recording "Roadmap Review With Sam" says…'),
            ('t-talk', 'user', '2026-12-13T16:05:00.000Z', 'ok make tasks from it'),
            # a listing (a brief, a commit log) names several recordings: not a talk-through
            ('t-list', 'user', '2026-12-14T06:00:00.000Z', 'brief: Roadmap Review With Sam; ' + NOTE + '; ' + TINY),
            ('t-list', 'user', '2026-12-14T06:01:00.000Z', 'more'),
            ('t-list', 'assistant', '2026-12-14T06:02:00.000Z', 'calls: roadmap-review-with-sam_2026-12-13_14-03-05, '
             'wispr_2026-12-12_09-00-00 and Thinking About Plans Today'),
        ])
        self.store = Store(os.path.join(d, 'u.db'), 'Europe/Prague')
        self.tasks = Tasks(self.store)
        self.m = meetings.Meetings(self.store, self.tasks, corpus_db=self.db, root=self.folder)

    def tearDown(self):
        self.tmp.cleanup()

    def one(self, base):
        return next(x for x in self.m.view()['meetings'] if x['base'] == base)

    def test_who_what_and_the_talk(self):
        x = self.one(TALK)
        self.assertEqual(x['people'], ['Sam Rivers'])
        self.assertEqual(x['title'], 'Roadmap Review With Sam')
        self.assertEqual(x['minutes'], 47)  # Wispr's own start and end, not the estimated transcript times
        self.assertEqual([s['id'] for s in x['sessions']], ['t-talk'])
        self.assertEqual(x['state'], 'worked')

    def test_a_note_to_self_and_a_fragment(self):
        note = self.one(NOTE)
        self.assertEqual(note['people'], [])  # "Vedlejší hlas" is no person
        self.assertTrue(note['solo'])
        self.assertEqual(note['sessions'], [])  # only named in the listing
        self.assertEqual(note['state'], 'new')
        self.assertTrue(self.one(TINY)['short'])

    def test_make_task_links_back_and_marks_the_suggestion(self):
        t = self.m.make_task(TALK, 'Ask Sam about pricing this week')
        self.assertIn(f'output-scribe/{TALK}.txt', t['body'])
        x = self.one(TALK)
        self.assertEqual([y['id'] for y in x['tasks']], [t['id']])
        made = {s['text']: s['made'] for s in x['suggested']}
        self.assertTrue(made['Ask Sam about pricing this week'])
        self.assertFalse(made['book the venue'])
        with self.assertRaises(ValueError):
            self.m.make_task('no-such-recording', 'x')
        long = self.m.make_task(TALK, 'word ' * 200)  # a long digest follow-up files, cut, never a 400
        self.assertLessEqual(len(long['body'].split('## Goal\n')[1].split('\n')[0]), 402)
        with self.assertRaises(ValueError):
            self.m.make_task(TALK, '   ')

    def test_his_mark_wins_and_undoes(self):
        self.m.mark(NOTE, 'done')
        self.assertEqual(self.one(NOTE)['state'], 'done')
        self.m.mark(NOTE, 'open')
        self.assertEqual(self.one(NOTE)['state'], 'new')
        with self.assertRaises(ValueError):
            self.m.mark(NOTE, 'maybe')

    def test_odd_files_never_take_the_page_down(self):
        bad = pathlib.Path(self.folder) / 'output-scribe'
        (bad / 'broken_2026-12-01_10-00-00.txt').write_bytes(b'\xff\xfe junk')
        (bad / 'broken_2026-12-01_10-00-00.meta.json').write_text(json.dumps(
            {'speakers': ['Petr Novak'], 'follow_ups': 5, 'started_at': 'n/a',
             'share_link': 'javascript:alert(1)"'}), encoding='utf-8')
        x = self.one('broken_2026-12-01_10-00-00')
        self.assertEqual(x['people'], ['Petr Novak'])
        self.assertEqual(x['wispr_link'], '')  # never a javascript: link, never a broken search
        self.assertGreater(x['at'], 0)  # the file name's date, when started_at is junk
        self.assertEqual([s['id'] for s in self.one(TALK)['sessions']], ['t-talk'])

    def test_level_two_next_steps(self):
        w = meetings.wispr_parts('# T\n\n## Next steps\n- Call Sam\n')
        self.assertEqual(w['steps'], ['Call Sam'])

    def test_no_folder_no_corpus(self):
        m = meetings.Meetings(self.store, self.tasks, corpus_db=os.path.join(self.tmp.name, 'none.db'),
                              root=os.path.join(self.tmp.name, 'none'))
        m.root = None
        os.environ['MEETINGS_DIR'] = os.path.join(self.tmp.name, 'none')
        try:
            v = m.view()
        finally:
            del os.environ['MEETINGS_DIR']
        self.assertFalse(v['corpus'])


if __name__ == '__main__':
    unittest.main()
