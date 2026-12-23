"""The search score (scripts/brain_eval.py): how it reads the questions and counts a hit."""
import contextlib
import importlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))

brain_eval = importlib.import_module('brain_eval')

QUESTIONS = '# set, language, question, notes\ntune\ten\twhen to steep\ta.md\nheld\tcs\tjak na to\tb.md c.md\n'


class BrainEvalTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write(self, text):
        path = os.path.join(self.dir.name, 'q.tsv')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
        return path

    def run_it(self, questions, *args):
        out = io.StringIO()
        with mock.patch.object(brain_eval, 'QUESTIONS', questions), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return brain_eval.main(list(args)), out.getvalue()

    def test_scores_first_and_top_five_apart_and_per_group(self):
        found = {'when to steep': ['a.md'], 'jak na to': ['x.md', 'c.md']}
        with mock.patch.object(brain_eval, 'page_search', return_value=found.get):
            code, out = self.run_it(self.write(QUESTIONS))
        self.assertEqual(code, 0)
        self.assertRegex(out, r'all\s+2 questions\s+first\s+50%\s+top five 100%')
        self.assertRegex(out, r'cs\s+1 questions\s+first\s+0%\s+top five 100%')

    def test_sixth_place_is_no_hit(self):
        self.assertEqual(brain_eval.place(['1', '2', '3', '4', '5', 'a.md'], ['a.md']), 6)
        self.assertEqual(brain_eval.score([6, None, 5])['hit5'], 1 / 3)

    def test_a_broken_line_is_named_and_a_missing_file_is_not_a_zero_score(self):
        code, out = self.run_it(self.write('tune\ten\tno note here\t\n'))
        self.assertEqual(code, 2)
        self.assertIn('q.tsv:1', out)
        self.assertEqual(self.run_it(self.write('') + '.gone')[0], 2)

    def test_gbrain_is_asked_without_the_paid_key(self):
        reply = mock.Mock(stdout='note\n[{"slug": "a"}]')
        with mock.patch.dict(os.environ, {'OPENAI_API_KEY': 'k'}), \
                mock.patch.object(brain_eval.subprocess, 'run', return_value=reply) as run:
            self.assertEqual(brain_eval.gbrain_search('gbrain')('when to steep'), ['a.md'])
        self.assertNotIn('OPENAI_API_KEY', run.call_args.kwargs['env'])
        self.assertEqual(run.call_args.args[0][:3], ['gbrain', 'search', 'when to steep'])


if __name__ == '__main__':
    unittest.main()
