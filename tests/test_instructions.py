# pyright: strict
"""What agents read names only files that exist: CLAUDE.md, .claude/ and the README (scripts/instructions_check.py)."""
import importlib.machinery
import importlib.util
import os
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_loader = importlib.machinery.SourceFileLoader('instructions_check', os.path.join(ROOT, 'scripts', 'instructions_check.py'))
_spec = importlib.util.spec_from_loader('instructions_check', _loader)
if _spec is None:
    raise ImportError('scripts/instructions_check.py')
check = importlib.util.module_from_spec(_spec)
_loader.exec_module(check)


class InstructionsTest(unittest.TestCase):
    def test_the_repos_own_instructions_name_no_missing_file(self):
        self.assertEqual(check.stale([os.path.join(ROOT, p) for p in check.OWN]), [])

    def test_a_renamed_file_is_caught_and_placeholders_are_not(self):
        with tempfile.TemporaryDirectory() as d:
            notes = os.path.join(d, 'notes.md')
            with open(notes, 'w', encoding='utf-8') as f:
                f.write('Brand in `web/brand.css`; tokens in `web/tokens.css:3`.\n'
                        'Run `python3 scripts/nav.py --check`, a page `web/<page>.html`, `web/*.js`,\n'
                        "another repo's `knowledge/x.md`, a link `https://x/web/y`, `~/x/hub/y.py`.\n")
            got = check.stale([notes])
        self.assertEqual(len(got), 1, got)
        self.assertIn('notes.md:1: names `web/brand.css`', got[0])

    def test_a_whole_code_folder_gone_still_counts(self):
        self.assertLessEqual({'hub', 'web', 'client', 'collector'}, check.tops())


if __name__ == '__main__':
    unittest.main()
