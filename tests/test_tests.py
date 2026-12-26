"""The tests' own rules: each one checks something, no check can be true whatever the code does, and none waits by
sleeping a fixed time (docs/reference.md "What a good test is"). A net for slips, not proof that a test is good."""
import ast
import pathlib
import textwrap
import unittest

TESTS = pathlib.Path(__file__).resolve().parent
DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)


def inside(node, stop=()):
    """The nodes of a piece of code, without the parts of the kinds in `stop` nested in it."""
    for child in ast.iter_child_nodes(node):
        if not isinstance(child, stop):
            yield child
            yield from inside(child, stop)


def name_of(call):
    """(what it is called on, the name called): ('self', 'assertEqual'), ('time', 'sleep'), ('', 'sleep')."""
    f = call.func
    if isinstance(f, ast.Attribute):
        return getattr(f.value, 'id', '?'), f.attr
    return '', getattr(f, 'id', '')


def checks(function, helpers):
    """Does it assert, by itself or through a helper that does (a method of its own class or base, or a function)?"""
    for n in ast.walk(function):
        if isinstance(n, ast.Assert):
            return True
        if isinstance(n, ast.Call):
            on, name = name_of(n)
            own = on in ('self', 'cls')
            if name.startswith('assert') or (own and name == 'fail') or ((own or not on) and name in helpers):
                return True
    return False


def helpers_of(trees):
    """The names of the functions that check something, in any test file: a base class often lives in another one."""
    functions = [n for tree in trees for n in ast.walk(tree) if isinstance(n, DEFS) and not n.name.startswith('test')]
    found, before = set(), None
    while found != before:
        before = set(found)
        found |= {f.name for f in functions if checks(f, before)}
    return found


def always_true(call):
    """An assertion on a constant, a filled tuple, a name and itself, `x or True`, or `x if ... else None` taken for None."""
    on, name = name_of(call)
    if on != 'self' or not call.args:
        return False
    first = call.args[0]
    if name in ('assertTrue', 'assertFalse', 'assertIsNone', 'assertIsNotNone'):
        parts = first.values if isinstance(first, ast.BoolOp) and isinstance(first.op, ast.Or) else [first]
        blank = name == 'assertIsNone' and isinstance(first, ast.IfExp) and any(
            isinstance(x, ast.Constant) and x.value is None for x in (first.body, first.orelse))
        return blank or any(isinstance(x, ast.Constant) or (isinstance(x, ast.Tuple) and x.elts) for x in parts)
    same = len(call.args) > 1 and ast.dump(first) == ast.dump(call.args[1])
    return name in ('assertEqual', 'assertIs') and same and not any(isinstance(n, ast.Call) for n in ast.walk(first))


def problems(tree, helpers):
    """(line, what is wrong) for every rule a test file breaks. A stand-in that is slow on purpose (a function or a
    lambda inside the test) may sleep; so may a loop that looks again."""
    out = [(n.lineno, 'is true whatever the code does') for n in ast.walk(tree) if isinstance(n, ast.Call) and always_true(n)]
    for f in (f for c in ast.walk(tree) if isinstance(c, ast.ClassDef) for f in c.body if isinstance(f, DEFS)):
        if f.name.startswith('test') and not checks(f, helpers):
            out.append((f.lineno, f'{f.name} checks nothing'))
        if f.name.startswith('test') or f.name == 'setUp':
            out += [(n.lineno, 'sleeps a fixed time: wait for the event, or look again in a loop')
                    for n in inside(f, (*DEFS, ast.Lambda, ast.For, ast.While)) if isinstance(n, ast.Call)
                    and name_of(n)[1] == 'sleep']
    return sorted(out)


class TestRules(unittest.TestCase):
    def test_every_test_file_keeps_the_rules(self):
        trees = {p.name: ast.parse(p.read_text(encoding='utf-8')) for p in sorted(TESTS.glob('test_*.py'))}
        helpers = helpers_of(trees.values())
        self.assertGreater(len(trees), 50)  # it did look
        self.assertEqual([f'{name}:{line}: {why}' for name, tree in trees.items() for line, why in problems(tree, helpers)], [])

    def found(self, body):
        tree = ast.parse('class T(TestCase):\n' + textwrap.indent(textwrap.dedent(body), '    '))
        return [(line - 2, why.split(':')[0]) for line, why in problems(tree, helpers_of([tree]))]

    def test_each_rule_finds_what_it_is_for(self):
        self.assertEqual(self.found('''
            def test_nothing(self): run()
            async def test_nothing_later(self): job.failed()
            def test_constant(self): self.assertTrue(True)
            def test_or(self): self.assertTrue(x or True)
            def test_message(self): self.assertTrue((x, 'why'))
            def test_itself(self): self.assertEqual(a.b, a.b)
            def test_blank(self): self.assertIsNone(f(x) if x else None)
            def test_sleeps(self): time.sleep(1); self.assertEqual(f(), 1)
            def setUp(self): sleep(1)
        '''), [(1, 'test_nothing checks nothing'), (2, 'test_nothing_later checks nothing'),
               *((n, 'is true whatever the code does') for n in (3, 4, 5, 6, 7)),
               (8, 'sleeps a fixed time'), (9, 'sleeps a fixed time')])

    def test_a_reasonable_test_is_left_alone(self):
        self.assertEqual(self.found('''
            def looks(self, x): self.assertTrue(x)
            def deeper(self, x): self.looks(x)
            def test_through_helpers(self): self.deeper(1)
            def test_plain(self): assert f() == 1
            def test_mock(self): run(push); push.assert_not_called()
            def test_twice(self): self.assertEqual(f(), f())
            def test_slow_stand_in(self): self.assertEqual(run(lambda: time.sleep(.2)), 1)
            def test_polls(self):
                while not f(): time.sleep(.1)
                self.assertEqual(f(), 1)
        '''), [])


if __name__ == '__main__':
    unittest.main()
