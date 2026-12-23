"""Finding the note that answers a question in plain words (hub/notesearch.py)."""
import importlib
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'hub'))

notesearch = importlib.import_module('notesearch')

GATES = ('Approval gates', 'How an AI agent stops and waits for a person before a risky action.\n\n'
         '- Hooks can block a send, a payment or a delete.')
NOTES = {
    'knowledge/reference/approval-gates.md': GATES,
    'knowledge/reference/tea.md': ('Tea', 'When should you stop steeping tea? Wait for three minutes before you pour.'),
    'knowledge/reference/fonts.md': ('Fonts', 'Playfair has good carons for Czech text.'),
    'knowledge/reference/router/raw/gates.md': GATES,
    'knowledge/reference/backup.md': ('Backups', 'Restore a database backup once a month to know it works.'),
}


def index():
    return notesearch.Index(notesearch.read(p, t, '', '', b) for p, (t, b) in NOTES.items())


class NoteSearchTest(unittest.TestCase):
    def top(self, q):
        return [p for _, p in index().search(q)]

    def test_a_question_needs_not_every_word(self):
        self.assertEqual(self.top('When must an AI agent stop and wait for a human before a risky action?')[0],
                         'knowledge/reference/approval-gates.md')

    def test_czech_finds_the_english_note_with_and_without_accents(self):
        for q in ('Kdy je potřeba schválení?', 'kdy je potreba schvaleni', 'jak obnovit zálohu databáze'):
            self.assertIn(self.top(q)[0], ('knowledge/reference/approval-gates.md', 'knowledge/reference/backup.md'), q)

    def test_a_written_note_comes_before_the_raw_page_behind_it(self):
        got = self.top('approval gates')
        self.assertEqual(got[:2], ['knowledge/reference/approval-gates.md', 'knowledge/reference/router/raw/gates.md'])

    def test_a_name_no_note_has_finds_nothing(self):
        self.assertEqual(self.top('Zebediah'), [])

    def test_only_question_words_is_no_crash(self):
        self.assertIsInstance(self.top('what is this'), list)
        self.assertIsInstance(self.top('?!'), list)

    def test_endings_come_off_but_short_words_stay(self):
        self.assertEqual(notesearch.stem('agents'), notesearch.stem('agentu'))
        self.assertEqual(notesearch.stem('code'), 'code')

    def test_marks_are_the_words_that_count(self):
        self.assertEqual(notesearch.marks('When is a router broken?'), [notesearch.stem('broken'), notesearch.stem('router')])

    def test_the_answer_is_the_paragraph_that_says_most_without_markdown(self):
        md = '# Gates\n\nIntro about nothing much at all here.\n\n' \
             '- **Hooks** can block a `send`, see [docs](https://x.example/a).\n' \
             '| a | b |\n|---|---|\n| wait | for a person |\n'
        self.assertEqual(notesearch.answer(md, 'can hooks block a send?'), 'Hooks can block a send, see docs.')

    def test_a_long_paragraph_is_cut_round_the_answer(self):
        md = 'Filler words go on here. ' * 60 + 'The gate waits for a person. ' + 'More filler after it. ' * 60
        got = notesearch.answer(md, 'who does the gate wait for')
        self.assertIn('The gate waits for a person', got)
        self.assertLess(len(got), 340)

    def test_folding_keeps_places(self):
        self.assertEqual(len(notesearch.same_length('Příliš ǆ žluťoučký')), len('Příliš ǆ žluťoučký'))

    def test_a_table_row_reads_as_words(self):
        self.assertEqual(notesearch.plain('| Numbers | the *object* is **null** | — |  |'), 'Numbers · the object is null')
        self.assertEqual(notesearch.plain('5 * 3 * 2 and a || b'), '5 * 3 * 2 and a || b')
        self.assertEqual(notesearch.plain('| Split at | `a`/`|`/`||` and stop |'), 'Split at · a/|/|| and stop')
