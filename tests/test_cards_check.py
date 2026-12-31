"""cards-check: what the model is shown for each card, and the model-call cap (task 1989)."""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'hub'))
from questions import Questions
from store import Store
from tasks import Tasks
from test_tasks_cli import load_cli

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_loader = importlib.machinery.SourceFileLoader('cards_check', os.path.join(ROOT, 'client', 'cards-check'))
_spec = importlib.util.spec_from_loader(_loader.name, _loader)
cc = importlib.util.module_from_spec(_spec)
_loader.exec_module(cc)

NOW = 1_800_000_000
_state = tempfile.TemporaryDirectory()  # never the box's own record of what was read
unittest.addModuleCleanup(_state.cleanup)
cc.CHECKED_FILE = os.path.join(_state.name, 'state', 'checked.json')


def card(i, task, at, **kw):
    return {'id': i, 'task_id': task, 'created_at': at, 'status': 'open', 'question': f'card {i}', 'project': 'p', **kw}


class CardPrompt(unittest.TestCase):
    def setUp(self):
        self.machines = mock.patch.object(cc, 'machines_lines', return_value=['pi: online'])
        self.machines.start()
        self.addCleanup(self.machines.stop)

    def test_shows_task_notes_newer_cards_and_machines(self):
        old = card(1, 7, NOW - 2 * 86400, context='the Pi is offline')
        newer = card(2, 7, NOW - 3600, status='answered', answer='done')
        task = {'id': 7, 'status': 'doing', 'title': 'Fix the Pi', 'body': 'b',
                'comments': [{'at': NOW - 100, 'text': 'Pi back after replug'}]}
        text = cc.card_prompt([old], {7: task}, [old, newer], NOW)
        for want in ('?1 asked 2 days ago', 'the Pi is offline', 'task #7 [doing] Fix the Pi',
                     'Pi back after replug', 'newer card ?2 [answered]', '-> answer: done', 'pi: online'):
            self.assertIn(want, text)

    def test_age_alone_is_never_moot(self):
        self.assertIn('Age alone never makes a card moot', cc.CARD_RULES)


class Cap(unittest.TestCase):
    def test_no_model_call_past_the_cap(self):
        with mock.patch.object(cc, 'COST', [0] * cc.MAX_CALLS), mock.patch.object(cc.subprocess, 'run') as run:
            self.assertEqual(cc.judge('x', {1}), [])
            run.assert_not_called()


def answered(stdout='', code=0):
    return mock.Mock(stdout=stdout, stderr='', returncode=code)


class Judge(unittest.TestCase):
    def setUp(self):
        for name in ('COST', 'FAILED'):
            patcher = mock.patch.object(cc, name, [])
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_keeps_only_asked_ids_with_evidence_and_counts_the_cost(self):
        out = {'total_cost_usd': 0.02, 'structured_output': {'decisions': [
            {'id': 1, 'evidence': 'PR merged'}, {'id': 2, 'evidence': ''}, {'id': 9, 'evidence': 'not asked'}]}}
        with mock.patch.object(cc.subprocess, 'run', return_value=answered(json.dumps(out))):
            self.assertEqual(cc.judge('x', {1, 2}), [{'id': 1, 'evidence': 'PR merged'}])
        self.assertEqual(cc.COST, [0.02])

    def test_a_broken_answer_counts_as_failed_and_judges_nothing(self):
        with mock.patch.object(cc.subprocess, 'run', return_value=answered('not json')):
            self.assertEqual(cc.judge('x', {1}), [])
        self.assertEqual(cc.FAILED, [1])


