"""⌘K's search (hub/find.py, /api/find): ranked tasks and decisions for anyone on the hub, notes only for him."""
import importlib
import unittest
from unittest import mock

from test_tasks import LiveHub  # first: it puts hub/ on the path and the example settings in place

find = importlib.import_module('find')


class FakeKnowledge:
    def __init__(self, notes=None, fail=False, calls=None):
        self._notes, self.fail, self._calls = notes or [], fail, calls

    def notes(self):
        if self.fail:
            raise OSError('ai-brain not on this machine')
        return self._notes

    def calls(self):
        if self._calls is None:
            raise LookupError('corpus not on this machine')
        return self._calls


class FakeOutreach:
    def leads_view(self):
        lead = {'name': 'Café Žlutý s.r.o.', 'project': 'weddings', 'town': 'Brno', 'status': 'drafted'}
        report = {'title': 'Wedding venues', 'date': '2026-12-01', 'project': 'weddings', 'kind': 'market',
                  'link': '/outreach/doc?p=x'}
        return {'leads': [lead], 'research': [report]}


class FakeMachines:
    def view(self):
        return {'machines': [{'machine': 'box-one', 'role': 'home server', 'state': 'bad'}]}


class Broken:
    def leads_view(self):
        raise RuntimeError('lead files unreadable')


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


class BrainTest(LiveHub, unittest.TestCase):
    """/api/brain: everything ⌘K draws as one constellation, one light row per thing."""

    def setUp(self):
        super().setUp()
        self.tasks = self.server.Handler.tasks
        self.questions = self.server.Handler.questions

    def features(self):
        return {'areas': [{'id': 'work', 'label': 'Work gets done'}],
                'features': [{'id': 'agent-tasks', 'area': 'work', 'title': 'Tasks get worked by agents', 'what': ''}]}

    def test_every_kind_comes_with_its_link_and_count(self):
        t = self.tasks.create({'title': 'Ship the kit', 'project': 'weddings'})
        q = self.questions.create({'question': 'Send the offer?', 'options': ['Yes', 'No']})
        call = {'id': 'c1', 'title': 'Monday call', 'start': 1.7e9, 'minutes': 12}
        out = find.brain(self.tasks, self.questions, knowledge=FakeKnowledge([NOTE], calls=[call]),
                         outreach=FakeOutreach(), machines=FakeMachines(), features=self.features)
        rows = {r[0]: r for r in out['items']}
        self.assertIn(['task', 'Ship the kit', 'todo', f"/tasks#/task/{t['id']}", 'weddings'], out['items'])
        self.assertEqual(rows['decision'][1:4], ['Send the offer?', 'waiting on you', f"/decisions#/q/{q['id']}"])
        self.assertEqual(rows['note'][3], '/knowledge#/n/knowledge%2Fpricing%20notes.md')
        self.assertEqual(rows['voice'][3], '/knowledge#/call/c1')
        self.assertIn('12 min', rows['voice'][2])
        self.assertEqual(rows['lead'][2:], ['Brno · drafted', '/outreach#leads?l=weddings-cafe-zluty-s-r-o-brno', 'weddings'])
        self.assertEqual(rows['research'][3], '/outreach/doc?p=x')
        self.assertEqual(rows['machine'][2:4], ['home server · needs a look', '/machines#/m/box-one'])
        self.assertEqual(rows['workflow'][3], '/beacon-map#agent-tasks')
        self.assertEqual(out['kinds'], {k: len(self.tasks.list('all')) if k == 'task' else 1 for k in find.BRAIN_KINDS})
        self.assertEqual(out['missing'], [])

    def test_closed_tasks_are_capped_and_open_ones_all_kept(self):
        for i in range(find.CLOSED_TASKS + 5):
            self.tasks.update(self.tasks.create({'title': f'Old {i}'})['id'], {'status': 'done'})
        self.tasks.create({'title': 'Still open'})
        out = find.brain(self.tasks, self.questions)
        self.assertEqual(out['kinds']['task'], find.CLOSED_TASKS + 1)
        self.assertIn('Still open', [r[1] for r in out['items']])

    def test_a_source_that_is_down_or_absent_leaves_only_its_kinds_out(self):
        self.tasks.create({'title': 'Anything'})
        out = find.brain(self.tasks, self.questions, knowledge=FakeKnowledge(fail=True), outreach=Broken())
        self.assertEqual(out['kinds']['task'], 1)
        self.assertEqual(out['missing'], ['note', 'research', 'voice', 'lead', 'workflow', 'machine'])

    def test_the_route_shows_notes_and_calls_to_him_only(self):
        with mock.patch.object(self.server.Handler, 'knowledge', FakeKnowledge([NOTE], calls=[])), \
                mock.patch.object(self.server, 'CACHE', self.server.SWR()):
            _, anyone = self.call('/api/brain')
            _, him = self.call('/api/brain', headers=self.me())
        self.assertEqual(anyone['kinds']['note'], 0)
        self.assertIn('note', anyone['missing'])
        self.assertEqual(him['kinds']['note'], 1)
        self.assertGreater(him['kinds']['workflow'], 0, 'the workflows come from web/features.json')



class LeadIdTest(unittest.TestCase):
    def test_lead_ids_match_web_outreach_leadid(self):
        # the slugs web/outreach.js leadId makes for these (computed with node): accents drop, ß and ligatures don't
        # fold to letters there, so they turn into dashes here too, or the lead's link opens nothing
        self.assertEqual(find.lead_id('Šťastný', 'Straße Café & Co.'), 'stastny-stra-e-cafe-co-')
        self.assertEqual(find.lead_id('gyms', '', 'Brno'), 'gyms-brno')  # a scraped firm without a name
        self.assertEqual(find.lead_id('İstanbul', 'ﬁ Ångström'), 'istanbul-angstrom')

if __name__ == '__main__':
    unittest.main()
