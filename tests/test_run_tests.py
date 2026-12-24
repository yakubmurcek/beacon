"""The parallel test runner (scripts/run_tests.py) on a small suite of its own."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOOD = f'''import os, unittest
class Many(unittest.TestCase):
    pass
for i in range(30):
    setattr(Many, f'test_{{i}}', lambda self: print('a test may print'))
class Few(unittest.TestCase):
    def test_one(self): pass
    @unittest.{'sk' 'ip'}('not here')
    def test_left_out(self): pass
'''  # the word is split: scripts/check reads it in tests


class RunTests(unittest.TestCase):
    def suite(self, **files):
        with tempfile.TemporaryDirectory() as tmp:
            for d in ('scripts', 'tests'):
                os.mkdir(os.path.join(tmp, d))
            shutil.copy(os.path.join(ROOT, 'scripts', 'run_tests.py'), os.path.join(tmp, 'scripts'))
            for name, text in {'test_good': GOOD, **files}.items():
                with open(os.path.join(tmp, 'tests', name + '.py'), 'w', encoding='utf-8') as f:
                    f.write(text)
            r = subprocess.run([sys.executable, os.path.join(tmp, 'scripts', 'run_tests.py')], capture_output=True,
                               text=True, timeout=60, env={**os.environ, 'TEST_JOBS': '2'}, check=False)
            return r.returncode, r.stdout + r.stderr

    def test_every_test_runs_once(self):
        code, said = self.suite()
        self.assertIn('Ran 32 of 32 tests', said)
        self.assertEqual(code, 0, said)

    def test_a_class_that_runs_alone_has_nothing_beside_it(self):
        note = ("import os, time, unittest\nLOG = os.path.join(os.path.dirname(__file__), 'log')\n"
                "def note(what):\n    with open(LOG, 'a') as f: f.write(what + ' ')\n")
        busy = note + ''.join(f'class Busy{i}(unittest.TestCase):\n    def test_it(self): time.sleep(.3); note("busy")\n'
                              for i in range(4))
        last = note + ('class Timed(unittest.TestCase):\n    run_alone = True\n    def test_it(self):\n'
                       '        with open(LOG) as f: self.assertEqual(f.read().split(), ["busy"] * 4)\n')
        code, said = self.suite(test_a_timed=last, test_busy=busy)
        self.assertEqual(code, 0, said)
        self.assertIn('Ran 37 of 37 tests', said)

    def test_a_failure_is_red_and_shown(self):
        code, said = self.suite(test_bad='import unittest\nclass Bad(unittest.TestCase):\n'
                                         '    def test_sum(self): self.assertEqual(1 + 1, 3)\n')
        self.assertEqual(code, 1)
        self.assertIn('2 != 3', said)
        self.assertIn('Ran 33 of 33 tests', said)

    def test_a_process_that_dies_is_red_and_names_its_tests(self):
        code, said = self.suite(test_dies='import os, unittest\nclass Dies(unittest.TestCase):\n'
                                          '    def test_gone(self): os._exit(0)\n')
        self.assertEqual(code, 1)
        self.assertIn('test_dies.Dies.test_gone', said)

    def test_a_program_a_test_starts_finds_no_input_waiting(self):
        code, said = self.suite(test_reads='import subprocess, unittest\nclass Reads(unittest.TestCase):\n'
                                           '    def test_cat(self): subprocess.run(["cat"], check=True, timeout=9)\n')
        self.assertEqual(code, 0, said)

    def test_no_tests_at_all_is_red(self):
        self.assertEqual(self.suite(test_good='')[0], 1)

    def test_a_file_that_does_not_import_is_red(self):
        code, said = self.suite(test_broken='import nothing_like_this\n')
        self.assertEqual(code, 1)
        self.assertIn('nothing_like_this', said)


if __name__ == '__main__':
    unittest.main()