class Passes(unittest.TestCase):
    def test_check_cards_skips_the_last_hour_and_joins_each_decision_to_its_card(self):
        cards = [card(1, 7, NOW - 2 * 86400), card(2, None, NOW - 60), card(3, None, NOW - 86400, status='answered')]
        def get(path):
            if 'status=open' in path:
                return {'questions': [c for c in cards if c['status'] == 'open']}
            return {'questions': cards} if 'questions' in path else {}
        with mock.patch.object(cc, 'get', side_effect=get), \
             mock.patch.object(cc, 'judge', return_value=[{'id': 1, 'evidence': 'done'}]) as judge, \
             mock.patch.object(cc, 'machines_lines', return_value=[]):
            decisions, n = cc.check_cards(NOW)
        self.assertEqual(n, 1)
        self.assertEqual(judge.call_args.args[1], {1})
        self.assertEqual(decisions[0]['card']['id'], 1)

    def test_more_cards_than_batches_grow_to_fit_the_calls_given(self):
        cards = [card(i, None, NOW - 86400 - i) for i in range(47)]
        with mock.patch.object(cc, 'get', return_value={'questions': cards}), \
             mock.patch.object(cc, 'judge', return_value=[]) as judge, \
             mock.patch.object(cc, 'machines_lines', return_value=[]):
            _, n = cc.check_cards(NOW, calls=cc.MAX_CALLS - 1)
        self.assertEqual(n, 47)
        self.assertLessEqual(judge.call_count, cc.MAX_CALLS - 1)
        self.assertEqual(sum(len(c.args[1]) for c in judge.call_args_list), 47)

    def test_past_the_largest_batch_the_newest_cards_wait(self):
        cards = [card(i, None, NOW - 86400 - i) for i in range(cc.BATCH_MAX * 2 + 5)]
        with mock.patch.object(cc, 'get', return_value={'questions': cards}), \
             mock.patch.object(cc, 'judge', return_value=[]) as judge, \
             mock.patch.object(cc, 'machines_lines', return_value=[]):
            cc.check_cards(NOW, calls=2)
        judged = set().union(*(c.args[1] for c in judge.call_args_list))
        self.assertEqual(len(judged), cc.BATCH_MAX * 2)
        self.assertNotIn(0, judged)  # card 0 is the newest

    def test_cards_never_read_go_first_then_those_read_longest_ago(self):
        cards = [card(i, None, NOW - 86400 - i) for i in range(cc.BATCH_MAX * 2 + 5)]
        runs = []
        def judge(_text, ids):
            runs[-1].update(ids)
            return [{'id': i, 'verdict': 'keep', 'evidence': 'x'} for i in ids]
        with mock.patch.object(cc, 'get', return_value={'questions': cards}), \
             mock.patch.object(cc, 'judge', side_effect=judge), \
             mock.patch.object(cc, 'machines_lines', return_value=[]), \
             mock.patch.object(cc, 'CHECKED_FILE', os.path.join(_state.name, 'order', 'checked.json')):
            for n in range(3):
                runs.append(set())
                with mock.patch.object(cc, 'READ', []):
                    cc.check_cards(NOW, calls=2)
                    cc.save_checked(NOW + n)
        self.assertEqual([len(r) for r in runs], [cc.BATCH_MAX * 2] * 3)  # never more than before
        self.assertLessEqual(set(range(5)), runs[1])  # the five the first run left out
        self.assertFalse((runs[0] - runs[1]) - runs[2])  # what the second run left out is next

    def test_a_card_without_an_answer_is_not_marked_read(self):
        with mock.patch.object(cc, 'get', return_value={'questions': [card(1, None, NOW - 86400)]}), \
             mock.patch.object(cc, 'judge', return_value=[]), mock.patch.object(cc, 'READ', []) as read, \
             mock.patch.object(cc, 'machines_lines', return_value=[]):
            cc.check_cards(NOW)
        self.assertEqual(read, [])

    def test_a_newer_answered_card_reaches_the_prompt(self):
        old = card(1, 7, NOW - 2 * 86400)
        newer = card(2, 7, NOW - 86400, status='answered', answer='done')
        def get(path):
            return {'questions': [old] if 'status=open' in path else [old, newer]}
        with mock.patch.object(cc, 'get', side_effect=get), mock.patch.object(cc, 'tasks_by_id', return_value={}), \
             mock.patch.object(cc, 'judge', return_value=[]) as judge, \
             mock.patch.object(cc, 'machines_lines', return_value=[]):
            cc.check_cards(NOW)
        self.assertIn('newer card ?2 [answered]', judge.call_args.args[0])

    def test_old_tasks_skips_parked_recent_and_already_proposed(self):
        old = NOW - 30 * 86400
        tasks = [{'id': 1, 'status': 'todo', 'tags': [], 'updated_at': old},
                 {'id': 2, 'status': 'todo', 'tags': ['parked'], 'updated_at': old},
                 {'id': 3, 'status': 'todo', 'tags': [], 'updated_at': NOW},
                 {'id': 4, 'status': 'todo', 'tags': [], 'updated_at': old}]
        full = {1: {**tasks[0], 'title': 'a', 'project': 'p', 'created_at': old, 'body': '', 'comments': []},
                4: {**tasks[3], 'title': 'b', 'project': 'p', 'created_at': old, 'body': '',
                    'comments': [{'at': NOW - 86400, 'text': f'{cc.MARK}: proposed'}]}}
        with mock.patch.object(cc, 'get', return_value={'tasks': tasks}), \
             mock.patch.object(cc, 'tasks_by_id', return_value=full), \
             mock.patch.object(cc, 'judge', return_value=[]) as judge:
            cc.old_tasks(NOW)
        self.assertEqual(judge.call_args.args[1], {1})


