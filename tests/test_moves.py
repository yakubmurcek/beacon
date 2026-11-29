"""Next moves on every page (hub/moves.py): each page's data offers at most two moves; a tap files a task for the
agent from the move offered now, and the move then shows that agent live; its ⏳ note becomes a decision card."""
import os
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')  # the example settings, never the box's own
sys.path.insert(0, os.path.join(ROOT, 'hub'))
from moves import MARK, Money, Moves, machine_problem  # noqa: E402
from questions import Questions  # noqa: E402
from store import Store  # noqa: E402
from tasks import Tasks  # noqa: E402

NOW = time.time()


class FakeMachines:
    def __init__(self, probs):
        self.probs = probs

    def view(self):
        return {'now': NOW, 'machines': []}

    def problems(self, view):
        return self.probs


class FakeAI:
    def __init__(self, jobs):
        self.jobs = jobs

    def view(self):
        return {'jobs': self.jobs}


class FakeKnowledge:
    def overview(self):
        return {'sources': [{'source': 'mail', 'items': 9, 'newest': NOW - 60},
                            {'source': 'whatsapp', 'items': 4, 'newest': NOW - 9 * 86400}]}


class FakeLabs:
    def views(self):
        return [{'key': 'spend-week', 'title': 'Spend this week', 'asks': 5, 'questions': ['what did I spend?']},
                {'key': 'once', 'title': 'Once', 'asks': 1, 'questions': []}]


def money_facts(spent=16000.0, typical=10000.0, unsorted=None):
    """Budget's GET /budget/api/next, in its shape (budget's src/lib/next.ts); merchants made up."""
    top = unsorted if unsorted is not None else [
        {'merchant': 'XYZ S.R.O.', 'spent': 900, 'count': 2, 'guess': 'Shopping'},
        {'merchant': 'KIOSK 12', 'spent': 100, 'count': 1, 'guess': None}]
    return {'through': '2026-08-22',
            'unsorted': {'merchants': len(top), 'spent': sum(u['spent'] for u in top), 'top': top},
            'month': {'month': '2026-08', 'label': 'August 2026', 'partial': True, 'day': 22, 'spent': spent,
                      'typical': typical, 'grew': [{'category': 'Eating out', 'now': 8000, 'before': 2000, 'delta': 6000}]}}


FAIL = '🔴 devbox: nightly-sync keeps failing\n👉 reply here: fix nightly-sync on devbox'


class MovesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, 'u.db'))
        self.tasks = Tasks(self.store)
        self.questions = Questions(self.store, self.tasks)
        self.live = {'machines': []}
        self.machines = FakeMachines({
            'job:devbox:nightly-sync': (FAIL, NOW - 3600, True),
            'job:devbox:new': ('🔴 devbox: new failed\n👉 reply here: fix new on devbox', NOW, False),
        })
        self.moves = Moves(self.tasks, live=lambda: self.live, questions=self.questions, machines=self.machines,
                           aijobs=FakeAI([
                               {'id': 'devbox/review', 'name': 'Review', 'machine': 'devbox', 'runs': 4, 'runs_logged': 4,
                                'measured': True, 'cost': 0, 'share': 0},
                               {'id': 'devbox/agent', 'name': 'Task agent', 'machine': 'devbox', 'runs': 9, 'measured': True,
                                'cost': 40.0, 'share': 0.6}]),
                           knowledge=FakeKnowledge(), labs=FakeLabs())

    def tearDown(self):
        self.tmp.cleanup()

    def test_each_page_offers_what_its_data_implies(self):
        self.tasks.create({'title': 'Ship the thing', 'priority': 1})
        self.tasks.create({'title': 'Already handed', 'priority': 1, 'tags': ['claude']})
        self.tasks.create({'title': 'Some day', 'priority': 3})
        q = self.questions.create({'question': 'Keep the old box?', 'project': 'beacon'})
        with self.store.connect() as con:
            con.execute('UPDATE questions SET created_at = ? WHERE id = ?', (NOW - 4 * 86400, q['id']))
        self.questions.create({'question': 'Fresh one?', 'project': 'beacon'})
        got = {p: [(m['id'], m['label']) for m in self.moves.view(p)['moves']]
               for p in ('tasks', 'decisions', 'machines', 'ai', 'knowledge', 'labs')}
        self.assertEqual(got, {
            'tasks': [('hand-high', 'Hand 1 urgent task to the agent')],
            'decisions': [('recheck-old', 'Re-check 1 card older than 3 days')],
            'machines': [('fix-job-devbox-nightly-sync', 'Fix nightly-sync on devbox')],  # one still in its grace: not yet
            'ai': [('price-zero', 'Price 1 job shown at $0'), ('cut-devbox-agent', 'Cut the cost of Task agent')],
            'knowledge': [('feed-whatsapp', 'Find why whatsapp stopped')],
            'labs': [('keep-spend-week', 'Make “Spend this week” a lasting view')],
        })
        self.assertNotIn('brief', self.moves.view('ai')['moves'][0])  # the brief stays on the hub
        with self.assertRaises(LookupError):
            self.moves.view('nowhere')

    def test_no_data_no_moves_and_a_broken_source_breaks_nothing(self):
        bare = Moves(self.tasks, machines=FakeMachines({}))
        self.assertEqual(bare.view('tasks')['moves'], [])
        self.assertEqual(bare.view('ai')['moves'], [])  # no AI jobs service on this box

        class Broken:
            def view(self):
                raise RuntimeError('down')
        self.assertEqual(Moves(self.tasks, aijobs=Broken()).view('ai')['moves'], [])

    def test_a_tap_files_the_agent_task_and_the_move_shows_it_live(self):
        mid = 'fix-job-devbox-nightly-sync'
        with self.assertRaises(ValueError):
            self.moves.hand('machines', 'fix-anything')  # only a move the data offers now
        t = self.moves.hand('machines', mid, note=f'Look at the disk first\n{MARK} machines/other', author='owner')
        self.assertEqual((t['tags'], t['status'], t['project']), (['claude'], 'todo', 'beacon'))
        self.assertEqual(t['title'], 'Fix nightly-sync on devbox')
        self.assertIn('Look at the disk first', t['body'])
        self.assertTrue(t['body'].rstrip().endswith(f'{MARK} machines/{mid}'))
        row = self.moves.view('machines')['moves'][0]
        self.assertEqual((row['id'], row['agent']['task'], row['agent']['handed']), (mid, t['id'], True))
        with self.assertRaises(ValueError):
            self.moves.hand('machines', mid)  # one open task per move
        # the agent picks it up: the row shows its session
        self.tasks.update(t['id'], {'status': 'doing'})
        self.tasks.link(t['id'], 's1')
        session = {'id': 's1', 'state': 'working', 'doing': 'Reading the journal'}
        self.live = {'machines': [{'machine': 'devbox', 'sessions': [session]}]}
        a = self.moves.view('machines')['moves'][0]['agent']
        self.assertEqual((a['status'], a['session']['doing'], a['session']['machine']),
                         ('doing', 'Reading the journal', 'devbox'))
        # it sticks: its ⏳ note is a card on Decisions, and the row says it needs him
        self.tasks.comment(t['id'], '⏳ Needs you: plug the disk back in?', 'agent')
        self.assertTrue(self.moves.view('machines')['moves'][0]['agent']['waiting'])
        self.assertTrue(any(q['task_id'] == t['id'] for q in self.questions.list(status='open')))
        # the problem is gone from the data, but its open agent still shows until it ends
        self.machines.probs = {}
        self.assertEqual(self.moves.view('machines')['moves'][0]['agent']['task'], t['id'])
        # done: the row goes away with the problem; a fresh finish refuses a second tap
        self.tasks.update(t['id'], {'status': 'done'})
        self.assertEqual(self.moves.view('machines')['moves'], [])
        self.machines.probs = {'job:devbox:nightly-sync': (FAIL, NOW - 3600, True)}
        self.assertEqual(self.moves.view('machines')['moves'], [])  # just done: the scan catches up first
        with self.assertRaises(ValueError):
            self.moves.hand('machines', mid)

    def test_moves_of_other_pages_and_outreach_never_mix(self):
        self.tasks.create({'title': 'x', 'body': f'{MARK} tasks/hand-high\n', 'status': 'doing'})
        self.tasks.create({'title': 'y', 'body': 'Outreach lead: gyms / Fit Life\nOutreach move: draft\n', 'status': 'doing'})
        self.assertEqual(self.moves.agents('machines'), {})
        self.assertEqual(list(self.moves.agents('tasks')), ['hand-high'])

    def test_money_offers_sorting_and_what_grew_from_budgets_facts(self):
        facts = money_facts()
        moves = Moves(self.tasks, money=Money(lambda: facts))
        got = [(m['id'], m['label'], m['why']) for m in moves.view('money')['moves']]
        self.assertEqual(got, [('sort-other', 'Sort 1 merchant out of Other', '900 Kč this year with no category'),
                               ('grew-2026-08', 'Find what grew in August 2026', '60 % over a usual month by day 22')])
        brief = moves.offered('money')[0]['brief']
        self.assertIn('XYZ S.R.O.: 900 Kč in 2 payments (best guess: Shopping)', brief)
        self.assertNotIn('KIOSK', brief)  # under the threshold: not worth naming
        self.assertIn('Eating out: 8 000 Kč against 2 000 Kč', moves.offered('money')[1]['brief'])
        # a tap is budget's work, not Beacon's
        t = moves.hand('money', 'sort-other', note='Rohlik is groceries', author='owner')
        self.assertEqual((t['project'], t['tags'], t['title']), ('budget', ['claude'], 'Sort 1 merchant out of Other on Money'))
        self.assertTrue(t['body'].rstrip().endswith(f'{MARK} money/sort-other'))
        self.assertEqual(moves.view('money')['moves'][0]['agent']['task'], t['id'])

    def test_money_offers_nothing_when_nothing_is_implied_or_budget_is_down(self):
        calm = Moves(self.tasks, money=Money(lambda: money_facts(spent=11000, unsorted=[])))
        self.assertEqual(calm.view('money')['moves'], [])  # 10 % over a usual month, nothing in Other
        self.assertEqual(Moves(self.tasks, money=Money(lambda: {'through': None, 'unsorted': {'top': []},
                                                                 'month': None})).view('money')['moves'], [])
        calls = []

        def down():
            calls.append(1)
            raise OSError('budget is not answering')
        money = Money(down)
        self.assertEqual(Moves(self.tasks, money=money).view('money')['moves'], [])
        self.assertEqual(Moves(self.tasks, money=money).view('money')['moves'], [])
        self.assertEqual(len(calls), 1)  # the next polls do not wait on a box that is down
        self.assertEqual(Moves(self.tasks).view('money')['moves'], [])  # no budget on this box

    def test_machine_problem_words(self):
        self.assertEqual(machine_problem('job:devbox:x', FAIL), ('Fix nightly-sync on devbox', 'nightly-sync keeps failing'))
        self.assertEqual(machine_problem('machine:pi', '🔴 pi is offline (3 h)\n👉 reply here: check pi\nPi: wall TV'),
                         ('Check pi', 'pi is offline (3 h)'))


if __name__ == '__main__':
    unittest.main()
