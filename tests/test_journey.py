"""A task's journey (hub/journey.py): which notes, questions, sessions and pull requests become which steps, whose
minutes they were, and the limits read from the files that hold them (hub/guards.py)."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tasks import ROOT  # sets the example settings, never the box's own

sys.path.insert(0, os.path.join(ROOT, 'hub'))
import guards
import journey
from questions import Questions
from settings import OWNER_ID, OWNER_NAME
from store import Store
from tasks import Tasks
from week import Week

PR = 'https://github.com/o/demo/pull/7'
CHAT, RUN = 'aaaaaaaa-0000-4000-8000-000000000000', 'bbbbbbbb-0000-4000-8000-000000000000'
SHA = 'a' * 40
MIN, DAY = 60, 86400


class FakeGitHub:
    def __init__(self, **pr):
        self.answer = pr or None

    def pr(self, url):
        return self.answer


class JourneyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(os.path.join(self.tmp.name, 'u.db'))
        self.tasks = Tasks(self.store)
        self.questions = Questions(self.store, self.tasks)
        self.units = os.path.join(self.tmp.name, 'units')
        os.mkdir(self.units)
        with open(os.path.join(self.units, 'task-agent.service'), 'w', encoding='utf-8') as f:
            f.write('[Service]\nEnvironment=TASK_AGENT_MAX_RUNS=100000\n')
        self.t0 = time.time() - 10 * DAY

    def page(self, **pr):
        return journey.Journey(self.store, self.tasks, self.questions, github=FakeGitHub(**pr), units=lambda: self.units)

    def at(self, sql, *args):
        with self.store.connect() as con:
            con.execute(sql, args)

    def task(self, notes, title='A new page for notes', closed=None):
        t = self.tasks.create({'title': title, 'project': 'demo',
                               'body': '## Goal\nNotes in one place. More.\n\n## Done when\nx'})
        self.at('UPDATE tasks SET created_at = ? WHERE id = ?', self.t0, t['id'])
        for sid in (CHAT, RUN):
            self.tasks.link(t['id'], f'Claude Code:{sid}')
        for when, author, text in notes:
            self.at('INSERT INTO task_comments (task_id, author, at, text) VALUES (?, ?, ?, ?)',
                    t['id'], author, self.t0 + when, text)
        if closed:
            self.at("UPDATE tasks SET status = 'done', closed_at = ? WHERE id = ?", self.t0 + closed, t['id'])
        return t['id']

    def whole_story(self):
        """Built once in a chat, left 8 days at his click, asked again by voice, finished by a worker."""
        d, why = 8 * DAY, "The merge gate can't: #7 it touches hub/server.py (+8)."
        return self.task([
            (60 * MIN, 'Claude Code aaaaaaaa', f'Built: the page. PR {PR}'),
            (90 * MIN, 'Claude Code aaaaaaaa', f'🟢 Ready for the merge gate: {PR} at {SHA}'),
            (91 * MIN, 'Claude Code aaaaaaaa', f'🟢 Ready for the merge gate: {PR} at {SHA}'),
            (95 * MIN, 'task-agent', f"⏳ Needs you: merge {PR}? " + why),
            (99 * MIN, 'task-agent', f"⏳ Needs you: merge {PR}? " + why),
            (d, 'Claude Code cccccccc', f'{OWNER_NAME} 2026-12-22 (by voice): he wants it on the phone too. And more.'),
            (d + 1 * MIN, 'task-router', '🧭 To the agent: it can finish the page alone.'),
            (d + 2 * MIN, 'task-agent', '🤖 Picked up by the agent on box (session bbbbbbbb, task-agent-3). x'),
            (d + 50 * MIN, 'Claude Code bbbbbbbb', 'Finished. Fresh review: nothing found.'),
            (d + 51 * MIN, 'Claude Code bbbbbbbb', f'🟢 Ready for the merge gate: {PR} at {SHA}'),
            (d + 71 * MIN, 'Claude Code bbbbbbbb', 'Live at http://hub/page, checked on a phone.'),
        ], closed=d + 71 * MIN)

    def test_a_finished_task_reads_from_ask_to_live(self):
        d = self.t0 + 8 * DAY
        j = self.page(state='MERGED', merged=d + 70 * MIN, green=13, red=0, files=2, lines=1200).one(self.whole_story())
        self.assertEqual([(s['who'], s['kind']) for s in j['steps']], [
            ('you', 'ask'), ('ai', 'work'), ('code', 'ready'), ('code', 'gate_no'), ('you', 'wait'), ('you', 'ask'),
            ('ai', 'route'), ('code', 'pickup'), ('ai', 'work'), ('code', 'ready'), ('you', 'merge'), ('ai', 'end')])
        by = {(s['kind'], i): s for i, s in enumerate(j['steps'])}
        self.assertEqual(by['ask', 0]['detail'], 'Notes in one place.')
        self.assertEqual(by['gate_no', 3]['detail'],
                         'It changes the server. That part is yours to merge.')
        self.assertEqual(by['ask', 5]['detail'], 'He wants it on the phone too.')
        self.assertIn(['🎙️', 'by voice'], by['ask', 5]['chips'])
        self.assertIn(['👀', 'read by a second AI'], by['work', 8]['chips'])
        self.assertIn(['✅', '13 checks green'], by['ready', 9]['chips'])
        self.assertEqual(by['end', 11]['short'], 'Live')
        self.assertEqual([m for m in by['work', 8]['meters'] if m['label'] == 'Time'],
                         [{'label': 'Time', 'used': 49, 'of': guards.run_limits()['minutes'], 'unit': 'min'}])
        # the clock starts at the ask after the long wait; every minute belongs to someone
        self.assertEqual(j['sum']['minutes'], 71)
        self.assertEqual(j['sum']['first'], 5)
        self.assertEqual({p['who']: p['minutes'] for p in j['sum']['parts']}, {'you': 0, 'ai': 49, 'code': 22, 'idle': 0})

    def test_what_comes_after_the_end_changes_nothing_of_the_way(self):
        """His thanks two days later made the finished way start over after its own end: -2880 minutes."""
        tid = self.whole_story()
        before = self.page().one(tid)['sum']
        self.at('INSERT INTO task_comments (task_id, author, at, text) VALUES (?, ?, ?, ?)',
                tid, OWNER_ID, self.t0 + 9.9 * DAY, 'Thanks, it works.')
        j = self.page().one(tid)
        self.assertEqual(j['sum'], before)
        self.assertEqual([s['kind'] for s in j['steps'][-2:]], ['end', 'word'])
        self.assertEqual([s['at'] for s in j['steps']], sorted(s['at'] for s in j['steps']))

    def test_the_gates_merge_of_another_change_is_not_this_ones(self):
        t = {'comments': [{'author': 'task-agent', 'text': f'\U0001f680 Merged by itself: {PR}5'}]}
        pr = {'merged': 1, 'files': 0}
        self.assertEqual(journey.merge_step(t, PR, pr)['who'], 'you')
        self.assertEqual(journey.merge_step(t, PR + '5', pr)['who'], 'code')

    def test_a_task_held_for_later_is_not_next_in_line(self):
        for body in ('Now.', '**Not before 2999-01-01**', '**Not before 2001-01-01**'):
            t = self.tasks.create({'title': body, 'project': 'demo', 'body': body})
            self.tasks.update(t['id'], {'tags': ['claude']})
        self.assertEqual(self.page().board()['queue'], 2)
        self.assertEqual(self.page().board()['held'], 0)
        with mock.patch.object(journey.limits, 'agent_units', return_value=[{'TASK_AGENT_FINISH_ONLY': '1'}]):
            for own, queue, held in (([], 0, 2), (None, None, None)):  # no task of theirs has a PR open; GitHub not read
                board = self.page().use_loose(mock.Mock(own_pr=lambda own=own: own)).board()
                self.assertEqual((board['queue'], board['held']), (queue, held))

    def test_a_run_shows_what_it_used_of_its_limits(self):
        may = {'minutes': 80, 'usd': 40}
        work = {'at': 0, 'until': 53 * MIN, 'usd': 4.777}
        self.assertEqual([(m['used'], m['of']) for m in journey.meters(work, may, 0)], [(53, 80), (4.78, 40)])
        self.assertEqual(journey.meters(work, {}, 0), [])  # a limit nobody can read is not made up
        held = dict(work, until=200 * MIN)  # it stood still at the usage limit: that time is not the run's
        self.assertEqual([m['label'] for m in journey.meters(held, may, 0)], ['Usage'])

    def test_a_question_waits_on_him_and_his_answer_next_to_his_merge_is_one_step(self):
        tid = self.whole_story()
        q = self.questions.create({'question': 'Have you merged it?', 'kind': 'task', 'task_id': tid}, 'Claude Code bbbbbbbb')
        d = self.t0 + 8 * DAY
        self.at("UPDATE questions SET created_at = ?, status = 'answered', answer = 'Yes', answered_at = ? WHERE id = ?",
                d + 55 * MIN, d + 69 * MIN, q['id'])
        j = self.page(state='MERGED', merged=d + 70 * MIN, green=1, red=0, files=1, lines=1).one(tid)
        self.assertEqual([s['kind'] for s in j['steps'][-3:]], ['question', 'merge', 'end'])
        self.assertEqual({p['who']: p['minutes'] for p in j['sum']['parts']}['you'], 15)

    def test_a_stopped_run_is_shown_and_github_never_holds_the_page(self):
        tid = self.task([
            (MIN, 'task-agent', '🤖 Picked up by the agent on box (session bbbbbbbb, task-agent). x'),
            (9 * MIN, 'Claude Code bbbbbbbb', f'👉 PR {PR} (feat/x → main): the page'),
            (10 * MIN, 'task-agent', '⚠️ The agent stopped without finishing: it ran out of time.')])
        j = self.page().one(tid)
        self.assertEqual(j['github'], 'reading')
        self.assertEqual([s['kind'] for s in j['steps']], ['ask', 'pickup', 'work', 'stopped', 'wait'])
        self.assertEqual(j['steps'][-1]['who'], 'you')  # given back: it is his move
        self.assertEqual(j['steps'][2]['until'], j['steps'][3]['at'])
        self.assertIsNone(self.page().one(999))
        self.assertIn('gave the task back', j['steps'][3]['title'])

    def test_a_failed_run_that_is_tried_again_is_not_shown_as_given_back(self):
        tid = self.task([
            (MIN, 'task-agent', '🤖 Picked up by the agent on box (session bbbbbbbb, task-agent). x'),
            (10 * MIN, 'task-agent', '⚠️ The agent stopped without finishing: x.\n\nIt tries again by itself in 5 minutes.')])
        stopped = next(s for s in self.page().one(tid)['steps'] if s['kind'] == 'stopped')
        self.assertIn('starts again by itself', stopped['title'])

    def test_a_run_told_dead_too_early_ends_when_it_really_stopped(self):
        tid = self.task([
            (MIN, 'task-agent', '🤖 Picked up by the agent on box (session bbbbbbbb, task-agent). x'),
            (2 * MIN, 'task-agent', "⚠️ The agent's run died mid-way and nothing came back."),
            (19 * MIN, 'task-agent', '⚠️ The agent stopped without finishing: it ended without a PR.')])
        self.tasks.update(tid, {'tags': ['parked']})
        j = self.page().one(tid)
        self.assertEqual([s['kind'] for s in j['steps']], ['ask', 'pickup', 'work', 'stopped', 'wait'])
        self.assertEqual(round((j['steps'][2]['until'] - j['steps'][2]['at']) / 60), 18)
        self.assertTrue(j['parked'])

    def test_an_ai_that_asks_and_works_on_keeps_its_minutes(self):
        steps = [dict(journey.step('ai', 'work', 0, 'Builds', 'x'), until=60 * MIN),
                 journey.step('ai', 'question', 20 * MIN, 'Asks you', 'x'),
                 journey.step('you', 'answer', 200 * MIN, 'You answer', 'x')]
        way = journey.with_waits(steps, {'status': 'done'}, 0)
        self.assertEqual([(s['kind'], s['at'] / MIN) for s in way],
                         [('work', 0), ('question', 20), ('wait', 60), ('answer', 200)])
        self.assertEqual({p['who']: p['minutes'] for p in journey.totals(way, {'status': 'done'}, 0)['parts']},
                         {'you': 140, 'ai': 60, 'code': 0, 'idle': 0})

    def test_a_run_at_work_is_on_the_board_and_leads_its_journey(self):
        tid = self.task([(10 * DAY - 5 * MIN, 'task-agent', '🤖 Picked up by the agent on box (session bbbbbbbb, task-agent-run-7)')])
        self.tasks.update(tid, {'status': 'doing'})
        live = {'machines': [{'sessions': [{'id': f'Claude Code:{RUN}', 'state': 'working'}]}]}
        self.store.live_now = lambda: live
        b = self.page().board()
        self.assertEqual([r['id'] for r in b['running']], [tid])
        self.assertEqual((b['waiting']['count'], b['recent'], b['open']), (0, [], tid))
        last = self.page().one(tid)['steps'][-1]
        self.assertTrue(last['running'])
        self.assertEqual(last['title'], 'An AI is on it now')

    def test_it_opens_on_the_work_of_now(self):
        """Running first, then what waits on him, then the last finished; nothing at all opens nothing."""
        self.assertIsNone(self.page().board()['open'])
        done = self.whole_story()
        self.assertEqual(self.page().board()['open'], done)
        stuck, other = (self.tasks.create({'title': title, 'project': 'demo'})['id'] for title in ('Pick a name', 'Old'))
        for tid, text in ((other, 'Drop it?'), (done, 'Was it fine?'), (stuck, 'Which name?')):
            q = self.questions.create({'question': text, 'kind': 'task', 'task_id': tid}, 'agent')
            self.at('UPDATE questions SET created_at = ? WHERE id = ?', self.t0 + tid, q['id'])
        b = self.page().board()
        self.assertEqual([(w['id'], w['question']) for w in b['waits']], [(other, 'Drop it?'), (stuck, 'Which name?')])
        self.assertEqual((b['open'], b['waits_all']), (other, 2))  # the newest question; a finished task is not stuck
        busy = self.task([(10 * DAY - 5 * MIN, 'task-agent', '🤖 Picked up by the agent on box (session bbbbbbbb)')])
        self.tasks.update(busy, {'status': 'doing'})
        self.questions.create({'question': 'Blue?', 'kind': 'task', 'task_id': busy}, 'agent')
        self.store.live_now = lambda: {'machines': [{'sessions': [{'id': f'Claude Code:{RUN}', 'state': 'working'}]}]}
        b = self.page().board()
        self.assertEqual((b['open'], b['waits_all']), (busy, 2))  # at work: not stuck, though it asked

    def test_a_config_that_still_names_an_example_changes_nothing(self):
        path = os.path.join(self.tmp.name, 'old.json')
        with open(path, 'w', encoding='utf-8') as f:
            json.dump({'journey': {'example_task': 7}}, f)
        env = {**os.environ, 'BEACON_CONFIG': path, 'PYTHONPATH': os.path.join(ROOT, 'hub')}
        out = subprocess.run([sys.executable, '-c', 'import settings, journey; print(settings.CONFIG["journey"])'],
                             check=True, env=env, capture_output=True, text=True)
        self.assertIn('7', out.stdout)
        tid = self.whole_story()
        self.assertNotIn('example', self.page().one(tid))
        self.assertNotIn('example', self.page().board())

    def test_the_week_and_the_board_count_what_the_header_counts(self):
        """The header said 77, Week 52, Journeys 28 and Tasks 18, all "waiting on you" (2026-12-23)."""
        for i in range(3):
            self.questions.create({'question': f'Ship part {i}?'}, 'agent')
        self.questions.later(self.questions.list('open')[0]['id'])
        w = Week(self.store, self.tasks, corpus_db=os.path.join(self.tmp.name, 'none.db'), questions=self.questions).view(0)
        self.assertEqual((w['on_him'], self.page().board()['waiting']['count'], len(self.questions.awake())), (2, 2, 2))

    def test_the_board_lists_finished_tasks_and_every_question_that_waits(self):
        tid = self.whole_story()
        for who in ('task-agent', 'Claude Code bbbbbbbb', 'Claude Code dddddddd', OWNER_ID):
            self.questions.create({'question': f'What now, {who}?', 'kind': 'task', 'task_id': tid}, who)
        b = self.page().board()
        self.assertEqual(b['waiting']['team'], 2)  # the gate's and the worker's, not his chat's
        self.assertEqual(b['waiting']['count'], self.questions.on_him()['count'])  # the header's number, not the team's part
        self.assertGreater(b['waiting']['count'], 2)
        self.assertEqual([r['id'] for r in b['recent']], [tid])
        self.assertEqual(sum(d['n'] for d in b['days']), 1)
        self.assertEqual(len(b['days']), 30)

    def test_labs_can_ask_for_the_finished_ones(self):
        self.whole_story()
        got = self.page().labs()
        self.assertEqual((got['count'], got['items'][0]['sub']), (1, 'AI 49 min · you 0 min · 71 min in all'))

    def test_kinds_never_carry_the_tasks_own_words(self):
        for title, kind in (('Fix the login', 'Bug fix'), ('Research prices', 'Research'), ('Build a page', 'New feature'),
                            ('Zahrada', 'Task')):
            self.assertEqual(journey.kind_of({'title': title}), kind)


class GitHubTest(unittest.TestCase):
    def read(self, out):
        gh = journey.GitHub(run=lambda *a, **k: subprocess.CompletedProcess(a, 0, out, ''))
        gh.read(PR)
        return gh.got[PR][1]

    def test_a_pull_request_in_the_pages_shape(self):
        nodes = [{'conclusion': 'SUCCESS'}, {'state': 'SUCCESS'}, {'conclusion': 'SKIPPED'},
                 {'conclusion': 'FAILURE'}]
        pr = {'title': 'x', 'state': 'MERGED', 'mergedAt': '2026-12-22T15:26:41Z', 'additions': 3, 'deletions': 4,
              'changedFiles': 2,
              'commits': {'nodes': [{'commit': {'statusCheckRollup': {'contexts': {'nodes': nodes}}}}]}}
        got = self.read(json.dumps({'data': {'repository': {'pullRequest': pr}}}))
        self.assertEqual((got['green'], got['red'], got['lines'], got['files']), (2, 1, 7, 2))
        self.assertEqual(got['merged'], 1797953201)

    def test_a_failed_read_says_so(self):
        for out in ('', '{"data": {"repository": null}}', 'not json'):
            self.assertTrue(self.read(out)['failed'])


class GuardsTest(unittest.TestCase):
    def view(self, gate=None, folder=''):
        return {g['id']: g for g in guards.view(gate or {}, folder)}

    def test_every_limit_reads_its_file(self):
        with open(os.path.join(ROOT, '.agent', 'automerge.json'), encoding='utf-8') as f:
            rules = json.load(f)
        got = self.view({'state': 'open', 'now': 'Merging · until 21:00'})
        self.assertEqual(list(got), ['protected', 'review', 'checks', 'runs', 'breaker'])
        self.assertFalse([g for g in got.values() if g['value'] == '?'])
        self.assertEqual(got['protected']['value'], str(len(rules['deny_paths'])))
        self.assertEqual(sum(b['n'] for b in got['protected']['bars']), len(rules['deny_paths']))
        self.assertEqual(got['breaker']['hours'], rules['hours'])
        self.assertEqual(got['breaker']['value'], 'Armed')
        for g in got.values():
            self.assertTrue(os.path.exists(os.path.join(ROOT, g['file'])), g['file'])

    def test_the_breaker_is_never_called_armed_when_nobody_reported_it(self):
        self.assertEqual(self.view()['breaker']['value'], 'Not reported')
        self.assertEqual(self.view({'state': 'open', 'now': 'Inside · its switches not reported'})['breaker']['value'],
                         'Not reported')
        self.assertEqual(self.view({'state': 'broken', 'now': 'Switched off'})['breaker']['value'], 'Tripped')

    def test_a_cap_nobody_can_reach_is_called_no_limit(self):
        with tempfile.TemporaryDirectory() as d:
            for cap, words in ((100000, 'no daily limit'), (20, '20 runs a day')):
                with open(os.path.join(d, 'task-agent.service'), 'w', encoding='utf-8') as f:
                    f.write(f'Environment=TASK_AGENT_MAX_RUNS={cap}\n')
                self.assertIn(['📆', words], self.view(folder=d)['runs']['facts'])

    def test_a_file_that_changed_shape_says_so(self):
        real, guards.AGENTRUN = guards.AGENTRUN, __file__
        self.addCleanup(setattr, guards, 'AGENTRUN', real)
        self.assertEqual(self.view()['review']['value'], '?')


if __name__ == '__main__':
    unittest.main()