class Writes(unittest.TestCase):
    def test_withdraw_notes_the_card_task(self):
        with mock.patch.object(cc.subprocess, 'run', return_value=answered()) as run:
            self.assertTrue(cc.withdraw({'card': {'id': 5, 'task_id': 7, 'question': 'q'}, 'evidence': 'merged'}))
        self.assertEqual([c.args[0][1] for c in run.call_args_list], ['withdraw', 'note'])

    def test_propose_park_files_one_task_one_card_and_a_note_each(self):
        moot = [{'id': 1, 'evidence': 'shipped'}, {'id': 2, 'evidence': 'dropped'}]
        by = {1: {'title': 'one'}, 2: {'title': 'two'}}
        with mock.patch.object(cc.subprocess, 'run', return_value=answered('#42  Old tasks')) as run:
            self.assertTrue(cc.propose_park(moot, by))
        self.assertEqual([c.args[0][1] for c in run.call_args_list], ['add', 'ask', 'note', 'note'])

    def test_propose_park_stops_when_no_task_was_filed(self):
        with mock.patch.object(cc.subprocess, 'run', return_value=answered('', 1)) as run:
            self.assertFalse(cc.propose_park([{'id': 1, 'evidence': 'x'}], {1: {'title': 't'}}))
        self.assertEqual(run.call_count, 1)


if __name__ == '__main__':
    unittest.main()


class Helpers(unittest.TestCase):
    def test_clip_collapses_space_and_cuts_with_an_ellipsis(self):
        self.assertEqual(cc.clip('a   b\n c', 20), 'a b c')
        self.assertEqual(cc.clip('abcdef', 4), 'abc…')
        self.assertEqual(cc.clip(None, 4), '')

    def test_ago_uses_hours_then_days(self):
        self.assertEqual(cc.ago(NOW - 3600 * 5, NOW), '5 h')
        self.assertEqual(cc.ago(NOW - 3600 * 72, NOW), '3 days')

    def test_day_of_a_missing_time_is_a_question_mark(self):
        self.assertEqual(cc.day(None), '?')
        self.assertRegex(cc.day(NOW), r'^\d{4}-\d\d-\d\d$')

    def test_task_lines_newest_notes_first_and_none_when_missing(self):
        self.assertEqual(cc.task_lines(None), ['   task: none'])
        task = {'id': 7, 'status': 'doing', 'title': 'T', 'body': 'B',
                'comments': [{'at': NOW - 100, 'text': 'old'}, {'at': NOW, 'text': 'new'}]}
        lines = cc.task_lines(task)
        self.assertIn('task #7 [doing] T', lines[0])
        self.assertIn('new', lines[2])
        self.assertIn('old', lines[3])

    def test_get_refuses_a_non_web_address(self):
        with mock.patch.object(cc, 'URL', 'file:///etc/passwd'), self.assertRaises(ValueError):
            cc.get('/x')


