"""⌘K's search (hub/find.py, /api/find): ranked tasks and decisions for anyone on the hub, notes only for him."""
import importlib
import unittest
from unittest import mock

from test_tasks import LiveHub  # first: it puts hub/ on the path and the example settings in place

find = importlib.import_module('find')


class FakeKnowledge:
    def __init__(self, notes=None, fail=False):
        self._notes, self.fail = notes or [], fail

    def notes(self):
        if self.fail:
            raise OSError('ai-brain not on this machine')
        return self._notes


NOTE = {'path': 'knowledge/pricing notes.md', 'title': 'Pricing for the kit', 'blurb': '', 'section': 'reference', 'changed': 1.0}


class FindTest(LiveHub, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tasks = self.server.Handler.tasks
        self.questions = self.server.Handler.questions

    def kinds(self, out):
        return {g['kind']: g['hits'] for g in out['groups']}

    def test_a_title_match_beats_a_body_match_and_open_beats_done(self):
        body = self.tasks.create({'title': 'Write the launch mail', 'body': 'mention the invoice fix'})
        done = self.tasks.create({'title': 'Invoice numbers fixed'})
        self.tasks.update(done['id'], {'status': 'done'})
        top = self.tasks.create({'title': 'Invoice VAT line', 'project': 'weddings'})
        hits = self.kinds(find.find('invoice', self.tasks, self.questions))['task']
        self.assertEqual([h['id'] for h in hits], [top['id'], done['id'], body['id']])
        self.assertEqual(hits[0]['href'], f"/tasks#/task/{top['id']}")
        self.assertEqual((hits[0]['project'], hits[0]['sub']), ('weddings', ''))
        self.assertIn('invoice', hits[2]['sub'], 'a body match says where it matched')

    def test_accents_and_case_fold_and_each_kind_is_capped(self):
        for i in range(9):
            self.tasks.create({'title': f'Účet {i}'})
        hits = self.kinds(find.find('UCET', self.tasks, self.questions))['task']
        self.assertEqual(len(hits), find.PER_KIND)

    def test_decisions_come_with_their_answer(self):
        q = self.questions.create({'question': 'Ship the pricing page?', 'project': 'weddings', 'options': ['Yes', 'No']})
        self.questions.answer(q['id'], {'answer': 'Yes'})
        hit = self.kinds(find.find('pricing', self.tasks, self.questions))['decision'][0]
        self.assertEqual((hit['href'], hit['status'], hit['sub']), (f"/decisions#/q/{q['id']}", 'answered', 'Yes'))

    def test_a_number_puts_that_task_first_and_still_finds_titles(self):
        t = self.tasks.create({'title': 'Something else'})
        n = str(t['id'])
        year = self.tasks.create({'title': f'Plan for 202{n}'})
        out = find.find(n, self.tasks, self.questions)
        self.assertEqual([h['id'] for h in self.kinds(out)['task']], [t['id'], year['id']])

    def test_odd_numbers_are_no_error(self):
        for q in ('²', '9' * 25):
            self.assertEqual(find.find(q, self.tasks, self.questions)['groups'], [])

    def test_empty_query_and_no_match_give_no_groups(self):
        self.tasks.create({'title': 'Anything'})
        self.assertEqual(find.find('  ', self.tasks, self.questions)['groups'], [])
        self.assertEqual(find.find('zzz', self.tasks, self.questions)['groups'], [])

    def test_notes_only_with_knowledge_and_a_missing_brain_is_no_error(self):
        out = self.kinds(find.find('pricing', self.tasks, self.questions, FakeKnowledge([NOTE])))
        self.assertEqual(out['note'][0]['href'], '/knowledge#/n/knowledge%2Fpricing%20notes.md')
        self.assertEqual(find.find('pricing', self.tasks, self.questions, FakeKnowledge(fail=True))['groups'], [])

    def test_the_route_shows_notes_to_him_only(self):
        self.tasks.create({'title': 'Pricing tiers'})
        with mock.patch.object(self.server.Handler, 'knowledge', FakeKnowledge([NOTE])):
            _, anyone = self.call('/api/find?q=pricing')
            _, him = self.call('/api/find?q=pricing', headers=self.me())
        self.assertEqual([g['kind'] for g in anyone['groups']], ['task'])
        self.assertEqual([g['kind'] for g in him['groups']], ['task', 'note'])


if __name__ == '__main__':
    unittest.main()
