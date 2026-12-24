"""The tests' own rules: each one checks something, no check can be true whatever the code does, and none waits by
sleeping a fixed time (docs/reference.md "What a good test is")."""
import ast
import pathlib
import textwrap
import unittest

TESTS = pathlib.Path(__file__).resolve().parent
CHECKS = ('assert', 'fail')


def called(node):
    """The names a piece of code calls: assertEqual, sleep, a helper of its own file."""
    calls = [n.func for n in ast.walk(node) if isinstance(n, ast.Call)]
    return {f.attr if isinstance(f, ast.Attribute) else getattr(f, 'id', '') for f in calls}


def checking_helpers(functions):
    """The functions of a file that check something, by themselves or through another one of them."""
    found, before = set(), None
    while found != before:
        before = set(found)
        found |= {f.name for f in functions if any(c.startswith(CHECKS) or c in found for c in called(f))}
    return found


def always_true(call):
    """An assertion on a constant, on a value and itself, or on `x if ... else None` taken for None."""
    name, args = getattr(call.func, 'attr', ''), call.args
    if name in ('assertTrue', 'assertFalse', 'assertIsNone', 'assertIsNotNone') and args:
        blank = isinstance(args[0], ast.IfExp) and any(
            isinstance(x, ast.Constant) and x.value is None for x in (args[0].body, args[0].orelse))
        return isinstance(args[0], ast.Constant) or (name == 'assertIsNone' and blank)
    return name == 'assertEqual' and len(args) > 1 and ast.dump(args[0]) == ast.dump(args[1]) and not called(args[0])


def problems(source):
    """(line, what is wrong) for every rule a test file breaks."""
    tree = ast.parse(source)
    functions = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
    checking = checking_helpers(functions)
    out = [(f.lineno, f'{f.name} checks nothing') for f in functions if f.name.startswith('test') and f.name not in checking]
    out += [(n.lineno, 'is true whatever the code does') for n in ast.walk(tree) if isinstance(n, ast.Call) and always_true(n)]
    for f in functions:
        if f.name.startswith('test'):
            polled = {id(n) for loop in ast.walk(f) if isinstance(loop, (ast.For, ast.While)) for n in ast.walk(loop)}
            inner = {id(n) for g in ast.walk(f) if isinstance(g, ast.FunctionDef) and g is not f for n in ast.walk(g)}
            out += [(n.lineno, 'sleeps a fixed time: wait for the event, or look again in a loop') for n in ast.walk(f)
                    if isinstance(n, ast.Call) and called(n) & {'sleep'} and id(n) not in polled | inner
                    and getattr(n.func, 'attr', getattr(n.func, 'id', '')) == 'sleep']
    return sorted(out)


class TestRules(unittest.TestCase):
    def test_every_test_file_keeps_the_rules(self):
        bad = [f'{p.name}:{line}: {why}' for p in sorted(TESTS.glob('test_*.py'))
               for line, why in problems(p.read_text(encoding='utf-8'))]
        self.assertEqual(bad, [])

    def test_each_rule_finds_what_it_is_for(self):
        body = textwrap.dedent('''
            class T(TestCase):
                def looks(self, x): self.assertTrue(x)
                def deeper(self, x): self.looks(x)
                def test_through_a_helper(self): self.deeper(1)
                def test_nothing(self): run()
                def test_constant(self): self.assertTrue(True)
                def test_itself(self): self.assertEqual(a.b, a.b)
                def test_blank(self): self.assertIsNone(f(x) if x else None)
                def test_sleeps(self):
                    time.sleep(1)
                    self.assertEqual(f(), 1)
                def test_polls(self):
                    while not f(): time.sleep(.1)
                    self.assertEqual(f(), f())
        ''')
        self.assertEqual([(line, why.split(':')[0]) for line, why in problems(body)],
                         [(6, 'test_nothing checks nothing'), (7, 'is true whatever the code does'),
                          (8, 'is true whatever the code does'), (9, 'is true whatever the code does'),
                          (11, 'sleeps a fixed time')])


if __name__ == '__main__':
    unittest.main()