class RealAsk(unittest.TestCase):
    """The parking card goes through the real `tasks ask` and the real hub's checks, not a stub that says yes."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = Store(os.path.join(tmp.name, 'u.db'))
        self.tasks = Tasks(store)
        self.questions = Questions(store, self.tasks)
        self.cli = load_cli()

    def hub(self, path, body=None, auth=True):
        parts = path.split('?')[0].split('/')[2:]
        if parts[0] == 'questions':
            if len(parts) > 1:
                return {}  # the rules and the bad cards, shown after an ask
            try:
                return self.questions.create(body)
            except ValueError as e:
                sys.exit(f'tasks: {e}')
        if len(parts) == 1:
            return self.tasks.create(body)
        if len(parts) == 3:
            return self.tasks.comment(int(parts[1]), body['text'], body.get('author') or 'agent')
        return self.tasks.get(int(parts[1])) if body is None else self.tasks.update(int(parts[1]), body)

    def run_cli(self, cmd, **kw):
        out = io.StringIO()
        with mock.patch.object(self.cli, 'call', self.hub), mock.patch.object(self.cli, 'session_id', lambda: None), \
                mock.patch.object(self.cli, 'author', lambda: None), contextlib.redirect_stdout(out):
            try:
                self.cli.main(cmd[1:])
            except SystemExit as e:
                return cc.subprocess.CompletedProcess(cmd, 1, out.getvalue(), str(e.code))
        return cc.subprocess.CompletedProcess(cmd, 0, out.getvalue(), '')

    def propose(self, n):
        old = [self.tasks.create({'title': f'Old task {i}'}) for i in range(n)]
        with mock.patch.object(cc.subprocess, 'run', side_effect=self.run_cli), contextlib.redirect_stderr(io.StringIO()):
            return cc.propose_park([{'id': t['id'], 'evidence': 'shipped'} for t in old], {t['id']: t for t in old}), old

    def test_the_card_reaches_his_deck_for_few_and_for_many(self):
        for n in (1, 3, 25):
            ok, _ = self.propose(n)
            self.assertTrue(ok, n)
            self.assertIn(f'Park {n} old task', self.questions.list()[0]['question'])

    def test_a_refused_card_marks_no_task_as_proposed(self):
        with mock.patch.object(self.questions, 'create', side_effect=ValueError('no')):
            ok, old = self.propose(2)
        self.assertFalse(ok)
        self.assertEqual([self.tasks.get(t['id'])['comments'] for t in old], [[], []])
        self.assertEqual([t['title'] for t in self.tasks.list() if t['title'].startswith('Old tasks:')], [])


class HubAndModel(unittest.TestCase):
    def test_a_dead_login_is_a_failed_call(self):
        for seen in (cc.COST, cc.FAILED):
            seen.clear()
            self.addCleanup(seen.clear)
        dead = answered(json.dumps({'is_error': True, 'result': 'Please run /login', 'total_cost_usd': 0}))
        with mock.patch.object(cc.subprocess, 'run', return_value=dead), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cc.judge('x', {1}), [])
        self.assertEqual((cc.COST, cc.FAILED), ([], [1]))

    def test_the_old_task_pass_asks_for_open_tasks_only(self):
        with mock.patch.object(cc, 'get', return_value={'tasks': []}) as get:
            cc.old_tasks(NOW)
        self.assertEqual(get.call_args.args, ('/api/tasks?status=todo&limit=2000',))  # 2000 is the hub's most
