"""Questions: the store, the API, the `tasks ask/wait/answer` commands and the chat hook."""
import contextlib
import datetime
import importlib.machinery
import importlib.util
import io
import json
import os
os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')  # the example settings, never the box's own
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tasks import ROOT, LiveHub  # noqa: E402
from store import Store  # noqa: E402
from tasks import Tasks  # noqa: E402
from questions import Questions, kind_of  # noqa: E402
from labs import Labs

# These tests pin the gate's enforce behavior (task 1764); the shadow test below switches it off.
os.environ['GATE_MODE'] = 'enforce'


class QuestionsStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, 'u.db'))
        self.tasks = Tasks(self.store)
        self.qs = Questions(self.store, self.tasks)

    def tearDown(self):
        self.tmp.cleanup()

    def test_lint_rate_counts_failing_cards_per_way_in_and_week(self):
        self.qs.create({'question': 'Ship it?', 'options': ['Yes'], 'context': '- goes live', 'source': 'chat:s1:t1:0'})
        self.qs.create({'question': 'Which logo?', 'source': 'chat:s1:t2:0'})  # no context, nothing to tap
        self.qs.create({'question': 'Pay it?', 'options': ['Yes'], 'context': '- 5 $'})
        self.qs.create({'question': 'Fix the header', 'kind': 'feedback', 'source': 'feedback:1'})  # work, not a card
        rows = {r['source']: r for r in self.qs.lint_rate()}
        self.assertEqual(set(rows), {'chat', '(none)'})
        self.assertEqual((rows['chat']['cards'], rows['chat']['failing']), (2, 1))
        self.assertEqual((rows['(none)']['cards'], rows['(none)']['failing']), (1, 0))
        self.assertRegex(rows['chat']['week'], r'^\d{4}-W\d{2}$')
        lab = Labs(self.store, questions=self.qs).card_lint_rate()
        self.assertEqual([i['title'].split(' (')[0] for i in lab['items']], ['chat: 1 of 2 failed', '(none): 0 of 1 failed'])

    def test_steps_are_checked(self):
        q = self.qs.create({'question': 'Top up Soniox?', 'options': ['Done'], 'steps': ['Open billing :: https://x.io/b', {'text': 'Pay'}]})
        self.assertEqual(q['steps'], [{'text': 'Open billing', 'url': 'https://x.io/b'}, {'text': 'Pay'}])
        q = self.qs.create({'question': 'Send it?', 'steps': ['Glenfair :: mailto:info@glenfair.cz?subject=Ahoj']})
        self.assertEqual(q['steps'][0]['url'], 'mailto:info@glenfair.cz?subject=Ahoj')
        for bad in (['x'] * 13, [{'text': ''}], [{'text': 'a', 'url': 'javascript:alert(1)'}], 'go'):
            with self.assertRaises(ValueError):
                self.qs.create({'question': 'Q?', 'steps': bad})

    def draft_card(self, **more):
        t = self.tasks.create({'title': 'Write to Anna'})
        return self.qs.create({'question': 'Send the mail to Anna?', 'options': ['Send', 'Skip'], 'task_id': t['id'],
                               'draft': 'Hi Anna,\nsee you on Monday.\n', **more})

    def test_a_draft_comes_back_exactly_as_he_left_it(self):
        q = self.draft_card()
        self.assertEqual((q['draft'], q['draft_final'], q['blocking']), ('Hi Anna,\nsee you on Monday.', None, True))
        left = '  Hi Anna,\nsee you on Tuesday.\n\n'
        self.assertEqual(self.qs.answer(q['id'], {'answer': 'Send', 'draft': left})['draft_final'], left)
        self.qs.applied(q['id'])
        self.assertIn(left.rstrip(), self.tasks.get(q['task_id'])['comments'][-1]['text'])
        q = self.draft_card()
        self.assertEqual(self.qs.answer(q['id'], {'answer': 'Send', 'draft': q['draft']})['draft_final'], q['draft'])
        for bad in (['x'], 'x' * 20001):
            with self.assertRaises(ValueError):
                self.qs.answer(self.draft_card()['id'], {'answer': 'Send', 'draft': bad})

    def test_an_answer_without_the_box_approves_no_text(self):
        for fields, via in (({}, 'page'), ({'draft': ' \n'}, 'page'), ({'draft': 'Not his words'}, 'cli'), ({}, 'task')):
            q = self.qs.answer(self.draft_card()['id'], {'answer': 'Send', **fields}, via=via)
            self.assertIsNone(q['draft_final'], (fields, via))

    def test_his_edit_from_before_an_undo_is_not_called_approved_by_a_later_answer(self):
        q = self.draft_card()
        self.qs.answer(q['id'], {'answer': 'Send', 'draft': 'Hi Anna, his edit.'})
        self.assertEqual(self.qs.reopen(q['id'])['draft_final'], 'Hi Anna, his edit.')  # the box opens with his words
        a = self.qs.answer(q['id'], {'answer': 'Skip'}, via='cli')
        self.assertEqual((a['draft'], a['draft_final']), ('Hi Anna, his edit.', None))  # kept for a redraft, not approved
        self.qs.applied(q['id'])
        note = self.tasks.get(q['task_id'])['comments'][-1]['text']
        self.assertIn('Skip', note)
        self.assertIn('send nothing', note)
        self.assertNotIn('his edit', note)

    def test_a_note_on_the_task_approves_no_text_and_the_task_says_so(self):
        q = self.draft_card()
        self.qs.answer(q['id'], {'answer': 'Send'}, via='task')
        self.qs.applied(q['id'])
        self.assertIn('send nothing', self.tasks.get(q['task_id'])['comments'][-1]['text'])

    def test_a_card_without_a_draft_ignores_a_stray_one(self):
        q = self.qs.create({'question': 'Call the helper fold?', 'options': ['Yes'], 'kind': 'naming'})
        a = self.qs.answer(q['id'], {'answer': 'Yes', 'draft': 'stray'})
        self.assertEqual((q['blocking'], a['draft'], a['draft_final']), (False, None, None))

    def test_the_first_option_is_the_agents_default(self):
        q = self.qs.create({'question': 'Squash or merge?', 'options': ['Squash', {'label': 'Merge', 'detail': 'keeps history'}],
                            'kind': 'Merge Style', 'project': 'budget'})
        # A merge is a risk word and merge-style no low-risk kind: the hub makes it wait (task 1764).
        self.assertEqual((q['default_answer'], q['blocking'], q['status'], q['kind'], q['project']),
                         ('Squash', True, 'open', 'merge-style', 'budget'))
        self.assertEqual(q['blocking_reason'], 'risk word "merge" (live)')
        self.assertEqual(q['options'][1], {'label': 'Merge', 'detail': 'keeps history'})

    def test_shadow_mode_only_records_what_the_gate_would_do(self):
        with mock.patch.dict(os.environ, {'HOME': '/nonexistent'}):
            os.environ.pop('GATE_MODE', None)
            q = self.qs.create({'question': 'Send the mail?', 'options': ['Yes', 'No'], 'kind': 'naming'})
        self.assertEqual((q['blocking'], q['gate_blocking'], q['blocking_reason']), (False, True, 'risk word "send" (send)'))

    def test_only_a_low_risk_kind_without_risk_words_goes_on_with_its_default(self):
        ok = self.qs.create({'question': 'Call the helper fold or norm?', 'options': ['fold', 'norm'], 'kind': 'naming'})
        self.assertEqual((ok['blocking'], ok['blocking_reason']), (False, 'low-risk kind "naming", no risk word'))
        for fields, why in (
                ({'question': 'Which layout?', 'options': ['A', 'B'], 'kind': 'design'}, 'kind "design" is not on the low-risk list'),
                ({'question': 'Name the mail to Kovo "Hi"?', 'options': ['Hi', 'Hello'], 'kind': 'naming'}, 'risk word "mail" (send)'),
                ({'question': 'Smazat starou složku?', 'options': ['Ano', 'Ne'], 'kind': 'naming'}, 'risk word "smaz" (delete)'),
                ({'question': 'Cena 490 Kč?', 'options': ['Ano'], 'kind': 'tech-choice'}, 'risk word "cena" (pay)'),
                ({'question': 'Name it fold?', 'options': ['fold'], 'kind': 'naming', 'blocking': True}, 'the agent asked it as blocking')):
            q = self.qs.create(fields)
            self.assertEqual((q['blocking'], q['blocking_reason']), (True, why), fields)

    def test_not_now_is_never_an_option(self):
        # 2026-11-22: tapping "Not now" answered the card and woke an agent run only to learn he put it off;
        # the deck's Later button does that without waking anything.
        q = self.qs.create({'question': 'Replug the Pi?', 'options': ['Done', 'Not now', 'Later (Recommended)', 'ne teď'],
                            'default': 'Not now'})
        self.assertEqual((q['options'], q['default_answer']), ([{'label': 'Done'}], 'Done'))
        with self.qs.store.connect() as con:  # a card filed before the change loses it too
            con.execute('UPDATE questions SET options = ? WHERE id = ?', ('[{"label": "Done"}, {"label": "Not now"}]', q['id']))
        self.assertEqual(self.qs.get(q['id'])['options'], [{'label': 'Done'}])

    def test_a_recommended_option_is_the_default_wherever_it_is(self):
        q = self.qs.create({'question': 'Price?', 'options': ['$9', '$19 (Recommended)']})
        self.assertEqual(q['default_answer'], '$19 (Recommended)')

    def test_no_default_means_the_agent_is_blocked(self):
        self.assertTrue(self.qs.create({'question': 'What is the client called?'})['blocking'])

    def test_bad_fields_name_themselves(self):
        for fields, name in (({}, 'question'), ({'question': 'x' * 401}, 'question'),
                             ({'question': 'x', 'options': 'a'}, 'options'), ({'question': 'x', 'task_id': 99}, 'task_id')):
            with self.assertRaises(ValueError) as e:
                self.qs.create(fields)
            self.assertTrue(str(e.exception).startswith(name), e.exception)

    def test_an_answer_is_logged_with_whether_it_was_the_default(self):
        a = self.qs.create({'question': 'Squash?', 'options': ['Squash (Recommended)', 'Merge'], 'kind': 'merge'})
        b = self.qs.create({'question': 'Squash again?', 'options': ['Squash', 'Merge'], 'kind': 'merge'})
        self.qs.answer(a['id'], {'answer': 'squash', 'standing': True})
        self.qs.answer(b['id'], {'answer': 'Merge', 'note': 'keep the commits this time'})
        a, b = self.qs.get(a['id']), self.qs.get(b['id'])
        self.assertEqual((a['matched_default'], a['standing'], a['answered_via']), (True, True, 'page'))
        self.assertEqual((b['matched_default'], b['answer_note']), (False, 'keep the commits this time'))
        self.assertEqual(self.qs.kinds(), [{'kind': 'merge', 'answered': 2, 'took_default': 1, 'standing': 1, 'last': b['answered_at']}])
        with self.assertRaises(ValueError):
            self.qs.answer(a['id'], {'answer': 'again'})

    def test_an_answer_can_be_undone_until_the_agent_took_it(self):
        q = self.qs.create({'question': 'x?', 'options': ['a', 'b']})
        self.qs.answer(q['id'], {'answer': 'b'})
        self.assertEqual(self.qs.reopen(q['id'])['status'], 'open')
        self.qs.answer(q['id'], {'answer': 'a'})
        self.qs.applied(q['id'])
        with self.assertRaises(ValueError):
            self.qs.reopen(q['id'])

    def test_undoing_a_closed_task_keeps_an_answer_given_on_another_device(self):
        kept, back = (self.qs.create({'question': f'{x}?', 'options': ['a', 'b']}) for x in 'xy')
        self.qs.answer(kept['id'], {'answer': 'b'})
        self.qs.withdraw(back['id'], 'task closed')
        self.assertEqual([self.qs.reopen(q['id'], withdrawn=True)['status'] for q in (kept, back)], ['answered', 'open'])
        self.assertEqual(self.qs.get(kept['id'])['answer'], 'b')

    def test_an_undo_never_reopens_an_answer_claimed_meanwhile(self):
        q = self.qs.create({'question': 'x?', 'options': ['a', 'b']})
        self.qs.answer(q['id'], {'answer': 'b'})
        read = self.qs.get

        def claimed_after_the_read(qid):  # the dispatcher's claim lands between reopen's read and its write
            row = read(qid)
            self.qs.get = read
            self.assertTrue(self.qs.claim(qid, 'answer-dispatcher')[0])
            return row
        self.qs.get = claimed_after_the_read
        with self.assertRaises(ValueError):
            self.qs.reopen(q['id'])
        q = self.qs.get(q['id'])
        self.assertEqual((q['status'], q['answer'], q['taken_by']), ('answered', 'b', 'answer-dispatcher'))

    def test_a_question_answered_elsewhere_is_logged_once(self):
        f = {'question': 'Stripe?', 'options': ['Yes', 'No'], 'answer': 'Yes', 'via': 'chat', 'source': 'chat:s:t:0'}
        first = self.qs.create(f)['id']
        self.assertEqual(self.qs.create(f)['id'], first)  # the same question again is the same card
        q = self.qs.list('answered')[0]
        self.assertEqual((q['answered_via'], q['matched_default'], bool(q['applied_at'])), ('chat', True, True))

    def test_a_question_on_a_task_shows_the_tasks_project_not_the_askers_folder(self):
        t = self.tasks.create({'title': 'Post the bench', 'project': 'budget'})
        q = self.qs.create({'question': 'Keep it public?', 'task_id': t['id'], 'project': 'beacon'})
        self.assertEqual(q['project'], 'budget')
        self.tasks.link(t['id'], 'Claude Code:s1')  # no --task: the session's own task decides too
        q = self.qs.create({'question': 'Post today?', 'project': 'beacon', 'session_id': 'Claude Code:s1'})
        self.assertEqual((q['task_id'], q['project']), (t['id'], 'budget'))
        q = self.qs.create({'question': 'Fix the hub?', 'task_id': t['id'], 'project': 'beacon', 'project_asked': True})
        self.assertEqual(q['project'], 'beacon')  # named with -p: kept

    def test_a_sessions_page_lists_only_what_that_session_asked(self):
        t = self.tasks.create({'title': 'Pick a plan', 'project': 'budget'})
        self.tasks.link(t['id'], 'Claude Code:one')
        self.tasks.comment(t['id'], '⏳ Needs you: monthly or yearly?', 'task-agent')
        self.assertEqual([q['question'] for q in self.qs.list('all', session='Claude Code:one')], ['monthly or yearly?'])
        self.assertEqual(self.qs.list('all', session='Claude Code:other'), [])

    def test_an_agents_note_on_a_task_asks_and_his_note_answers(self):
        t = self.tasks.create({'title': 'Pick a plan', 'project': 'budget'})
        self.tasks.link(t['id'], 'Claude Code:abc')
        self.tasks.comment(t['id'], '👉 PR https://github.com/o/r/pull/1', 'task-agent')  # not a question
        self.assertEqual(self.qs.list('all'), [])
        self.tasks.comment(t['id'], '⏳ Needs you: monthly or yearly?', 'task-agent')
        q = self.qs.list('open')[0]
        self.assertEqual((q['question'], q['task_id'], q['project'], q['kind'], q['blocking'], q['session_id']),
                         ('monthly or yearly?', t['id'], 'budget', 'task', True, 'Claude Code:abc'))
        self.tasks.comment(t['id'], '⏳ Needs you: actually, which currency?', 'task-agent')  # asks again
        self.assertEqual([(x['question'], x['status']) for x in self.qs.list('all')],
                         [('actually, which currency?', 'open'), ('monthly or yearly?', 'withdrawn')])
        self.tasks.comment(t['id'], 'CZK', 'owner')
        q = self.qs.list('answered')[0]  # not taken yet: the dispatcher resumes the task with it (task 1776)
        self.assertEqual((q['answer'], q['answered_via'], bool(q['applied_at'])), ('CZK', 'task', False))
        self.assertEqual([c['author'] for c in self.tasks.get(t['id'])['comments']].count('decisions'), 0)

    def test_an_agents_note_replaces_only_the_question_it_asks_again(self):
        t = self.tasks.create({'title': 'Blue table'})
        gate, asker = 'task-agent', 'Claude Code abc'
        drop, table = (self.qs.create({'question': q, 'options': ['Yes', 'No'], 'task_id': t['id']}, asker)['id']
                       for q in ('Drop these 21 old tables from the list?', 'Add the blue table?'))

        def is_open():
            return sorted(q['question'] for q in self.qs.list('open', task=t['id']))
        self.tasks.comment(t['id'], '⏳ Needs you: press Merge on “Nightly inputs”?', gate)  # unrelated, another author
        self.assertEqual([self.qs.get(q)['status'] for q in (drop, table)], ['open', 'open'])
        self.tasks.comment(t['id'], '⏳ Needs you: Drop the 21 stale old tables listed on the card?', asker)  # a true re-ask
        self.assertEqual([self.qs.get(q)['status'] for q in (drop, table)], ['withdrawn', 'open'])
        self.tasks.comment(t['id'], '⏳ Needs you: press Merge on “Nightly inputs” and “Logs”?', gate)
        self.tasks.comment(t['id'], '⏳ Needs you: Which currency?', asker)  # its note card goes, whatever it said
        self.assertEqual(is_open(), ['Add the blue table?', 'Which currency?',
                                     'press Merge on “Nightly inputs” and “Logs”?'])
        self.tasks.comment(t['id'], '⏳ Needs you: Which currency?', gate)  # its copy, word for word
        self.assertEqual(is_open(), ['Add the blue table?', 'Which currency?'])

    def reasked(self, first, then, *, wait=5, asker='Claude Code abc', by='Claude Code abc'):
        """`first` asked with `tasks ask`, `then` as a `⏳` note `wait` seconds later: how many cards he sees."""
        t = self.tasks.create({'title': 'Tables'})
        q = self.qs.create({'question': first, 'options': ['Yes', 'No'], 'task_id': t['id']}, asker)
        self.tasks.comment(t['id'], f'⏳ Needs you: {then}', by, at=q['created_at'] + wait)
        return len(self.qs.list('open', task=t['id']))

    def test_only_a_reworded_question_replaces_the_one_asked_just_before(self):
        for first, then in (('Drop these 21 old tasks from your list?', 'Drop the 21 stale old tasks listed on the card?'),
                            ('Post the text in the forum?', 'Post the text from the card in the forum, then tap Done.'),
                            ('Zapnout pojistku proti riziku jen pro nasazení?', 'Zapnout pojistku jen pro nasazení?')):
            self.assertEqual(self.reasked(first, then), 1, then)
            self.assertEqual(self.reasked(first, then, wait=600), 2, then)  # long after: maybe another matter
            self.assertEqual(self.reasked(first, then, by='Claude Code xyz'), 2, then)  # only alike, another author
        for first, then in (('Merge PR 12 in beacon?', 'Merge PR 13 in beacon?'),
                            ('Merge PR 12 in beacon?', 'Merge PR 12 and 13 in beacon?'),
                            ('Add the blue table?', 'Delete the blue table?'),
                            ('Smazat starou tabulku?', 'Smazat starou zálohu?'),
                            ('Keep the old table online?', 'Do not keep the old table online?'),
                            ('Turn the night brake on?', 'Turn the night brake off?'),
                            ('Delete it?', 'Delete it with the backups?'),
                            ('Add the blue table?', 'Delete the old users?')):
            self.assertEqual(self.reasked(first, then), 2, then)

    def test_the_same_words_replace_the_card_whoever_asked(self):
        for by in ('Claude Code abc', 'Claude Code xyz', 'task-agent'):
            self.assertEqual(self.reasked('Ship it?', 'ship it', wait=9000, by=by), 1, by)
        t = self.tasks.create({'title': 'Long'})
        for who in ('Claude Code abc', 'Claude Code xyz'):
            self.tasks.comment(t['id'], '⏳ Needs you: Which of these is right? ' + 'x' * 500, who)
        self.assertEqual(len(self.qs.list('open', task=t['id'])), 1)  # compared as the card shows it, cut

    def test_asking_again_on_a_task_that_only_holds_the_question_keeps_it(self):
        q = self.qs.create({'question': 'Which bank?', 'options': ['Fio'], 'session_id': 'Claude Code:s2'}, 'Claude Code s2')
        self.tasks.comment(q['task_id'], '⏳ Needs you: Which bank?', 'Claude Code s2')
        self.assertEqual([x['question'] for x in self.qs.list('open')], ['Which bank?'])
        self.assertNotEqual(self.qs.list('open')[0]['id'], q['id'])
        self.assertEqual(self.tasks.get(q['task_id'])['status'], 'todo')

    def test_a_sessions_reply_card_is_no_open_question_for_his_note(self):
        t = self.tasks.create({'title': 'Blue table'})
        q, reply = (self.qs.create({'question': x, 'options': ['Yes', 'No'], 'task_id': t['id'], 'kind': kind})['id']
                    for x, kind in (('Add the blue table?', 'design'), ('❓ Half of it is done', 'ending')))
        self.tasks.comment(t['id'], 'Yes, blue is fine', 'owner')
        self.assertEqual([self.qs.get(x)['status'] for x in (q, reply)], ['answered', 'open'])
        self.tasks.comment(t['id'], 'Thanks', 'owner')  # only the reply card is left: a remark, not its answer
        self.assertEqual(self.qs.get(reply)['status'], 'open')

    def test_a_chat_answer_is_taken_at_once_only_from_the_session_that_asked(self):
        one, two, newest = 'Claude Code:one-session', 'Claude Code:two-session', 'Claude Code:newest-on-the-task'
        for asked_by, session, caller, taken in (
                ('agent', one, one, True), ('agent', one, two, False), ('agent', None, two, False),
                ('agent in hc box/t3', newest, 'hc:box/t3', True), ('agent in hc box/t3', newest, 'hc:box/t4', False)):
            q = self.qs.create({'question': f'Ship {caller} {session}?', 'options': ['Yes'], 'session_id': session}, asked_by)
            q = self.qs.answer(q['id'], {'answer': 'Yes', 'session_id': caller}, via='chat')
            self.assertEqual(bool(q['applied_at']), taken, (asked_by, session, caller))

    def test_his_note_answers_only_when_one_question_is_open(self):
        t = self.tasks.create({'title': 'Blue table'})
        a, b = (self.qs.create({'question': q, 'options': ['Yes', 'No'], 'task_id': t['id']})['id']
                for q in ('Add the blue table?', 'Delete the old users?'))
        self.tasks.comment(t['id'], 'Yes, blue is fine', 'owner')
        self.assertEqual([self.qs.get(q)['status'] for q in (a, b)], ['open', 'open'])
        said = self.tasks.get(t['id'])['comments'][-1]  # he and the agent read on the task that it answered nothing
        self.assertEqual(said['author'], 'decisions')
        for part in ('not taken as an answer', f'?{a} „Add the blue table?“', f'?{b} „Delete the old users?“'):
            self.assertIn(part, said['text'])
        self.qs.answer(a, {'answer': 'Yes'})
        self.tasks.comment(t['id'], 'No, keep them', 'owner')
        self.assertEqual([self.qs.get(q)['answer'] for q in (a, b)], ['Yes', 'No, keep them'])

    def test_every_question_lands_on_a_task(self):
        t = self.tasks.create({'title': 'Pick a plan', 'project': 'budget'})
        self.tasks.link(t['id'], 'Claude Code:s1')
        q = self.qs.create({'question': 'Monthly?', 'options': ['Yes'], 'session_id': 'Claude Code:s1'})
        self.assertEqual(q['task_id'], t['id'])  # the asking session's own task
        q = self.qs.create({'question': 'Which bank?', 'options': ['Fio'], 'session_id': 'Claude Code:s2', 'project': 'budget'})
        filed = self.tasks.get(q['task_id'])  # none: a small one holds it
        self.assertEqual((filed['title'], filed['tags'], filed['project'], [s['session_id'] for s in filed['sessions']]),
                         ('Decide: Which bank?', ['decision'], 'budget', ['Claude Code:s2']))
        self.assertTrue(filed['waiting_on_him'] == q['blocking'])
        logged = self.qs.create({'question': 'Dark mode?', 'answer': 'yes', 'session_id': 'Claude Code:s3'})
        self.assertIsNone(logged['task_id'])  # answered in chat already: nothing to resume
        self.qs.withdraw(q['id'], 'moot')
        self.assertEqual(self.tasks.get(filed['id'])['status'], 'dropped')  # nothing left on it
        self.qs.withdraw(self.qs.list('open', task=t['id'])[0]['id'])
        self.assertEqual(self.tasks.get(t['id'])['status'], 'todo')  # a real task stays

    def test_his_answer_becomes_a_task_note_once_taken_and_never_answers_again(self):
        t = self.tasks.create({'title': 'Pick a plan'})
        a = self.qs.create({'question': 'Monthly?', 'options': ['Yes', 'No'], 'task_id': t['id']})
        b = self.qs.create({'question': 'Which bank?', 'options': ['Fio'], 'task_id': t['id']})
        self.qs.answer(a['id'], {'answer': 'No'})
        self.assertEqual(self.tasks.get(t['id'])['comments'], [])  # undo still possible: no note yet
        self.qs.reopen(a['id'])
        self.qs.answer(a['id'], {'answer': 'Yes', 'note': 'cheaper'})
        self.assertEqual(self.qs.claim(a['id'], 'x')[0], True)
        self.assertEqual(self.qs.claim(a['id'], 'y')[0], False)
        notes = self.tasks.get(t['id'])['comments']
        self.assertEqual([(c['author'], c['text']) for c in notes], [('decisions', '✅ He decided ?1 „Monthly?“: Yes\ncheaper')])
        self.assertEqual(self.qs.get(b['id'])['status'], 'open')  # the note answered nothing else

    def test_closing_a_task_withdraws_its_open_questions(self):
        for status in ('done', 'dropped'):
            t = self.tasks.create({'title': f'Plan ({status})'})
            other = self.tasks.create({'title': 'Other'})
            answered = self.qs.create({'question': 'Monthly?', 'options': ['yes'], 'task_id': t['id']})
            self.qs.answer(answered['id'], {'answer': 'yes'})
            self.tasks.comment(t['id'], '⏳ Needs you: which currency?', 'task-agent')
            self.tasks.comment(other['id'], '⏳ Needs you: still here?', 'task-agent')
            self.tasks.update(t['id'], {'status': status})
            got = {q['question']: (q['status'], q['answer_note']) for q in self.qs.list('all') if q['task_id'] in (t['id'], other['id'])}
            self.assertEqual(got, {'which currency?': ('withdrawn', 'task closed'), 'Monthly?': ('answered', None),
                                   'still here?': ('open', None)}, status)
            self.tasks.update(t['id'], {'status': 'todo'})  # reopened: the question stays withdrawn
            self.assertEqual([q['status'] for q in self.qs.list('all', task=t['id']) if q['question'] == 'which currency?'], ['withdrawn'])
            self.tasks.update(other['id'], {'status': 'done'})

    def test_a_question_asked_on_a_closed_task_is_not_opened(self):
        t = self.tasks.create({'title': 'Dropped mid-run'})
        self.tasks.update(t['id'], {'status': 'dropped'})
        self.tasks.comment(t['id'], '⏳ Needs you: monthly or yearly?', 'task-agent')
        self.assertEqual(self.qs.list('all'), [])

    def test_a_withdrawal_never_overwrites_an_answer(self):
        q = self.qs.create({'question': 'x?', 'options': ['a']})
        stale = self.qs.get(q['id'])
        self.qs.answer(q['id'], {'answer': 'a'})
        self.qs.get = lambda qid: stale  # read before the answer landed (another request thread)
        self.qs.withdraw(q['id'], 'task closed')
        del self.qs.get
        self.assertEqual((self.qs.get(q['id'])['status'], self.qs.get(q['id'])['answer']), ('answered', 'a'))

    def test_later_rests_a_card_five_hours_then_it_comes_back(self):
        q = self.qs.create({'question': 'Ship it?', 'options': ['yes', 'no']})
        self.qs.later(q['id'])
        rest = self.qs.get(q['id'])
        self.assertEqual(rest['status'], 'open')  # the asker keeps waiting, nobody is woken
        self.assertAlmostEqual(rest['later_until'] - time.time(), 5 * 3600, delta=5)
        self.assertEqual(self.qs.awake(), [])
        self.assertEqual([x['id'] for x in self.qs.list('open')], [q['id']])
        real = time.time
        with mock.patch('time.time', lambda: real() + 5 * 3600 + 1):
            self.assertEqual([x['id'] for x in self.qs.awake()], [q['id']])
        self.qs.later(q['id'], off=True)  # Undo or "bring back now"
        self.assertEqual([x['id'] for x in self.qs.awake()], [q['id']])

    def test_later_never_touches_a_card_already_settled(self):
        q = self.qs.create({'question': 'Ship it?', 'options': ['yes', 'no']})
        self.qs.answer(q['id'], {'answer': 'yes'})
        self.qs.later(q['id'])
        self.assertIsNone(self.qs.get(q['id'])['later_until'])
        self.qs.reopen(q['id'])  # an undone answer is a fresh card, never one resting under an old Later
        self.assertEqual([x['id'] for x in self.qs.awake()], [q['id']])

    def aged(self, qid, days):
        """Asked that long ago, by an agent that went on with its default (a blocking card never expires)."""
        with self.store.connect() as con:
            con.execute('UPDATE questions SET created_at = ?, blocking = 0 WHERE id = ?', (time.time() - days * 86400, qid))

    def test_an_old_card_he_wants_back_gets_a_fresh_week(self):
        undone, rested, back, stale = [self.qs.create({'question': f'{x}?', 'options': ['yes', 'no']})['id'] for x in 'abcd']
        for qid in (undone, rested, back, stale):
            self.aged(qid, 8)
        self.qs.answer(undone, {'answer': 'yes'})
        self.assertIsNone(self.qs.reopen(undone)['later_until'])  # on the deck at once, not resting
        self.qs.later(rested)
        self.qs.later(back)
        self.assertIsNone(self.qs.later(back, off=True)['later_until'])
        self.assertEqual(self.qs.expire_stale(), 1)
        self.assertEqual(sorted(q['id'] for q in self.qs.list('open')), [undone, rested, back])
        self.assertEqual(self.qs.expire_stale(time.time() + 8 * 86400), 3)  # unanswered for a week again: they go too

    def test_undoing_a_dismissal_brings_its_task_back(self):
        q = self.qs.create({'question': 'Ship it?', 'options': ['yes', 'no']})
        self.qs.withdraw(q['id'], 'dismissed by him: not needed')
        self.assertEqual(self.tasks.get(q['task_id'])['status'], 'dropped')
        self.qs.reopen(q['id'])
        self.assertEqual(self.tasks.get(q['task_id'])['status'], 'todo')
        self.assertEqual(Questions(self.store, self.tasks).get(q['id'])['status'], 'open')  # and a hub restart leaves it

    def test_undoing_an_answer_brings_back_the_older_cards_it_removed(self):
        t = self.tasks.create({'title': 'Logo'})
        old, gone, new = [self.qs.create({'question': x, 'options': ['A', 'B'], 'task_id': t['id'], 'session_id': 's1'})['id']
                          for x in ('Which logo?', 'Which size?', 'Which font?')]
        self.aged(old, 1)
        self.qs.withdraw(gone, 'found out')
        self.qs.answer(new, {'answer': 'A'})
        self.assertEqual(self.qs.get(old)['status'], 'withdrawn')
        self.qs.reopen(new)
        self.assertEqual([self.qs.get(x)['status'] for x in (old, gone, new)], ['open', 'withdrawn', 'open'])

    def test_the_default_is_the_option_it_names(self):
        q = self.qs.create({'question': 'Ship it?', 'options': ['No', 'Yes (recommended)'], 'default': 'yes'})
        self.assertEqual(q['default_answer'], 'Yes (recommended)')  # the page marks the pick by its label
        q = self.qs.create({'question': 'Which one?', 'options': ['A', 'B'], 'default': 'neither'})
        self.assertEqual(q['default_answer'], 'neither')

    def test_kinds_count_only_his_own_answers(self):
        for via in ('page', 'rule'):
            q = self.qs.create({'question': f'Setup {via}?', 'options': ['yes'], 'kind': 'setup'})
            self.qs.answer(q['id'], {'answer': 'yes'}, via=via)
        self.qs.create({'question': 'Fix the header', 'kind': 'feedback', 'answer': 'too big', 'via': 'page'})
        self.assertEqual([(k['kind'], k['answered']) for k in self.qs.kinds()], [('setup', 1)])

    def test_his_note_then_the_close_keeps_his_answer(self):
        t = self.tasks.create({'title': 'Pick a plan'})
        self.tasks.comment(t['id'], '⏳ Needs you: monthly or yearly?', 'task-agent')
        self.tasks.comment(t['id'], 'yearly', 'owner')
        self.tasks.update(t['id'], {'status': 'done'})
        q = self.qs.list('all')[0]
        self.assertEqual((q['status'], q['answer']), ('answered', 'yearly'))

    def test_on_start_questions_of_tasks_already_closed_are_withdrawn(self):
        self.tasks.on_close = None  # as before task_closed existed
        closed, live = self.tasks.create({'title': 'Closed'}), self.tasks.create({'title': 'Live'})
        self.tasks.comment(closed['id'], '⏳ Needs you: a?', 'task-agent')
        self.tasks.comment(live['id'], '⏳ Needs you: b?', 'task-agent')
        free = self.qs.create({'question': 'No task?'})
        self.tasks.update(closed['id'], {'status': 'dropped'})
        self.assertEqual(len(self.qs.list('open')), 3)
        with self.assertLogs('beacon.questions', 'INFO') as out:
            qs = Questions(self.store, self.tasks)
        self.assertIn('withdrew 1', '\n'.join(out.output))
        self.assertEqual(sorted(q['question'] for q in qs.list('open')), ['No task?', 'b?'])
        self.assertEqual(qs.get(free['id'])['status'], 'open')
        self.assertEqual(qs.withdraw_closed(), 0)  # idempotent

    def test_the_log_is_newest_first_and_searchable(self):
        for i in range(3):
            q = self.qs.create({'question': f'q{i}?', 'options': ['yes'], 'kind': 'naming' if i else 'merge'})
            self.qs.answer(q['id'], {'answer': 'yes', 'note': 'Příliš' if i == 2 else None})
        self.assertEqual([x['question'] for x in self.qs.list('answered')], ['q2?', 'q1?', 'q0?'])
        self.assertEqual([x['question'] for x in self.qs.list('answered', kind='naming')], ['q2?', 'q1?'])
        self.assertEqual([x['question'] for x in self.qs.list('answered', q='prilis')], ['q2?'])

    def test_kinds_are_slugs(self):
        self.assertEqual((kind_of('Merge PR'), kind_of(''), kind_of('  Copy / Tone ')), ('merge-pr', 'other', 'copy-tone'))


class QuestionsApiTest(LiveHub, unittest.TestCase):
    AGENT = {'Authorization': 'Bearer tok'}

    def test_agents_ask_he_answers(self):
        self.assertEqual(self.call('/api/questions', {'question': 'x?'})[0], 401)
        code, q = self.call('/api/questions', {'question': 'Ship it?', 'options': ['Yes', 'No']}, self.AGENT)
        self.assertEqual((code, q['default_answer'], q['asked_by']), (201, 'Yes', 'agent'))
        self.assertEqual(self.call(f"/api/questions/{q['id']}/answer", {'answer': 'No'})[0], 401)
        code, q = self.call(f"/api/questions/{q['id']}/answer", {'answer': 'No', 'standing': True}, self.me())
        self.assertEqual((code, q['status'], q['answered_via'], q['standing']), (200, 'answered', 'page', True))
        self.assertEqual(self.call(f"/api/questions/{q['id']}/answer", {'answer': 'Yes'}, self.me())[0], 400)
        code, q = self.call(f"/api/questions/{q['id']}/applied", {}, self.AGENT)
        self.assertTrue(q['applied_at'])
        self.assertEqual(self.call('/api/questions?status=answered')[1]['questions'][0]['id'], q['id'])
        self.assertEqual(self.call('/api/questions/kinds')[1]['kinds'][0]['answered'], 1)
        self.assertEqual(self.call('/api/questions/999')[0], 404)
        self.assertEqual(self.call('/api/questions?since=soon')[0], 400)

    def test_his_tap_on_a_card_settled_meanwhile_is_refused(self):
        _, q = self.call('/api/questions', {'question': 'Ship it?', 'options': ['Yes', 'No']}, self.AGENT)
        self.call(f"/api/questions/{q['id']}/answer", {'answer': 'No'}, self.me())  # on his phone
        for act in ('withdraw', 'later'):  # then on a computer that still shows it
            code, out = self.call(f"/api/questions/{q['id']}/{act}", {}, self.me())
            self.assertEqual((code, out['error']), (400, 'bad request: status: this question is already answered'))
        self.assertEqual(self.call(f"/api/questions/{q['id']}/later", {'off': True}, self.me())[0], 200)
        code, out = self.call(f"/api/questions/{q['id']}/withdraw", {}, self.AGENT)  # an agent tidying up needs no answer to that
        self.assertEqual((code, out['status'], out['answer']), (200, 'answered', 'No'))

    def test_an_open_card_says_how_urgent_its_task_is(self):
        body = '## Goal\nx\n## Done-test\npicked\n## Steps\n1. z'
        _, t = self.call('/api/tasks', {'title': 'Disks back', 'body': body, 'priority': 1}, self.AGENT)
        _, plain = self.call('/api/tasks', {'title': 'Pick a plan', 'body': body}, self.AGENT)
        for tid in (t['id'], plain['id']):
            ask = {'question': f'Go on with {tid}?', 'options': ['Yes', 'No'], 'task_id': tid}
            self.assertEqual(self.call('/api/questions', ask, self.AGENT)[0], 201)
        got = {q['task_id']: q['task_priority'] for q in self.call('/api/questions?status=open')[1]['questions']}
        self.assertEqual(got, {t['id']: 1, plain['id']: None})

    def test_closing_a_task_through_the_api_withdraws_its_question(self):
        _, t = self.call('/api/tasks', {'title': 'Pick a plan', 'body': '## Goal\nx\n## Done-test\npicked\n## Steps\n1. z'}, self.AGENT)
        self.call(f"/api/tasks/{t['id']}/comments", {'text': '⏳ Needs you: monthly or yearly?', 'author': 'task-agent'}, self.AGENT)
        self.assertEqual(len(self.call('/api/questions?status=open')[1]['questions']), 1)
        self.assertEqual(self.call(f"/api/tasks/{t['id']}", {'status': 'done'}, self.AGENT)[0], 200)
        self.assertEqual(self.call('/api/questions?status=open')[1]['questions'], [])
        q = self.call('/api/questions?status=withdrawn')[1]['questions'][0]
        self.assertEqual((q['task_id'], q['answer_note']), (t['id'], 'task closed'))

    def test_an_agent_cannot_claim_his_hands(self):
        # his own hands (the page, a task note) count as approval for risky actions; the token may not say so itself
        _, q = self.call('/api/questions', {'question': 'Push live?', 'options': ['Yes']}, self.AGENT)
        code, out = self.call(f"/api/questions/{q['id']}/answer", {'answer': 'Yes', 'via': 'page'}, self.AGENT)
        self.assertEqual(code, 400, out)
        self.assertEqual(self.call(f"/api/questions/{q['id']}")[1]['status'], 'open')
        code, out = self.call('/api/questions', {'question': 'Deploy?', 'answer': 'Yes', 'via': 'task'}, self.AGENT)
        self.assertEqual(code, 400, out)
        code, q = self.call(f"/api/questions/{q['id']}/answer", {'answer': 'Yes', 'via': 'chat'}, self.AGENT)
        self.assertEqual((code, q['answered_via']), (200, 'chat'))  # the asking session's own chat stays the agent's to log

    def test_another_site_cannot_answer_with_his_login(self):
        _, q = self.call('/api/questions', {'question': 'x?', 'options': ['a']}, self.AGENT)
        code, _ = self.call(f"/api/questions/{q['id']}/answer", {'answer': 'a'}, dict(self.me(), **{'Sec-Fetch-Site': 'cross-site'}))
        self.assertEqual(code, 403)

    def test_the_page_is_served_at_beacon_decisions(self):
        for path, host in (('/decisions', 'beacon'), ('/decisions', '127.0.0.1')):
            code, body = self.call(path, headers={'Host': host})
            self.assertEqual(code, 200)
            self.assertIn('<title>Beacon · Decisions</title>'.encode(), body)
        self.assertIn('<title>Beacon · Tasks</title>'.encode(), self.call('/', headers={'Host': 'beacon'})[1])
        import http.client
        for path, to, code in (('/questions', '/decisions', 301), ('/decisions/', '/decisions', 302)):
            c = http.client.HTTPConnection('127.0.0.1', self.httpd.server_address[1])
            c.request('GET', path, headers={'Host': 'beacon'})
            r = c.getresponse()
            self.assertEqual((r.status, r.getheader('Location')), (code, to), path)
            c.close()


class QuestionsCliTest(LiveHub, unittest.TestCase):
    """What an agent runs: `tasks ask`, then `tasks wait` in the background."""

    def setUp(self):
        super().setUp()
        self.env = {k: os.environ.get(k) for k in ('TASKS_TOKEN', 'CLAUDE_CODE_SESSION_ID', 'HOME', 'TASKS_HOOKS')}
        os.environ['TASKS_TOKEN'] = 'tok'
        os.environ['CLAUDE_CODE_SESSION_ID'] = 'abc-123'
        os.environ['TASKS_HOOKS'] = '1'  # the hooks run whatever started the tests
        loader = importlib.machinery.SourceFileLoader('tasks_cli', os.path.join(ROOT, 'client', 'tasks'))
        spec = importlib.util.spec_from_loader('tasks_cli', loader)
        self.cli = importlib.util.module_from_spec(spec)
        loader.exec_module(self.cli)
        self.cli.URL = self.base
        self.cli.retry_ending_later = lambda sid: None  # no detached helper outlives a test

    def tearDown(self):
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        super().tearDown()

    def run_cli(self, *argv, stdin=None):
        if argv and argv[0] == 'ask' and '-c' not in argv and '--context' not in argv:
            argv = (*argv, '-c', '- 🧪 what it is about')  # every real ask carries one (the hub refuses it bare)
        out = io.StringIO()
        saved = sys.stdin
        sys.stdin = io.StringIO(stdin) if stdin is not None else saved
        try:
            with contextlib.redirect_stdout(out):
                self.cli.main(list(argv))
        finally:
            sys.stdin = saved
        return out.getvalue()

    def test_ask_with_a_draft_then_the_waiting_agent_gets_his_text(self):
        path = os.path.join(self.tmp.name, 'mail.txt')
        with open(path, 'w', encoding='utf-8') as f:
            f.write('Hi Anna,\nsee you on Monday.\n')
        # "send it" and "look" are about the text in the box: no checklist for his hands, no --see
        self.run_cli('ask', 'Send it, or change how it looks?', '-o', 'Send', '-o', 'Skip', '--draft', path)
        q = self.server.Handler.questions.get(1)
        self.assertEqual((q['draft'], q['blocking'], q['needs_see']), ('Hi Anna,\nsee you on Monday.', True, False))
        self.server.Handler.questions.answer(1, {'answer': 'Send', 'draft': 'Hi Anna,\nsee you on Tuesday.'})
        out = self.run_cli('wait', '1', '--every', '0.05')
        self.assertIn('\nHi Anna,\nsee you on Tuesday.\n', out)
        self.assertNotIn('Monday', out)
        self.run_cli('ask', 'Send the second one?', '-o', 'Send', '--draft', '-', stdin='From stdin')
        self.assertEqual(self.server.Handler.questions.get(2)['draft'], 'From stdin')
        with self.assertRaises(SystemExit):
            self.run_cli('ask', 'Send the third one?', '-o', 'Send', '--draft', path + '.missing')
        for empty in ('', ' \n'):  # no text, no box: the card would not wait for him
            with self.assertRaises(SystemExit):
                self.run_cli('ask', 'Send the fourth one?', '-o', 'Send', '--draft', '-', stdin=empty)
        self.assertIsNone(self.server.Handler.questions.get(3))

    def test_ask_then_wait_until_he_answers(self):
        out = self.run_cli('ask', 'Monthly or yearly?', '-o', 'Monthly :: cheaper start', '-o', 'Yearly', '-k', 'tech-choice', '-p', 'budget')
        self.assertTrue(out.startswith('?1  Monthly or yearly?  [budget]  tech-choice  going on with: Monthly\nhttp://beacon/decisions#/q/1'), out)
        self.assertIn("Don't run `tasks wait`", out)
        q = self.server.Handler.questions.get(1)
        self.assertEqual((q['session_id'], q['options'][0]), ('Claude Code:abc-123', {'label': 'Monthly', 'detail': 'cheaper start'}))

        def answer_soon():
            time.sleep(0.3)
            self.server.Handler.questions.answer(1, {'answer': 'Yearly', 'note': 'keep history', 'standing': True})
        threading.Thread(target=answer_soon).start()
        out = self.run_cli('wait', '?1', '--every', '0.1')
        self.assertTrue(out.startswith('?1 answered: Yearly\nnote: keep history\n(not your default'), out)
        self.assertIn('standing rule', out)
        self.assertTrue(self.server.Handler.questions.get(1)['applied_at'])

    # Where an answer is carried out (2026-11-22, ai-brain claude-code-session-size): same work stays with the
    # asking session, other work or a big idle session goes to a fresh one.
    def transcript(self, size, ago):
        cfg = os.path.join(self.tmp.name, 'claude')
        os.makedirs(os.path.join(cfg, 'projects', '-root-projects-x'), exist_ok=True)
        saved = os.environ.get('CLAUDE_CONFIG_DIR')
        os.environ['CLAUDE_CONFIG_DIR'] = cfg
        self.addCleanup(lambda: os.environ.pop('CLAUDE_CONFIG_DIR', None) if saved is None
                        else os.environ.__setitem__('CLAUDE_CONFIG_DIR', saved))
        at = time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime(time.time() - ago))
        rows = [{'type': 'assistant', 'timestamp': at, 'message': {'usage': {
                    'input_tokens': 10, 'cache_read_input_tokens': size - 10, 'cache_creation_input_tokens': 0}}},
                {'type': 'assistant', 'isSidechain': True, 'timestamp': at, 'message': {'usage': {'input_tokens': 5}}},
                {'type': 'user', 'timestamp': at, 'message': {'content': 'hi'}}]
        with open(os.path.join(cfg, 'projects', '-root-projects-x', 'abc-123.jsonl'), 'w') as f:
            f.write('\n'.join(json.dumps(r) for r in rows) + '\n')

    def test_a_note_while_his_step_is_open_says_to_move_the_step(self):
        # Task 2011: an agent got his pick in its chat and only noted it, so Decisions kept asking him.
        body = '## Steps\n1. 👤 The owner says: startup or larger firm.\n2. 🤖 Write the draft.\n3. 👤 The owner sends it.\n'
        t = self.server.Handler.tasks.create({'title': 'Cover mail', 'project': 'personal', 'body': body})
        out = self.run_cli('note', str(t['id']), 'He picked the startup')
        self.assertIn("still waits on his step 1", out)
        self.assertIn(f"tasks step {t['id']} 2", out)
        self.run_cli('step', str(t['id']), '2')
        self.assertNotIn('still waits', self.run_cli('note', str(t['id']), 'Draft written'))

    def ask_and_answer(self, project, task_project):
        t = self.server.Handler.tasks.create({'title': 'Clean up old PRs', 'project': task_project})
        out = self.run_cli('ask', 'Ship the new icon?', '-o', 'Yes', '-o', 'No', '-k', 'tech-choice', '-p', project,
                           '--task', str(t['id']), '--blocking', '--no-see', 'a tested code change')
        qid = int(out.split()[0].lstrip('?'))
        self.server.Handler.questions.answer(qid, {'answer': 'No'})
        return qid, t, out

    def test_an_answer_for_another_project_goes_to_a_fresh_session(self):
        qid, t, out = self.ask_and_answer('ayrus', 'beacon')
        self.assertIn('runs in a fresh session (it is work in ayrus', out)  # said when asking, so the card carries it
        out = self.run_cli('wait', str(qid), '--every', '0.1')
        self.assertIn('Handed to a fresh session, because it is work in ayrus', out)
        self.assertIn(f'tasks note {t["id"]}', out)
        q = self.server.Handler.questions.get(qid)
        self.assertIsNone(q['applied_at'])  # not taken here: the dispatcher's run takes it
        self.assertTrue(q['handoff_at'])
        self.assertIsNone(q['waited_at'])

    def test_same_work_stays_in_the_asking_session(self):
        self.transcript(120_000, 3 * 3600)  # small: idle or not, its context is worth keeping
        qid, t, out = self.ask_and_answer('beacon', 'beacon')
        self.assertNotIn('fresh session', out)
        out = self.run_cli('wait', str(qid), '--every', '0.1')
        self.assertTrue(out.startswith(f'?{qid} answered: No'), out)
        self.assertTrue(self.server.Handler.questions.get(qid)['applied_at'])

    def test_a_big_session_still_working_keeps_its_answer(self):
        self.transcript(350_000, 120)  # cache warm, context load-bearing: continue
        qid, t, _ = self.ask_and_answer('beacon', 'beacon')
        self.run_cli('wait', str(qid), '--every', '0.1')
        self.assertTrue(self.server.Handler.questions.get(qid)['applied_at'])

    def test_a_big_idle_session_hands_its_answer_on_without_waking(self):
        self.transcript(350_000, 2 * 3600)
        self.assertEqual(self.cli.session_size()[0], 350_000)  # the sidechain row is not this session's size
        qid, t, _ = self.ask_and_answer('beacon', 'beacon')
        with self.assertRaises(SystemExit) as e:
            self.run_cli('wait', str(qid), '--every', '0.1', '--timeout', '1')
        self.assertEqual(e.exception.code, 2)  # exits silently: printing would wake a 350k session to read it
        q = self.server.Handler.questions.get(qid)
        self.assertIsNone(q['applied_at'])
        self.assertIn('350k tokens and sat idle 120 min', q['handoff_reason'])

    def test_a_folder_the_session_drifted_into_is_not_other_work(self):
        # 2026-11-22 review: a beacon task's session asking from linux-setup without -p asks about its own work.
        t = self.server.Handler.tasks.create({'title': 'Power-off fix', 'project': 'beacon'})
        out = self.run_cli('ask', 'Restart the unit now?', '-o', 'Yes', '-o', 'No', '-k', 'tech-choice', '--task',
                           str(t['id']), '--blocking')
        qid = int(out.split()[0].lstrip('?'))
        self.server.Handler.questions.answer(qid, {'answer': 'No'})
        self.run_cli('wait', str(qid), '--every', '0.1')
        self.assertTrue(self.server.Handler.questions.get(qid)['applied_at'])

    def ask_low_risk(self, project, task_project):
        t = self.server.Handler.tasks.create({'title': 'Old PRs', 'project': task_project})
        out = self.run_cli('ask', 'Call it fold or norm?', '-o', 'fold', '-o', 'norm', '-k', 'naming', '-p', project,
                           '--task', str(t['id']))
        qid = int(out.split()[0].lstrip('?'))
        q = self.server.Handler.questions.get(qid)
        self.assertEqual((q['blocking'], q['gate_blocking']), (False, False))
        return qid, t

    def test_his_own_default_on_a_low_risk_card_needs_nothing_anywhere(self):
        qid, t = self.ask_low_risk('ayrus', 'beacon')
        self.server.Handler.questions.answer(qid, {'answer': 'fold'})
        out = self.run_cli('wait', str(qid), '--every', '0.1')
        self.assertIn('(your default)', out)  # it went on with fold already: nothing to hand anyone
        self.assertIsNone(self.server.Handler.questions.get(qid)['handoff_at'])

    def test_another_pick_on_a_low_risk_card_goes_fresh_and_says_who_switches(self):
        qid, t = self.ask_low_risk('ayrus', 'beacon')
        self.server.Handler.questions.answer(qid, {'answer': 'norm'})
        out = self.run_cli('wait', str(qid), '--every', '0.1')
        self.assertIn('Handed to a fresh session, because it is work in ayrus', out)
        self.assertIn("already went on with 'fold'; he picked 'norm', so the fresh session switches it", out)
        self.assertIsNone(self.server.Handler.questions.get(qid)['applied_at'])

    def test_a_card_the_gate_only_records_tells_a_holding_asker_to_say_so(self):
        # 2026-11-22: the 14 incident cards were merges and money with the gate in shadow: told "go on", yet held.
        t = self.server.Handler.tasks.create({'title': 'Old PRs', 'project': 'beacon'})
        with mock.patch.dict(os.environ, {}):
            os.environ.pop('GATE_MODE', None)
            out = self.run_cli('ask', 'Ship the new icon?', '-o', 'Yes, ship', '-o', 'No', '-k', 'design', '-p', 'ayrus',
                               '--task', str(t['id']), '--no-see', 'test')
        self.assertIn('tasks block 1', out)  # the same card turns blocking, never a second one
        qid = int(out.split()[0].lstrip('?'))
        self.server.Handler.questions.answer(qid, {'answer': 'Yes, ship'})  # the default it was told to go on with
        out = self.run_cli('wait', str(qid), '--every', '0.1')
        self.assertIn('(your default)', out)  # never a second merge from a fresh run
        self.assertIsNone(self.server.Handler.questions.get(qid)['handoff_at'])

    def test_a_big_idle_session_that_must_switch_hears_it(self):
        self.transcript(350_000, 2 * 3600)
        qid, t = self.ask_low_risk('beacon', 'beacon')
        self.server.Handler.questions.answer(qid, {'answer': 'norm'})
        out = self.run_cli('wait', str(qid), '--every', '0.1')
        self.assertIn('Stop work that depends on your default', out)  # not quiet: it would build on fold

    def test_a_hub_that_refuses_handoffs_still_gets_the_answer_carried_out(self):
        # A client updated before its hub (no /handoff route): after a few tries the asker carries it out itself.
        qid, t, _ = self.ask_and_answer('ayrus', 'beacon')
        real = self.cli.call
        def call(path, *args, **kw):
            if path.endswith('/handoff'):
                sys.exit('tasks: no such question')
            return real(path, *args, **kw)
        self.cli.call = call
        self.addCleanup(setattr, self.cli, 'call', real)
        out = self.run_cli('wait', str(qid), '--every', '0.05')
        self.assertTrue(out.startswith(f'?{qid} answered: No'), out)
        self.assertTrue(self.server.Handler.questions.get(qid)['applied_at'])

    def test_an_undo_clears_the_handoff(self):
        qid, t, _ = self.ask_and_answer('ayrus', 'beacon')
        qs = self.server.Handler.questions
        qs.handoff(qid, 'it is work in ayrus')
        q = qs.reopen(qid)
        self.assertEqual((q['status'], q['handoff_at'], q['handoff_reason']), ('open', None, None))

    def test_a_handoff_never_takes_an_answer_someone_took(self):
        qid, t, _ = self.ask_and_answer('ayrus', 'beacon')
        qs = self.server.Handler.questions
        self.assertTrue(qs.claim(qid, 'chat')[0])
        self.assertIsNone(qs.handoff(qid, 'late')['handoff_at'])

    def test_a_hands_ask_must_carry_steps_with_a_link(self):
        # 2026-11-22: the Paid Apps card was ids and a 409 error; he wants "a direct link and clear steps".
        with self.assertRaises(SystemExit) as e:
            self.run_cli('ask', "Sign Apple's Paid Apps agreement?", '-o', 'Done', '-o', 'Not now', '-k', 'setup')
        self.assertIn('--step', str(e.exception.code))
        self.assertIsNone(self.server.Handler.questions.get(1))
        url = 'https://appstoreconnect.apple.com/business'
        self.run_cli('ask', "Sign Apple's Paid Apps agreement?", '-o', 'Done', '-o', 'Not now', '-k', 'setup',
                     '--step', f'Open Business :: {url}', '--step', 'Tap View and Agree on Paid Apps')
        q = self.server.Handler.questions.get(1)
        self.assertEqual(q['steps'], [{'text': 'Open Business', 'url': url}, {'text': 'Tap View and Agree on Paid Apps'}])
        self.assertFalse(q['needs_see'])  # the step's link is what he opens
        # A rewrite replaces the checklist, never doubles it.
        self.run_cli('steps', '1', f'Open Agreements :: {url}', 'Accept', 'Add your bank')
        self.assertEqual([x['text'] for x in self.server.Handler.questions.get(1)['steps']],
                         ['Open Agreements', 'Accept', 'Add your bank'])

    def test_a_look_question_must_carry_what_to_look_at(self):
        # 2026-11-22: "put the leaving card live on the site?" with nothing to see sent him back to Claude.
        with self.assertRaises(SystemExit) as e:
            self.run_cli('ask', 'alex.example: put the leaving card live on the site?', '-o', 'Yes', '-o', 'Not yet')
        self.assertIn('--see', str(e.exception.code))
        self.assertIsNone(self.server.Handler.questions.get(1))
        png = os.path.join(self.tmp.name, 'card.png')
        with open(png, 'wb') as f:
            f.write(b'\x89PNG\r\n\x1a\nfake')
        self.run_cli('ask', 'Put the leaving card live on the site?', '-o', 'Yes', '-o', 'Not yet',
                     '--see', 'Preview :: http://alex-site/exit', '--see', png)
        q = self.server.Handler.questions.get(1)
        self.assertEqual(q['see'][0], {'url': 'http://alex-site/exit', 'label': 'Preview'})
        pic = q['see'][1]['picture']
        self.assertRegex(pic, r'^/api/questions/file/[0-9a-f]{16}\.png$')
        self.assertFalse(q['needs_see'])
        # The screenshot can show anything: his login or the token only.
        self.assertEqual(self.call(pic)[0], 401)
        status, body = self.call(pic, headers=self.me())
        self.assertEqual((status, body), (200, b'\x89PNG\r\n\x1a\nfake'))
        self.assertEqual(self.call('/api/questions/file/../u.db', headers=self.me())[0], 404)
        # Nothing to see is said out loud; a link found later is added with `tasks see`.
        self.run_cli('ask', 'Ship the README typo fix?', '-o', 'Yes', '--no-see', 'one word in a README')
        self.assertFalse(self.server.Handler.questions.get(2)['needs_see'])
        # A picture alone is refused: he wants the link to the thing itself (four 👎, 2026-11-23..24).
        with self.assertRaises(SystemExit) as e:
            self.run_cli('ask', 'Put the leaving card live on the site?', '-o', 'Yes', '--see', png)
        self.assertIn('no link', str(e.exception.code))
        self.run_cli('ask', 'Fly in the editor: is up/down right?', '-o', 'Yes', '--see', png, '--no-see', 'a game in the editor')
        self.assertEqual(len(self.server.Handler.questions.get(3)['see']), 1)
        self.run_cli('see', '2', 'https://github.com/x/y/pull/3', 'http://beacon/shot.png')
        self.assertEqual(self.server.Handler.questions.get(2)['see'],
                         [{'url': 'https://github.com/x/y/pull/3'}, {'picture': 'http://beacon/shot.png'}])
        with self.assertRaises(SystemExit):
            self.run_cli('see', '2', 'javascript:alert(1)')
        # A voice sample plays on the card (2026-11-23: "I need the voice actually there to be able to play it").
        mp3 = os.path.join(self.tmp.name, 'voice.mp3')
        with open(mp3, 'wb') as f:
            f.write(b'ID3fake')
        self.run_cli('ask', 'Keep this voice?', '-o', 'Keep it', '--see', 'Voice :: ' + mp3, '--see', 'https://x.example/v.m4a')
        see = self.server.Handler.questions.get(4)['see']
        self.assertRegex(see[0]['audio'], r'^/api/questions/file/[0-9a-f]{16}\.mp3$')
        self.assertEqual(see[0]['label'], 'Voice')
        self.assertEqual(see[1], {'audio': 'https://x.example/v.m4a'})
        self.assertEqual(self.call(see[0]['audio'], headers=self.me()), (200, b'ID3fake'))

    def test_a_look_question_from_elsewhere_is_marked_on_its_card(self):
        q = self.server.Handler.questions.create({'question': 'Merge the redesign?', 'options': ['Yes'], 'project': 'x'})
        self.assertTrue(q['needs_see'])
        self.assertFalse(self.server.Handler.questions.create({'question': 'Merge the redesign?', 'options': ['Yes'],
                                                               'context': 'https://github.com/o/r/pull/7',
                                                               'project': 'y'})['needs_see'])  # its link is there
        self.assertFalse(self.server.Handler.questions.create({'question': 'Renew OpenCode Go?', 'options': ['Yes'],
                                                               'project': 'x'})['needs_see'])
        with self.assertRaises(ValueError):
            self.server.Handler.questions.create({'question': 'x?', 'see': ['javascript:alert(1)']})

    def test_wait_gives_up_on_a_timeout_or_a_withdrawn_question(self):
        self.run_cli('ask', 'x?', '-o', 'a', '--blocking')
        with self.assertRaises(SystemExit) as e:
            self.run_cli('wait', '1', '--timeout', '0.2', '--every', '0.1')
        self.assertEqual(e.exception.code, 2)
        self.run_cli('withdraw', '1', '-m', 'found it in the README')
        with self.assertRaises(SystemExit) as e:
            self.run_cli('wait', '1', '--every', '0.1')
        self.assertEqual(e.exception.code, 3)

    def test_the_log_and_the_kinds(self):
        self.run_cli('ask', 'a?', '-o', 'yes', '-k', 'merge', '--see', 'https://github.com/o/r/pull/1')
        self.run_cli('answer', '1', 'yes', '--always')
        self.assertIn('answered: yes', self.run_cli('questions', '--answered'))
        self.assertEqual(self.run_cli('questions'), 'nothing open\n')
        self.assertIn("merge            answered   1  took the agent's default   1  standing 1", self.run_cli('questions', '--kinds'))

    def test_an_answer_in_the_asking_chat_is_logged_as_taken(self):
        self.run_cli('ask', 'Ship it?', '-o', 'Yes', '-o', 'No', '-k', 'release', '--no-see', 'a backend release')
        self.run_cli('answer', '1', 'No', '--chat', '-m', 'wait for Monday')
        q = self.server.Handler.questions.get(1)
        self.assertEqual((q['status'], q['answer'], q['answered_via'], q['matched_default']), ('answered', 'No', 'chat', False))
        self.assertTrue(q['applied_at'])  # the asking session has it: questions-applier must not run it again
        self.assertEqual(self.server.Handler.questions.list('answered', pending=True), [])

    def asked_by_another(self):
        self.run_cli('ask', 'Ship it?', '-o', 'Yes', '-o', 'No', '-k', 'release', '--blocking', '--no-see', 'a release')
        os.environ['CLAUDE_CODE_SESSION_ID'] = 'other-9'
        os.environ['HOME'] = tempfile.mkdtemp()

    def hear(self, sid):
        ev = {'session_id': sid, 'prompt': 'how is it going?', 'cwd': '/nonexistent'}
        out = self.run_cli('hook-prompt', stdin=json.dumps(ev))
        return json.loads(out)['hookSpecificOutput']['additionalContext'] if out else ''

    def test_an_answer_recorded_in_another_chat_reaches_the_one_that_asked(self):
        self.asked_by_another()
        self.assertIn("Don't carry it out here", self.run_cli('answer', '1', 'Yes', '--about', 'Ship it?'))
        qs = self.server.Handler.questions
        self.assertEqual([q['id'] for q in qs.list('answered', pending=True)], [1])  # waits to be taken, like a tap
        self.assertNotIn('Ship it', self.hear('other-9'))  # the chat that only recorded it is handed nothing
        heard = self.hear('abc-123')
        self.assertIn('?1 answered: Yes', heard)
        self.assertIn('from another chat', heard)
        self.assertEqual(qs.get(1)['taken_by'], 'Claude Code:abc-123 (chat)')
        self.assertFalse(qs.claim(1, 'answer-dispatcher')[0])  # once

    def test_a_chat_that_carries_it_out_itself_takes_it_as_it_records_it(self):
        self.asked_by_another()
        self.assertNotIn("Don't carry it out", self.run_cli('answer', '1', 'Yes', '--here', '--about', 'Ship it?'))
        qs = self.server.Handler.questions
        self.assertEqual((qs.get(1)['taken_by'], qs.list('answered', pending=True)), ('Claude Code:other-9', []))
        self.assertFalse(qs.claim(1, 'answer-dispatcher')[0])
        self.assertIn('that chat carries it out', self.hear('abc-123'))  # the asker hears it, and does not do it too

    def test_a_box_answered_in_another_chat_is_told_as_that(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        for flag, said in (('--here', 'that chat carries it out: do not repeat it'), ('', 'in another chat (an agent')):
            with self.subTest(flag):
                sid = 'box' + (flag or '--relay')
                box = {'session_id': sid, 'tool_use_id': 'tu-1', 'tool_name': 'mcp__ccd_turn__wrap_up',
                       'tool_input': {'ask': f'Merge {flag}?', 'actions': [{'label': 'Merge'}, {'label': 'Close it'}]}}
                self.run_cli('hook-ask', stdin=json.dumps(box))
                os.environ['CLAUDE_CODE_SESSION_ID'] = 'other-9'
                self.run_cli('answer', str(self.server.Handler.questions.list('open')[0]['id']), 'Merge', '--about', f'Merge {flag}?',
                             *filter(None, [flag]))
                heard = self.hear(sid)
                self.assertIn(said, heard)
                self.assertNotIn('answer-dispatcher', heard)
                self.assertNotIn('on the decisions page', heard)

    def test_the_author_of_a_task_note_is_its_asker_whoever_works_the_task_now(self):
        hub = self.server.Handler
        t = hub.tasks.create({'title': 'Pick a plan'})
        hub.tasks.link(t['id'], 'Claude Code:newer-one')
        hub.tasks.comment(t['id'], '⏳ Needs you: monthly or yearly?', 'Claude Code abc-123')
        self.run_cli('answer', '1', 'yearly', '--here', '--about', 'monthly or yearly?')
        self.assertEqual(hub.questions.list('answered', pending=True), [])

    def test_an_older_client_that_does_not_say_who_it_is_is_the_asker(self):
        self.asked_by_another()
        self.assertTrue(self.cli.call('/api/questions/1/answer', {'answer': 'Yes', 'via': 'chat'})['applied_at'])

    def test_a_chat_answer_is_logged_by_the_hook(self):
        ev = {'session_id': 'sess-1', 'tool_use_id': 'tu-1', 'cwd': '/nonexistent', 'tool_name': 'AskUserQuestion',
              'tool_input': {'questions': [
                  {'question': 'Stripe account?', 'header': 'Stripe', 'options': [{'label': 'Existing', 'description': 'keys in the vault'}, {'label': 'New'}]},
                  {'question': 'Price?', 'header': 'Pricing', 'options': [{'label': '$9'}, {'label': '$19 (Recommended)'}]}]},
              'tool_response': {'answers': {'Stripe account?': 'New', 'Price?': '$19 (Recommended)'}}}
        self.run_cli('hook-ask', stdin=json.dumps(ev))
        self.run_cli('hook-ask', stdin=json.dumps(ev))  # a retried hook logs nothing twice
        rows = self.server.Handler.questions.list('answered')
        self.assertEqual(sorted((q['kind'], q['answer'], q['matched_default'], q['answered_via']) for q in rows),
                         [('pricing', '$19 (Recommended)', True, 'chat'), ('stripe', 'New', False, 'chat')])
        self.assertEqual(rows[0]['session_id'], 'Claude Code:sess-1')

    def test_chat_buttons_are_on_the_page_while_shown_and_the_chat_answer_settles_that_card(self):
        q = {'question': 'Which app carries the pings?', 'header': 'Channel',
             'options': [{'label': 'Beacon app', 'description': 'free'}, {'label': 'Pushover'}]}
        ev = {'session_id': 'sess-2', 'tool_use_id': 'tu-9', 'cwd': '/nonexistent', 'tool_name': 'AskUserQuestion',
              'tool_input': {'questions': [q]}}
        self.run_cli('hook-ask', stdin=json.dumps({**ev, 'hook_event_name': 'PreToolUse'}))
        self.run_cli('hook-ask', stdin=json.dumps({**ev, 'hook_event_name': 'PreToolUse'}))  # retried: one card
        shown = self.server.Handler.questions.list('open')
        self.assertEqual([(c['question'], c['session_id']) for c in shown],
                         [('Which app carries the pings?', 'Claude Code:sess-2')])
        done = {**ev, 'hook_event_name': 'PostToolUse', 'tool_response': {'answers': {q['question']: 'Pushover'}}}
        self.run_cli('hook-ask', stdin=json.dumps(done))
        self.run_cli('hook-ask', stdin=json.dumps(done))  # retried: nothing logged twice
        rows = self.server.Handler.questions.list('answered')
        self.assertEqual([(c['id'], c['answer'], c['answered_via']) for c in rows], [(shown[0]['id'], 'Pushover', 'chat')])
        self.assertEqual(self.server.Handler.questions.list('open'), [])

    PLACEHOLDER = ('[User did not answer this question — they sent a message instead. Treat that message as their '
                   'response; do not re-ask.]')

    def typed_dialog(self, *asks, sid='sess-t', call='tu-t', shown=True):
        """A dialog he answered by typing: its transcript (call line only, so far) and its PostToolUse event."""
        os.environ['HOME'] = tempfile.mkdtemp()
        log = os.path.join(os.environ['HOME'], 'log.jsonl')
        with open(log, 'w') as f:
            f.write(json.dumps({'type': 'assistant', 'timestamp': '2026-01-01T10:00:00.000Z', 'message': {'content': [
                {'type': 'tool_use', 'id': call, 'name': 'AskUserQuestion', 'input': {}}]}}) + '\n')
        ev = {'session_id': sid, 'tool_use_id': call, 'cwd': '/nonexistent', 'tool_name': 'AskUserQuestion',
              'transcript_path': log,
              'tool_input': {'questions': [{'question': a, 'options': [{'label': 'Yes'}, {'label': 'No'}]}
                                           for a in asks]}}
        if shown:  # its buttons mirrored to cards (else each answer is logged as a new card)
            self.run_cli('hook-ask', stdin=json.dumps({**ev, 'hook_event_name': 'PreToolUse'}))
        done = {**ev, 'hook_event_name': 'PostToolUse',
                'tool_response': {'answers': {a: self.PLACEHOLDER for a in asks}}}
        return log, done

    @staticmethod
    def typed(log, prompt, call='tu-t', kind='human'):
        """The dialog's result, then a queued message (`kind` 'human': one he typed), as Claude Code writes them."""
        with open(log, 'a') as f:
            result = {'type': 'tool_result', 'tool_use_id': call}
            f.write(json.dumps({'type': 'user', 'message': {'content': [result]}}) + '\n')
            f.write(json.dumps({'type': 'attachment', 'attachment': {
                'type': 'queued_command', 'prompt': prompt, 'origin': {'kind': kind}}}) + '\n')

    @staticmethod
    def next_turn(log):
        with open(log, 'a') as f:
            f.write(json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'ok'}]}}) + '\n')

    def stop(self, log, sid='sess-t', **extra):
        ev = {'session_id': sid, 'transcript_path': log, 'last_assistant_message': 'ok', 'hook_event_name': 'Stop',
              'cwd': '/nonexistent', **extra}
        with mock.patch.object(self.cli, 'post_ending'):
            return self.run_cli('hook-stop', stdin=json.dumps(ev))

    @staticmethod
    def kept(path):
        with open(path) as f:
            return json.load(f)

    def test_a_long_turn_after_the_dialog_never_hides_its_reply(self):
        log, done = self.typed_dialog('Ship the redesign?')
        with mock.patch.object(self.cli, 'TYPED_TAIL', 400):
            self.run_cli('hook-ask', stdin=json.dumps(done))
            with open(log, 'a') as f:
                f.write(json.dumps({'type': 'user', 'message': {'content': [
                    {'type': 'tool_result', 'tool_use_id': 'tu-t'}]}}) + '\n')
                f.write(json.dumps({'type': 'attachment', 'attachment': {
                    'type': 'queued_command', 'prompt': 'stages', 'origin': {'kind': 'human'}}}) + '\n')
                for _ in range(20):  # the turn's work: far more than the tail behind the dialog
                    work = {'type': 'text', 'text': 'x' * 100}
                    f.write(json.dumps({'type': 'assistant', 'message': {'content': [work]}}) + '\n')
            self.stop(log)
        self.assertEqual([q['answer'] for q in self.server.Handler.questions.list('answered')], ['stages'])

    def test_a_refused_or_maybe_landed_post_is_never_sent_again(self):
        for err in (urllib.error.HTTPError('u', 400, 'bad', None, None), urllib.error.URLError(TimeoutError('slow'))):
            log, done = self.typed_dialog('Ship the redesign?', sid=f'sess-{id(err)}', shown=False)
            self.run_cli('hook-ask', stdin=json.dumps(done))
            self.typed(log, 'yes')
            with mock.patch.object(self.cli, '_quick_post', side_effect=err), contextlib.redirect_stderr(io.StringIO()):
                self.cli.settle_typed(f'sess-{id(err)}')
            self.assertEqual(self.cli.typed_files(f'sess-{id(err)}'), [])

    def test_a_failed_read_keeps_the_dialog_for_the_next_hook(self):
        log, done = self.typed_dialog('Ship the redesign?')
        self.run_cli('hook-ask', stdin=json.dumps(done))
        self.typed(log, 'yes')
        slow = urllib.error.URLError(TimeoutError('slow'))
        with mock.patch.object(self.cli, 'open_question_for_box', side_effect=slow), \
                contextlib.redirect_stderr(io.StringIO()):
            self.cli.settle_typed('sess-t')  # nothing was written: it waits
        self.assertEqual(len(self.cli.typed_files('sess-t')), 1)
        self.cli.settle_typed('sess-t')
        self.assertEqual([q['answer'] for q in self.server.Handler.questions.list('answered')], ['yes'])

    def test_a_swept_dialog_never_claims_his_page_answer(self):
        log, done = self.typed_dialog('Ship the redesign?', sid='sess-gone')
        self.run_cli('hook-ask', stdin=json.dumps(done))
        qs = self.server.Handler.questions
        card = qs.answer(qs.list('open')[0]['id'], {'answer': 'No', 'via': 'page'}, hands=True)
        self.typed(log, 'yes')
        old = time.time() - self.cli.TYPED_SWEEP_S - 1
        for path in (self.cli.typed_files('sess-gone')[0], log):
            os.utime(path, (old, old))
        self.assertEqual(self.cli.settle_typed('sess-other'), [])
        self.assertEqual(self.cli.typed_files('sess-gone'), [])
        self.assertFalse(qs.get(card['id']).get('taken_by'))  # left for the dispatcher

    def test_no_typed_words_defer_to_his_page_answer(self):
        log, done = self.typed_dialog('Ship the redesign?')
        self.run_cli('hook-ask', stdin=json.dumps(done))
        qs = self.server.Handler.questions
        qs.answer(qs.list('open')[0]['id'], {'answer': 'No', 'via': 'page'}, hands=True)
        self.typed(log, 'a build finished', kind='task-notification')
        self.next_turn(log)
        out = json.loads(self.stop(log))
        self.assertIn("'No'. Go by that answer.", out['reason'])
        self.assertEqual([q['answer'] for q in qs.list('answered')], ['No'])

    def test_only_a_message_he_typed_is_his_answer(self):
        log, done = self.typed_dialog('Ship the redesign?')
        self.run_cli('hook-ask', stdin=json.dumps(done))
        self.typed(log, '<task-notification>build done</task-notification>', kind='task-notification')
        self.stop(log)  # a notification is not his answer: it still waits
        self.assertEqual(self.server.Handler.questions.list('answered'), [])
        with open(log, 'a') as f:
            row = {'type': 'attachment', 'attachment': {'type': 'queued_command', 'prompt': 'no origin'}}
            f.write(json.dumps(row) + '\n')
        self.next_turn(log)  # the model went on with no message of his
        self.stop(log)
        self.assertEqual(self.server.Handler.questions.list('answered'), [])  # never "He decided" with no words of his
        self.assertEqual([q['status'] for q in self.server.Handler.questions.list('withdrawn')], ['withdrawn'])

    def test_a_page_answer_given_while_the_typed_reply_waited_is_told_to_the_chat(self):
        log, done = self.typed_dialog('Ship the redesign?')
        self.run_cli('hook-ask', stdin=json.dumps(done))
        qs = self.server.Handler.questions
        qs.answer(qs.list('open')[0]['id'], {'answer': 'No', 'via': 'page'}, hands=True)
        self.typed(log, 'yes, ship it')
        out = json.loads(self.stop(log))
        self.assertEqual(out['decision'], 'block')
        self.assertIn('No', out['reason'])
        self.assertEqual([q['answer'] for q in qs.list('answered')], ['No'])

    def test_the_backfill_stores_the_typed_message_over_an_old_placeholder(self):
        script = os.path.join(ROOT, 'scripts', 'backfill_typed_answers.py')
        spec = importlib.util.spec_from_file_location('backfill', script)
        backfill = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(backfill)
        log, _done = self.typed_dialog('Ship the redesign?')
        qs = self.server.Handler.questions
        card = qs.list('open')[0]
        with qs.store.connect() as con:  # stored before the fix
            con.execute("UPDATE questions SET status = 'answered', answer = ?, answered_via = 'chat' WHERE id = ?",
                        (self.PLACEHOLDER, card['id']))
        self.typed(log, 'plan it in stages')
        with mock.patch.object(backfill, 'load_cli', return_value=self.cli), \
                mock.patch.object(self.cli, 'session_log', return_value=log), contextlib.redirect_stdout(io.StringIO()):
            backfill.main([])
            self.assertEqual(qs.get(card['id'])['answer'], self.PLACEHOLDER)  # a dry run stores nothing
            backfill.main(['--apply'])
        self.assertEqual(qs.get(card['id'])['answer'], 'plan it in stages')

    def test_a_tapped_and_a_typed_answer_in_one_dialog(self):
        log, done = self.typed_dialog('Ship the redesign?', 'Which tab first?')
        done['tool_response'] = ('User has answered your questions: "Ship the redesign?"="Yes", '
                                 f'"Which tab first?"="{self.PLACEHOLDER}".')  # the string form
        self.run_cli('hook-ask', stdin=json.dumps(done))
        self.assertEqual([q['answer'] for q in self.server.Handler.questions.list('answered')], ['Yes'])
        self.typed(log, 'Tasks, then Decisions')
        self.run_cli('hook-prompt', stdin=json.dumps({'session_id': 'sess-t', 'prompt': 'go', 'cwd': '/nonexistent',
                                                      'transcript_path': log}))
        rows = self.server.Handler.questions.list('answered')
        self.assertEqual(sorted(q['answer'] for q in rows), ['Tasks, then Decisions', 'Yes'])
        self.assertEqual(self.server.Handler.questions.list('open'), [])

    def test_a_hub_away_keeps_only_the_questions_not_posted(self):
        log, done = self.typed_dialog('Ship the redesign?', 'Which tab first?', call='tu-h', shown=False)
        self.run_cli('hook-ask', stdin=json.dumps(done))
        self.typed(log, 'later', call='tu-h')
        real, posted = self.cli._quick_post, []

        def flaky(path, body):
            if posted:
                raise urllib.error.URLError(ConnectionRefusedError('hub away'))
            posted.append(body['question'])
            return real(path, body)
        with mock.patch.object(self.cli, '_quick_post', side_effect=flaky):
            self.cli.settle_typed('sess-t')
        kept = [self.kept(p)['typed_only'] for p in self.cli.typed_files('sess-t')]
        self.assertEqual(kept, [[q for q in ('Ship the redesign?', 'Which tab first?') if q not in posted]])
        self.cli.settle_typed('sess-t')
        self.assertEqual(self.cli.typed_files('sess-t'), [])
        chat = [q for q in self.server.Handler.questions.list('answered') if q['answered_via'] == 'chat']
        self.assertEqual(sorted(q['question'] for q in chat if q['answer'] == 'later'),
                         ['Ship the redesign?', 'Which tab first?'])

    def test_a_session_that_ended_before_settling_is_swept_by_another(self):
        log, done = self.typed_dialog('Ship the redesign?', sid='sess-gone')
        self.run_cli('hook-ask', stdin=json.dumps(done))
        self.typed(log, 'yes, ship it')
        self.cli.settle_typed('sess-other')  # too fresh: its own session may still settle it
        self.assertEqual(self.server.Handler.questions.list('answered'), [])
        old = time.time() - self.cli.TYPED_SWEEP_S - 1
        os.utime(self.cli.typed_files('sess-gone')[0], (old, old))
        self.cli.settle_typed('sess-other')  # its transcript still moves: the session lives, it settles its own
        self.assertEqual(self.server.Handler.questions.list('answered'), [])
        os.utime(log, (old, old))
        self.assertEqual(self.cli.settle_typed('sess-other'), [])
        self.assertEqual([q['answer'] for q in self.server.Handler.questions.list('answered')], ['yes, ship it'])

    def test_a_typed_reply_in_the_log_already_is_his_answer(self):
        log, done = self.typed_dialog('Ship the redesign?')
        self.typed(log, 'not yet, plan it in stages first')
        self.run_cli('hook-ask', stdin=json.dumps(done))
        rows = self.server.Handler.questions.list('answered')
        self.assertEqual([(q['answer'], q['answered_via']) for q in rows],
                         [('not yet, plan it in stages first', 'chat')])
        self.assertEqual(self.server.Handler.questions.list('open'), [])

    def test_a_typed_reply_written_after_the_hook_is_taken_at_the_turns_end(self):
        log, done = self.typed_dialog('Ship the redesign?', 'Which tab first?')
        self.run_cli('hook-ask', stdin=json.dumps(done))  # the message is not in the transcript yet
        self.assertEqual(len(self.server.Handler.questions.list('open')), 2)  # waits: no placeholder stored
        self.assertEqual(self.server.Handler.questions.list('answered'), [])
        self.typed(log, [{'type': 'image', 'source': {}}, {'type': 'text', 'text': 'this picture, both of them'}])
        self.stop(log)
        self.stop(log)  # the next stop answers nothing twice
        rows = self.server.Handler.questions.list('answered')
        self.assertEqual(sorted(q['answer'] for q in rows), ['this picture, both of them\n(with a picture)'] * 2)
        self.assertEqual(self.server.Handler.questions.list('open'), [])
        self.assertEqual(self.cli.typed_files('sess-t'), [])

    def test_a_typed_reply_never_found_closes_the_card_without_the_placeholder(self):
        _log, done = self.typed_dialog('Ship the redesign?')
        self.run_cli('hook-ask', stdin=json.dumps(done))
        path = self.cli.typed_files('sess-t')[0]
        kept = {**self.kept(path), 'typed_since': time.time() - self.cli.TYPED_WAIT_S - 1}  # an hour and more later
        with open(path, 'w') as f:
            json.dump(kept, f)
        self.cli.settle_typed('sess-t')
        self.assertEqual(self.server.Handler.questions.list('answered'), [])
        self.assertEqual(len(self.server.Handler.questions.list('withdrawn')), 1)

    def test_a_dialog_its_own_killed_hook_claimed_is_settled_by_the_next_hook(self):
        log, done = self.typed_dialog('Ship the redesign?')
        self.run_cli('hook-ask', stdin=json.dumps(done))
        path = self.cli.typed_files('sess-t')[0]
        busy = path + '.busy4242'  # a hook killed while settling it
        os.replace(path, busy)
        old = time.time() - self.cli.TYPED_STUCK_S - 1
        os.utime(busy, (old, old))
        self.typed(log, 'yes, ship it')
        self.cli.settle_typed('sess-t')
        self.assertEqual([q['answer'] for q in self.server.Handler.questions.list('answered')], ['yes, ship it'])
        self.assertFalse(os.path.exists(busy))

    def test_the_hub_refuses_the_placeholder_and_corrects_an_old_one(self):
        qs = self.server.Handler.questions
        with self.assertRaises(ValueError):
            qs.create({'question': 'Go?', 'answer': self.PLACEHOLDER, 'via': 'chat'})
        q = qs.create({'question': 'Go?', 'options': ['Yes']})
        with self.assertRaises(ValueError):
            qs.answer(q['id'], {'answer': self.PLACEHOLDER, 'via': 'chat'})
        with qs.store.connect() as con:  # stored before the fix
            con.execute("UPDATE questions SET status = 'answered', answer = ?, answered_via = 'chat', applied_at = 1 "
                        "WHERE id = ?", (self.PLACEHOLDER, q['id']))
        fixed = qs.answer(q['id'], {'answer': 'only after Monday', 'via': 'chat'})
        self.assertEqual((fixed['status'], fixed['answer'], fixed['applied_at']), ('answered', 'only after Monday', 1))
        with self.assertRaises(ValueError):  # a real answer is never overwritten
            qs.answer(q['id'], {'answer': 'something else', 'via': 'chat'})
        self.assertEqual(qs.withdraw(q['id'])['status'], 'answered')  # nor withdrawn

    def test_a_placeholder_with_no_words_of_his_is_withdrawn_by_the_backfill(self):
        script = os.path.join(ROOT, 'scripts', 'backfill_typed_answers.py')
        spec = importlib.util.spec_from_file_location('backfill', script)
        backfill = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(backfill)
        log, _done = self.typed_dialog('Merge it now?')
        qs = self.server.Handler.questions
        card = qs.list('open')[0]
        with qs.store.connect() as con:  # stored before the fix (the 2026-12-15 incident's card)
            con.execute("UPDATE questions SET status = 'answered', answer = ?, answered_via = 'chat' WHERE id = ?",
                        (self.PLACEHOLDER, card['id']))
        with open(log, 'a') as f:  # the dialog's result, then the model went on: no message of his followed it
            f.write(json.dumps({'type': 'user', 'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'tu-t'}]}})
                    + '\n')
        self.next_turn(log)
        with mock.patch.object(backfill, 'load_cli', return_value=self.cli), \
                mock.patch.object(self.cli, 'session_log', return_value=log), contextlib.redirect_stdout(io.StringIO()):
            backfill.main([])
            self.assertEqual(qs.get(card['id'])['status'], 'answered')  # a dry run changes nothing
            backfill.main(['--apply'])
        q = qs.get(card['id'])
        self.assertEqual((q['status'], q['answer']), ('withdrawn', None))
        self.assertEqual(qs.list('answered'), [])

    def test_chat_buttons_reuse_the_card_a_tasks_ask_filed(self):
        os.environ['CLAUDE_CODE_SESSION_ID'] = 'sess-3'
        try:
            self.run_cli('ask', 'Ship it today?', '-o', 'Yes', '-o', 'No', '-k', 'release', '--no-see', 'a backend release')
        finally:
            os.environ.pop('CLAUDE_CODE_SESSION_ID', None)
        ev = {'session_id': 'sess-3', 'tool_use_id': 'tu-1', 'cwd': '/nonexistent', 'tool_name': 'AskUserQuestion',
              'hook_event_name': 'PreToolUse',
              'tool_input': {'questions': [{'question': 'Ship it today?', 'options': [{'label': 'Yes'}, {'label': 'No'}]}]}}
        self.run_cli('hook-ask', stdin=json.dumps(ev))
        self.assertEqual(len(self.server.Handler.questions.list('open')), 1)

    def test_the_hook_reads_a_text_result_and_never_fails(self):
        ev = {'session_id': 's', 'tool_input': {'questions': [{'question': 'Go?', 'options': [{'label': 'Yes'}]}]},
              'tool_response': 'Your questions have been answered: "Go?"="Yes". You can now continue.'}
        self.run_cli('hook-ask', stdin=json.dumps(ev))
        self.assertEqual(self.server.Handler.questions.list('answered')[0]['answer'], 'Yes')
        self.run_cli('hook-ask', stdin='not json')  # nothing raised


    def test_the_next_step_box_question_goes_to_the_page_and_a_click_answers_it(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        tasks = self.server.Handler.tasks
        t = tasks.create({'title': 'Discord watcher', 'status': 'doing'})
        tasks.link(t['id'], 'Claude Code:sb')
        ev = {'session_id': 'sb', 'tool_use_id': 'tu-9', 'cwd': '/nonexistent', 'tool_name': 'mcp__ccd_turn__wrap_up',
              'tool_input': {'recap': 'The checker works.', 'ask': 'Raise the daily limit to 16?',
                             'actions': [{'label': 'Raise to 16'}, {'label': 'Keep 8'}]}}
        self.run_cli('hook-ask', stdin=json.dumps(ev))
        self.run_cli('hook-ask', stdin=json.dumps(ev))  # a retried hook files nothing twice
        rows = self.server.Handler.questions.list('open')
        self.assertEqual(len(rows), 1)
        q = rows[0]
        self.assertEqual((q['question'], q['default_answer'], q['task_id'], q['kind'], q['session_id']),
                         ('Raise the daily limit to 16?', 'Raise to 16', t['id'], 'next-step', 'Claude Code:sb'))
        self.assertEqual([o['label'] for o in q['options']], ['Raise to 16', 'Keep 8'])
        self.assertIn('The checker works.', q['context'])
        self.assertIn(f"#{t['id']} Discord watcher", q['context'])  # tied (task 1776): his answer on the page resumes it
        self.run_cli('hook-prompt', stdin=json.dumps({'session_id': 'sb', 'prompt': 'keep 8', 'cwd': '/nonexistent'}))
        q = self.server.Handler.questions.get(q['id'])
        self.assertEqual((q['status'], q['answer'], q['answered_via']), ('answered', 'Keep 8', 'chat'))

    def test_a_draft_card_shown_in_the_box_brings_its_text_or_says_to_send_nothing(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        for answered, want in ((True, '\nSee you Tuesday.\n'), (False, 'send nothing')):
            sid = f'sd-{answered}'
            q = self.server.Handler.questions.create({'question': f'Mail {sid}?', 'options': ['Send', 'Skip'],
                                                      'draft': 'See you Monday.', 'session_id': f'Claude Code:{sid}'})
            self.run_cli('hook-ask', stdin=json.dumps({
                'session_id': sid, 'tool_use_id': 'tu-1', 'tool_name': 'mcp__ccd_turn__wrap_up',
                'tool_input': {'ask': q['question'], 'actions': [{'label': 'Send'}, {'label': 'Skip'}]}}))
            if answered:
                self.server.Handler.questions.answer(q['id'], {'answer': 'Send', 'draft': 'See you Tuesday.'})
            out = self.run_cli('hook-prompt', stdin=json.dumps({'session_id': sid, 'prompt': 'Send', 'cwd': '/nonexistent'}))
            self.assertIn(want, json.loads(out)['hookSpecificOutput']['additionalContext'])

    def test_a_draft_card_tapped_in_a_dialog_or_recorded_by_hand_says_to_send_nothing(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        q = self.server.Handler.questions.create({'question': 'Mail Anna?', 'options': ['Send', 'Skip'], 'draft': 'Hi',
                                                  'session_id': 'Claude Code:sq'})
        out = self.run_cli('hook-ask', stdin=json.dumps({
            'session_id': 'sq', 'tool_use_id': 'tu-1', 'cwd': '/nonexistent', 'tool_name': 'AskUserQuestion',
            'hook_event_name': 'PostToolUse', 'tool_response': {'answers': {'Mail Anna?': 'Send'}},
            'tool_input': {'questions': [{'question': 'Mail Anna?', 'options': [{'label': 'Send'}, {'label': 'Skip'}]}]}}))
        self.assertIn('send nothing', out)
        self.assertEqual(self.server.Handler.questions.get(q['id'])['status'], 'answered')
        self.run_cli('ask', 'Mail Bob?', '-o', 'Send', '--draft', '-', stdin='Hi')
        self.assertIn('send nothing', self.run_cli('answer', '2', 'Send'))

    def test_a_draft_card_still_needs_steps_for_other_work_by_hand(self):
        for question in ('Send it and pay the deposit?', 'Send it, then sign the agreement?'):
            with self.assertRaises(SystemExit) as no:
                self.run_cli('ask', question, '-o', 'Send', '--draft', '-', stdin='Hi')
            self.assertIn('by hand', str(no.exception))

    def test_a_box_answered_on_the_page_is_told_to_the_session(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        ev = {'session_id': 'sp', 'tool_use_id': 'tu-1', 'tool_name': 'mcp__ccd_turn__wrap_up',
              'tool_input': {'ask': 'Merge it?', 'actions': '[{"action": "merge"}, {"label": "Close it"}]'}}
        self.run_cli('hook-ask', stdin=json.dumps(ev))
        q = self.server.Handler.questions.list('open')[0]
        self.assertEqual([o['label'] for o in q['options']], ['Merge', 'Close it'])
        self.server.Handler.questions.answer(q['id'], {'answer': 'Close it', 'note': 'after the demo'})
        out = self.run_cli('hook-prompt', stdin=json.dumps({'session_id': 'sp', 'prompt': 'jak to jde?', 'cwd': '/nonexistent'}))
        ctx = json.loads(out)['hookSpecificOutput']['additionalContext']
        self.assertIn('Close it', ctx)
        self.assertIn('after the demo', ctx)
        self.assertTrue(self.server.Handler.questions.get(q['id'])['applied_at'])
        self.assertNotIn('next-step box', self.run_cli('hook-prompt', stdin=json.dumps({'session_id': 'sp', 'prompt': 'x', 'cwd': '/nonexistent'})))

    def test_a_typed_reply_or_a_second_box_never_leaves_a_question_behind(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        ev = {'session_id': 'st', 'tool_use_id': 'tu-1', 'tool_name': 'mcp__ccd_turn__wrap_up',
              'tool_response': 'Shown in the next-step box. Your closing message...',
              'tool_input': {'ask': 'Ship it?', 'actions': [{'label': 'Yes'}, {'label': 'No'}]}}
        self.run_cli('hook-ask', stdin=json.dumps(ev))
        self.run_cli('hook-ask', stdin=json.dumps({**ev, 'tool_use_id': 'tu-2', 'tool_input': {'ask': 'Ship it now?'}}))
        qs = {q['question']: q['status'] for q in self.server.Handler.questions.list('all')}
        self.assertEqual(qs, {'Ship it?': 'withdrawn', 'Ship it now?': 'open'})
        out = self.run_cli('hook-prompt', stdin=json.dumps({'session_id': 'st', 'prompt': 'jo, ale az v pondeli', 'cwd': '/nonexistent'}))
        ctx = json.loads(out)['hookSpecificOutput']['additionalContext']
        self.assertIn('still open', ctx)
        self.assertIn('--chat', ctx)

    def test_a_box_the_app_dropped_is_not_filed(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        self.run_cli('hook-ask', stdin=json.dumps({
            'session_id': 'sd', 'tool_use_id': 'tu-1', 'tool_name': 'mcp__ccd_turn__wrap_up',
            'tool_response': 'The commit action is no longer available, so the question was dropped.',
            'tool_input': {'ask': 'Commit?', 'actions': [{'action': 'commit'}]}}))
        self.assertEqual(self.server.Handler.questions.list('all'), [])

    def test_a_box_without_a_question_or_after_tasks_ask_files_nothing(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        base = {'session_id': 'sn', 'tool_use_id': 'tu-1', 'tool_name': 'mcp__ccd_turn__wrap_up'}
        self.run_cli('hook-ask', stdin=json.dumps({**base, 'tool_input': {'recap': 'Done.'}}))
        path = os.path.join(os.environ['HOME'], 't.jsonl')
        with open(path, 'w') as f:
            f.write(json.dumps({'type': 'user', 'message': {'content': 'zvedni limit?'}}) + '\n')
            f.write(json.dumps({'type': 'assistant', 'message': {'content': [
                {'type': 'tool_use', 'input': {'command': 'tasks ask "Limit?" -o 16 -o 8'}}]}}) + '\n')
        self.run_cli('hook-ask', stdin=json.dumps({**base, 'transcript_path': path,
                                                   'tool_input': {'ask': 'Limit?', 'actions': [{'label': '16'}]}}))
        self.assertEqual(self.server.Handler.questions.list('all'), [])
        os.environ['TASKS_HOOKS'] = '0'  # an automation's box is never filed
        self.run_cli('hook-ask', stdin=json.dumps({**base, 'tool_use_id': 'tu-2', 'tool_input': {'ask': 'Go?'}}))
        os.environ['TASKS_HOOKS'] = '1'
        self.assertEqual(self.server.Handler.questions.list('all'), [])

    def _turn(self, *tool_uses, notify=False):
        path = os.path.join(os.environ['HOME'], f'turn-{time.time()}.jsonl')
        with open(path, 'w') as f:
            f.write(json.dumps({'type': 'user', 'message': {'content': 'udelej to'}}) + '\n')
            for name, inp in tool_uses:
                if notify:  # a background agent finished mid-turn: not his message
                    f.write(json.dumps({'type': 'user', 'message': {'content': '<task-notification>done</task-notification>'}}) + '\n')
                f.write(json.dumps({'type': 'assistant', 'message': {'content': [
                    {'type': 'tool_use', 'name': name, 'input': inp}]}}) + '\n')
        return path

    def test_an_answer_given_mid_turn_is_carried_out_when_that_turn_ends(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        qs, sid = self.server.Handler.questions, 'Claude Code:busy'
        q = qs.create({'question': 'Monthly or yearly?', 'options': ['Monthly', 'Yearly'], 'session_id': sid, 'blocking': True})
        ev = json.dumps({'session_id': 'busy', 'last_assistant_message': 'Still building.',
                         'transcript_path': self._turn(('Bash', {'command': 'ls'}))})
        self.assertEqual(self.run_cli('hook-stop', stdin=ev), '')  # not answered yet
        qs.answer(q['id'], {'answer': 'Yearly'})
        self.assertEqual(self.run_cli('hook-stop', stdin=ev), '')  # he can still undo it
        with unittest.mock.patch.object(self.cli, 'UNDO', 0):
            out = json.loads(self.run_cli('hook-stop', stdin=ev))
            self.assertEqual(out['decision'], 'block')
            self.assertIn('?1 answered: Yearly', out['reason'])
            self.assertEqual(qs.get(q['id'])['taken_by'], 'Claude Code:busy (chat)')  # no second chat takes it
            self.assertEqual(self.run_cli('hook-stop', stdin=ev), '')  # once

    def test_an_answer_won_while_the_hub_was_slow_is_not_lost(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        qs = self.server.Handler.questions
        ev = json.dumps({'session_id': 'busy', 'last_assistant_message': 'Still building.',
                         'transcript_path': self._turn(('Bash', {'command': 'ls'}))})
        real = self.cli.quick
        for away in (False, True):  # only the claim's reply is lost, or the hub stays away after it
            with self.subTest(away=away), unittest.mock.patch.object(self.cli, 'UNDO', 0):
                q = qs.create({'question': f'Monthly or yearly? {away}', 'options': ['Monthly', 'Yearly'],
                               'session_id': 'Claude Code:busy', 'blocking': True})
                qs.answer(q['id'], {'answer': 'Yearly'})

                def slow(path, *a, qid=q['id'], away=away, **kw):
                    got = real(path, *a, **kw)
                    if path.endswith('/claim') or (away and path == f'/api/questions/{qid}'):
                        raise TimeoutError('timed out')
                    return got
                with unittest.mock.patch.object(self.cli, 'quick', slow):
                    out = self.run_cli('hook-stop', stdin=ev)
                if away:
                    self.assertEqual(out, '')
                    out = self.run_cli('hook-stop', stdin=ev)  # the next stop hands it in
                self.assertIn(f"?{q['id']} answered: Yearly", json.loads(out)['reason'])

    def test_the_agents_own_run_may_put_its_task_off_but_only_to_a_time(self):
        tasks = self.server.Handler.tasks
        t = tasks.create({'title': 'Check the night run', 'status': 'doing', 'tags': ['claude']})
        tasks.comment(t['id'], '🤖 Picked up by the agent on x (session abc-123, task-agent).', author='task-agent')
        with self.assertRaises(SystemExit):
            self.run_cli('handoff', str(t['id']), 'again')  # it would start itself again at once, for ever
        with unittest.mock.patch.dict(os.environ, CLAUDE_CODE_SESSION_ID='other-1'), self.assertRaises(SystemExit):
            self.run_cli('handoff', str(t['id']), 'mine now', '--at', '2999-01-02T06:00')
        self.assertIn('after 2999-01-02 06:00', self.run_cli('handoff', str(t['id']), 'read it', '--at', '2999-01-02T06:00'))
        self.assertEqual(tasks.get(t['id'])['tags'], ['claude'])

    def test_a_warning_reply_lands_the_plane_in_a_task(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        tasks = self.server.Handler.tasks
        t = tasks.create({'title': 'Rename the questions page', 'status': 'doing'})
        tasks.link(t['id'], 'Claude Code:sw')
        ev = {'session_id': 'sw', 'last_assistant_message': '⚠️ The rename is not done yet.',
              'transcript_path': self._turn(('Bash', {'command': 'git push'}))}
        out = json.loads(self.run_cli('hook-stop', stdin=json.dumps(ev)))
        self.assertEqual(out['decision'], 'block')
        self.assertIn('tasks handoff ID', out['reason'])
        self.assertIn(f"#{t['id']} (doing) Rename the questions page", out['reason'])
        ok = {**ev, 'transcript_path': self._turn(('Bash', {'command': f'tasks note {t["id"]} "queued on devbox"'}),
                                                  ('Bash', {'command': 'ls'}), notify=True)}
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps(ok)), '')
        took = {**ev, 'transcript_path': self._turn(('Bash', {'command': f'tasks doing {t["id"]}'}))}
        self.assertIn('tasks handoff', self.run_cli('hook-stop', stdin=json.dumps(took)))  # taking it says nothing left
        chat = {**ev, 'session_id': 'nothing-linked'}
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps(chat)), '')  # a chat, not work
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps({**ev, 'stop_hook_active': True})), '')  # never twice

    def test_his_merge_step_takes_a_note(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        tasks = self.server.Handler.tasks
        t = tasks.create({'title': 'Login fix', 'status': 'doing',
                          'body': '## Steps\n1. 🤖 Fix it\n2. 👤 Merge the change\n3. 👤 Decide the price, then merge'})
        tasks.link(t['id'], 'Claude Code:smerge')
        note = ('Bash', {'command': f'tasks note {t["id"]} "Ready"'})
        ev = json.dumps({'session_id': 'smerge', 'last_assistant_message': '⚠️ Ready, waiting on your OK to merge.',
                         'transcript_path': self._turn(note)})
        tasks.update(t['id'], {'step': 2})
        self.assertEqual(self.run_cli('hook-stop', stdin=ev), '')
        tasks.update(t['id'], {'step': 3})
        self.assertIn('tasks ask', json.loads(self.run_cli('hook-stop', stdin=ev))['reason'])

    def test_a_step_that_is_only_his_merge(self):
        for step in ('Merge the change', 'Owner merges the PR', 'Owner: merge', 'Press the green Merge button'):
            self.assertTrue(self.cli.merge_step(step), step)
        for step in ('Decide the price, then merge', 'Test it and merge', 'Look at the new page', 'Approve the merge'):
            self.assertFalse(self.cli.merge_step(step), step)

    def test_an_answer_from_the_page_survives_a_later_failure(self):
        # Two questions in one dialog: the first claimed from the page, the second's write times out.
        os.environ['HOME'] = tempfile.mkdtemp()
        path = os.path.join(self.cli.typed_dir(), 'two.call.typed')
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump({'session_id': 'two', 'typed_only': ['A?', 'B?'], 'typed_since': time.time()}, f)

        def half(ev, so_far, **kw):
            so_far[2].append('He answered A on the page')
            raise TimeoutError('slow hub')
        with mock.patch.object(self.cli, 'settle_answers', half):
            self.assertEqual(self.cli.settle_typed('two'), ['He answered A on the page'])

    def test_a_slow_vault_stays_in_the_hooks_time(self):
        with mock.patch.object(self.cli.subprocess, 'run') as run, mock.patch.dict(os.environ):
            os.environ.pop('TASKS_TOKEN', None)
            run.return_value.stdout = 'x'
            with self.cli.hook_clock():
                self.cli.token(fresh=True)
        self.assertLessEqual(run.call_args.kwargs['timeout'], self.cli.HOOK_LIMIT_S)

    def test_left_over_dialogs_never_eat_the_hooks_time(self):
        # A hook killed at 10 s prints nothing. Five dialogs left by ended sessions, and a hub that hangs.
        home = tempfile.mkdtemp()
        kept = os.path.join(home, '.cache', 'tasks-hook')
        os.makedirs(kept)
        old = time.time() - 7200
        for i in range(5):
            path = os.path.join(kept, f'gone{i}.call.typed')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump({'session_id': f'gone{i}', 'tool_use_id': 'call', 'typed_only': ['Q?'], 'typed_since': old,
                           'tool_input': {'questions': [{'question': 'Q?'}]},
                           'tool_response': {'answers': {'Q?': self.cli.CHAT_PLACEHOLDER}}}, f)
            os.utime(path, (old, old))
        with socket.socket() as hub:  # takes the connection, never answers
            hub.bind(('127.0.0.1', 0))
            hub.listen(50)
            env = {**os.environ, 'HOME': home, 'TASKS_URL': f'http://127.0.0.1:{hub.getsockname()[1]}', 'TASKS_NAMES': '0'}
            ev = json.dumps({'session_id': 'mine', 'prompt': 'hello', 'last_assistant_message': '⚠️ Not finished.'})
            start = time.monotonic()
            cli = os.path.join(ROOT, 'client', 'tasks')
            hooks = [subprocess.Popen([sys.executable, cli, h], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, env=env, text=True) for h in ('hook-prompt', 'hook-stop')]
            for p in hooks:
                p.stdin.write(ev)
                p.stdin.close()
            for p in hooks:
                self.assertEqual(p.wait(timeout=20), 0)
            self.assertLess(time.monotonic() - start, 9.5)
        self.assertEqual(len([n for n in os.listdir(kept) if '.typed' in n]), 5)  # kept for the next hook

    def test_a_warning_that_waits_on_his_ok_needs_a_card(self):
        # 2026-12-15: "⚠️ … waiting on your OK" ended with only a note, so the OK never reached Decisions
        os.environ['HOME'] = tempfile.mkdtemp()
        tasks = self.server.Handler.tasks
        t = tasks.create({'title': 'Paywall motion', 'status': 'doing',
                          'body': '## Steps\n1. 🤖 Build it\n2. 👤 Owner approves the look'})
        tasks.link(t['id'], 'Claude Code:sok')
        note = ('Bash', {'command': f'tasks note {t["id"]} "Video sent"'})
        ev = {'session_id': 'sok', 'last_assistant_message': '⚠️ Video sent; still waiting on your OK of the look.',
              'transcript_path': self._turn(note)}
        out = json.loads(self.run_cli('hook-stop', stdin=json.dumps(ev)))
        self.assertIn('tasks ask', out['reason'])
        self.assertNotIn('tasks handoff ID', out['reason'])
        self.server.Handler.questions.create({'question': '⚠️ Video sent', 'kind': 'ending', 'task_id': t['id'],
                                              'session_id': 'Claude Code:sok'}, 'agent')  # its ending card: no question
        self.assertIn('tasks ask', json.loads(self.run_cli('hook-stop', stdin=json.dumps(ev)))['reason'])
        cz = {**ev, 'last_assistant_message': '⚠️ Video je venku, čeká na tvé schválení.'}
        self.assertIn('tasks ask', json.loads(self.run_cli('hook-stop', stdin=json.dumps(cz)))['reason'])
        for said in ('⚠️ Tests are not done; waiting on your OK of the copy.', '⚠️ Not live: needs your sign-off.',
                     '⚠️ Awaiting your approval.', '⚠️ All merged. Waiting on your approval of the look.',
                     '⚠️ Waiting on you.', '⚠️ Čekám na tvoje OK.'):
            self.assertIn('tasks ask', json.loads(self.run_cli('hook-stop', stdin=json.dumps(
                {**ev, 'last_assistant_message': said})))['reason'], said)
        # the reply hides it, the note says it
        in_note = {**ev, 'last_assistant_message': '⚠️ Not finished.', 'transcript_path': self._turn(
            ('Bash', {'command': f'tasks note {t["id"]} "Left: waiting on his look OK"'}))}
        self.assertIn('tasks ask', json.loads(self.run_cli('hook-stop', stdin=json.dumps(in_note)))['reason'])
        # his Merge click: `tasks ask` refuses it as a card, so a note is enough (2026-12-22: it went round in a loop)
        merge = '⚠️ Green, waiting on your OK to merge.'
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps({**ev, 'last_assistant_message': merge})), '')
        ready = '❓ It is ready. Open [the change](https://x.example/pull/1?a=b), press the green Merge button.'
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps({**ev, 'last_assistant_message': ready})), '')
        no_note = {**ev, 'last_assistant_message': ready, 'transcript_path': self._turn(('Bash', {'command': 'ls'}))}
        self.assertIn('tasks note ID', json.loads(self.run_cli('hook-stop', stdin=json.dumps(no_note)))['reason'])
        for said in ('⚠️ Still waiting on you: https://github.com/a/b/pull/3, press the Merge button.',
                     '⚠️ It still waits on you.\nPress Merge: https://github.com/a/b/pull/3',
                     '⚠️ Still waiting on you: [PR 12](https://github.com/a/b/pull/12), press Merge.',
                     '⚠️ Still waiting on you: press the green **Merge** button.',
                     '⚠️ Čeká na tebe: klikni na Merge.'):
            self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps({**ev, 'last_assistant_message': said})), '', said)
        # a decision that only mentions the merge is a decision
        for said in ('⚠️ I need your decision on the price before I merge it.',
                     '⚠️ Waiting on your approval of the 500 Kč spend, then I merge.',
                     '⚠️ Needs your OK on the new look; the merge waits for it.',
                     '⚠️ Waiting on your answer about the merged customer list.',
                     '⚠️ Waiting on your OK to merge and to spend 500 Kč on ads.',
                     '⚠️ Waiting on your OK to merge, and on the price.',
                     '❓ Tell me which price you want, 490 or 590. Then press Merge.',
                     '❓ Say if the new look is fine, then press Merge.',
                     '❓ Is the 500 Kč spend OK before you press Merge?'):
            self.assertIn('tasks ask', json.loads(self.run_cli('hook-stop', stdin=json.dumps(
                {**ev, 'last_assistant_message': said})))['reason'], said)
        both = ready + ' Is 290 Kč a year fine?'
        self.assertIn('tasks ask', json.loads(self.run_cli('hook-stop', stdin=json.dumps(
            {**ev, 'last_assistant_message': both})))['reason'])
        # work left that is not his: a note is enough, as before
        build = {**ev, 'last_assistant_message': '⚠️ The build still runs on devbox.'}
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps(build)), '')
        none = {**ev, 'last_assistant_message': '⚠️ Helpers still run; until then nothing needs you to act.'}
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps(none)), '')
        quoted = {**ev, 'last_assistant_message': '⚠️ The card now reads "waiting on your OK" for builds.'}
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps(quoted)), '')
        # asked this turn: passes
        asked = {**ev, 'transcript_path': self._turn(note, ('Bash', {'command': 'tasks ask "Look right?" -o Yes -o No'}))}
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps(asked)), '')
        # standing on his step with no card: refused even without the words
        tasks.update(t['id'], {'step': 2})
        self.assertIn('tasks ask', json.loads(self.run_cli('hook-stop', stdin=json.dumps(build)))['reason'])
        # a card already open on the task: nothing filed twice
        self.server.Handler.questions.create({'question': 'Does the motion look right?', 'task_id': t['id']}, 'agent')
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps(ev)), '')
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps(build)), '')

    PLAN = ('✅ You can do this cleanly.\n\n**Setup (about 20 minutes, in this order):**\n\n'
            '1. 📱 **Reset the spare phone** (Android is easier).\n'
            '2. 📶 **Turn Wi-Fi off and use mobile data only**.\n'
            '3. ✉️ **Make a new email at proton.me** on that phone.\n'
            '4. 📌 **Sign up for Pinterest with that email only.**\n\n'
            '👉 **Next step:** reset the spare phone now.')

    def test_hands_plan_counts_orders_not_reports(self):
        self.assertEqual(self.cli.hands_plan(self.PLAN), 4)
        self.assertEqual(self.cli.hands_plan('1. Otevři porkbun.com\n2. Klikni na Email\n3. Přidej `x`\n- Pošli mi kód'), 3)
        done = '✅ Live.\n\n- **Fixed** the card\n- Added a test\n- The hub restarted\n\n👉 Next step: reload Decisions'
        self.assertLessEqual(self.cli.hands_plan(done), 1)  # what the agent did, then one next step: not a plan
        self.assertEqual(self.cli.hands_plan('```\n1. run this\n2. run that\n3. run more\n```'), 0)  # a quoted example

    def test_a_plan_for_him_becomes_a_task_and_a_card(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        ev = {'session_id': 'idea', 'last_assistant_message': self.PLAN,
              'transcript_path': self._turn(('Bash', {'command': 'ls'}))}
        out = json.loads(self.run_cli('hook-stop', stdin=json.dumps(ev)))
        self.assertEqual(out['decision'], 'block')
        self.assertIn('tasks add', out['reason'])
        self.assertIn('--step', out['reason'])
        filed = {**ev, 'transcript_path': self._turn(('Bash', {'command': 'tasks add "Pinterest: 10 pins" --doing -b -'}))}
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps(filed)), '')
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps({**ev, 'stop_hook_active': True})), '')  # never twice
        t = self.server.Handler.tasks.create({'title': 'Pinterest test account', 'status': 'doing'})
        self.server.Handler.tasks.link(t['id'], 'Claude Code:idea')
        self.assertNotIn('tasks add', self.run_cli('hook-stop', stdin=json.dumps(ev)))  # already in a task

    def test_a_question_reply_must_be_on_the_page(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        t = self.server.Handler.tasks.create({'title': 'Discord watcher', 'status': 'doing'})
        self.server.Handler.tasks.link(t['id'], 'Claude Code:sq')
        ev = {'session_id': 'sq', 'last_assistant_message': '❓ Mám zvednout limit na 16?',
              'transcript_path': self._turn(('Bash', {'command': 'ls'}))}
        out = json.loads(self.run_cli('hook-stop', stdin=json.dumps(ev)))
        self.assertIn('tasks ask', out['reason'])
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps(
            {**ev, 'transcript_path': self._turn(('Bash', {'command': 'tasks ask "Limit?" -o 16 -o 8'}))})), '')
        box = {'session_id': 'sq', 'tool_use_id': 'tu-1', 'tool_name': 'mcp__ccd_turn__wrap_up',
               'tool_response': 'Shown in the next-step box.', 'tool_input': {'ask': 'Limit?', 'actions': [{'label': '16'}]}}
        self.run_cli('hook-ask', stdin=json.dumps(box))  # filed: the .box file says so
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps(ev)), '')
        lone = {**ev, 'session_id': 'no-task'}  # no task in hand: still filed, or it is a bare card (2026-11-22)
        self.assertIn('tasks ask', json.loads(self.run_cli('hook-stop', stdin=json.dumps(lone)))['reason'])

    def test_the_hub_serves_the_cli(self):
        code, body = self.call('/cli/tasks')
        self.assertEqual(code, 200)
        with open(os.path.join(ROOT, 'client', 'tasks'), 'rb') as f:
            self.assertEqual(body, f.read())
        self.assertEqual(self.call('/cli/settings.py')[0], 200)
        self.assertEqual(self.call('/cli/config.example.json')[0], 200)

    def test_an_open_question_never_makes_the_session_wait(self):
        # task 1884: a background `tasks wait` re-woke its session at every shell timeout; the dispatcher resumes it instead
        os.environ['HOME'] = tempfile.mkdtemp()
        os.environ['CLAUDE_CODE_SESSION_ID'] = 'sx'
        out = self.run_cli('ask', 'Limit 16?', '-o', '16', '-o', '8')
        del os.environ['CLAUDE_CODE_SESSION_ID']
        self.assertIn("Don't run `tasks wait`", out)
        ev = {'session_id': 'sx', 'last_assistant_message': 'Hotovo, ptám se na stránce.'}
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps(ev)), '')

    def test_a_resumed_run_sees_its_own_answer_as_its_to_do(self):
        self.run_cli('ask', 'Ship it?', '-o', 'Yes', '-o', 'No', '--see', 'http://budget')
        self.server.Handler.questions.answer(1, {'answer': 'No'})
        self.server.Handler.questions.claim(1, 'answer-dispatcher')
        os.environ['BEACON_QID'] = '1'
        try:
            out = self.run_cli('wait', '1', '--timeout', '5')
        finally:
            del os.environ['BEACON_QID']
        self.assertIn('do it now', out)
        self.assertNotIn('do not repeat', out)

    def test_his_next_prompt_hands_in_answers_to_its_own_questions(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        os.environ['CLAUDE_CODE_SESSION_ID'] = 'so'
        self.run_cli('ask', 'Limit 16?', '-o', '16', '-o', '8')
        self.run_cli('ask', 'Rename it?', '-o', 'Yes', '-o', 'No')
        del os.environ['CLAUDE_CODE_SESSION_ID']
        qs = self.server.Handler.questions
        qs.answer(1, {'answer': '8'})
        qs.answer(2, {'answer': 'No'})
        qs.claim(2, 'answer-dispatcher')  # a fork already carried this one out
        ev = {'session_id': 'so', 'prompt': 'continue', 'cwd': '/nonexistent'}
        ctx = json.loads(self.run_cli('hook-prompt', stdin=json.dumps(ev)))['hookSpecificOutput']['additionalContext']
        self.assertIn('?1 answered: 8', ctx)
        self.assertIn('already carried it out in another run', ctx)
        self.assertEqual(qs.get(1)['taken_by'], 'Claude Code:so (chat)')
        again = self.run_cli('hook-prompt', stdin=json.dumps(ev))
        self.assertNotIn('?1 answered', again)  # told once
        self.assertNotIn('another run', again)

    def test_a_yes_no_box_on_another_question_is_its_own_question(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        os.environ['CLAUDE_CODE_SESSION_ID'] = 'syn'
        self.run_cli('ask', 'Rename the helper to fold?', '-o', 'Yes', '-o', 'No')
        del os.environ['CLAUDE_CODE_SESSION_ID']
        box = {'session_id': 'syn', 'tool_use_id': 'tu-7', 'tool_name': 'mcp__ccd_turn__wrap_up', 'cwd': '/nonexistent',
               'tool_response': 'Shown in the next-step box.',
               'tool_input': {'ask': 'Deploy to production?', 'recap': 'r', 'actions': [{'label': 'Yes'}, {'label': 'No'}]}}
        self.run_cli('hook-ask', stdin=json.dumps(box))
        qs = self.server.Handler.questions
        self.assertEqual(sorted(q['question'] for q in qs.list('open')), ['Deploy to production?', 'Rename the helper to fold?'])
        self.run_cli('hook-prompt', stdin=json.dumps({'session_id': 'syn', 'prompt': 'Yes', 'cwd': '/nonexistent'}))
        self.assertEqual(qs.get(1)['status'], 'open')  # his Yes was for the deploy, never the rename

    def test_an_answer_won_by_a_hook_that_died_is_handed_in_next_time(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        os.environ['CLAUDE_CODE_SESSION_ID'] = 'sd'
        self.run_cli('ask', 'Limit 16?', '-o', '16', '-o', '8')
        del os.environ['CLAUDE_CODE_SESSION_ID']
        qs = self.server.Handler.questions
        qs.answer(1, {'answer': '8'})
        qs.claim(1, 'Claude Code:sd (chat)')  # the claim landed, its reply never did
        ev = {'session_id': 'sd', 'prompt': 'continue', 'cwd': '/nonexistent'}
        ctx = json.loads(self.run_cli('hook-prompt', stdin=json.dumps(ev)))['hookSpecificOutput']['additionalContext']
        self.assertIn('?1 answered: 8', ctx)
        self.assertNotIn('?1 answered', self.run_cli('hook-prompt', stdin=json.dumps(ev)))  # once

    def test_a_done_reply_is_not_held_by_the_hubs_holder_task(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        os.environ['CLAUDE_CODE_SESSION_ID'] = 'sh'
        self.run_cli('ask', 'Call the helper fold or norm?', '-o', 'fold', '-o', 'norm', '-k', 'naming')
        del os.environ['CLAUDE_CODE_SESSION_ID']
        q = self.server.Handler.questions.get(1)
        self.assertIn('decision', self.server.Handler.tasks.get(q['task_id'])['tags'])
        ev = {'session_id': 'sh', 'last_assistant_message': '✅ Renamed.', 'cwd': '/nonexistent'}
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps(ev)), '')  # no "close or drop it": that withdraws his card

    def test_his_prompt_leaves_other_work_to_the_dispatcher(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        tasks = self.server.Handler.tasks
        t = tasks.create({'title': 'Clean up repos', 'project': 'web', 'status': 'doing'})
        tasks.link(t['id'], 'Claude Code:sw')
        s, q = self.call('/api/questions', {'question': 'Archive the old budget repo?', 'options': ['Yes', 'No'],
                                            'kind': 'cleanup', 'project': 'budget', 'project_asked': True,
                                            'task_id': t['id'], 'session_id': 'Claude Code:sw', 'blocking': True},
                         {'Authorization': 'Bearer tok'})
        self.server.Handler.questions.answer(q['id'], {'answer': 'No'})
        self.run_cli('hook-prompt', stdin=json.dumps({'session_id': 'sw', 'prompt': 'continue', 'cwd': '/nonexistent'}))
        self.assertIsNone(self.server.Handler.questions.get(q['id'])['applied_at'])  # a fresh run in budget takes it

    def test_a_session_on_a_machine_outside_beacon_stays_out(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        self.cli.socket_host = lambda: 'laptop'  # config.example.json: the laptop is manual
        ev = {'session_id': 'sm', 'prompt': 'try this', 'cwd': '/nonexistent'}
        ctx = json.loads(self.run_cli('hook-prompt', stdin=json.dumps(ev)))['hookSpecificOutput']['additionalContext']
        self.assertIn('outside Beacon', ctx)
        self.assertEqual(self.run_cli('hook-prompt', stdin=json.dumps(ev)), '')  # told once
        stop = {'session_id': 'sm', 'last_assistant_message': '❓ Which one do you want?', 'cwd': '/nonexistent'}
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps(stop)), '')  # no block, no card
        box = {'session_id': 'sm', 'tool_use_id': 'tu-1', 'tool_name': 'mcp__ccd_turn__wrap_up', 'cwd': '/nonexistent',
               'tool_input': {'ask': 'Grid or list?', 'recap': 'r', 'actions': [{'label': 'Grid'}, {'label': 'List'}]}}
        self.run_cli('hook-ask', stdin=json.dumps(box))
        self.assertEqual(self.server.Handler.questions.list('all'), [])
        os.environ['CLAUDE_CODE_SESSION_ID'] = 'sm'
        self.addCleanup(os.environ.pop, 'CLAUDE_CODE_SESSION_ID', None)
        with self.assertRaises(SystemExit) as e:
            self.run_cli('ask', 'Grid or list?', '-o', 'Grid', '-o', 'List')
        self.assertIn('outside Beacon', str(e.exception.code))

    def test_wait_never_repeats_an_answer_already_carried_out(self):
        self.run_cli('ask', 'Ship it?', '-o', 'Yes', '-o', 'No', '--see', 'http://budget')
        self.run_cli('answer', '1', 'No', '--chat')  # he clicked the button in the chat: taken there
        out = self.run_cli('wait', '1', '--timeout', '5')
        self.assertIn('Already carried out in this chat', out)
        self.assertNotIn('change course', out)

    def test_a_box_he_answered_on_the_page_is_replaced(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        os.environ['CLAUDE_CODE_SESSION_ID'] = 'sz'
        self.run_cli('ask', 'Smarter brake?', '-o', 'Yes', '-o', 'No')
        del os.environ['CLAUDE_CODE_SESSION_ID']
        path = os.path.join(os.environ['HOME'], 't.jsonl')
        box_at = datetime.datetime.utcfromtimestamp(time.time() - 60).isoformat() + 'Z'
        with open(path, 'w') as f:
            f.write(json.dumps({'type': 'assistant', 'timestamp': box_at, 'message': {'content': [
                {'type': 'tool_use', 'name': 'mcp__ccd_turn__wrap_up', 'input': {'recap': 'r', 'ask': 'Udělat brzdu chytřejší?', 'actions': [{'label': 'Yes'}, {'label': 'No'}]}}]}}) + '\n')
        ev = {'session_id': 'sz', 'last_assistant_message': 'Brzda běží.', 'transcript_path': path}
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps(ev)), '')  # not answered yet: the box is right
        self.cli._write_box('sz', 1, ['Yes', 'No'])  # the box showed that very question
        self.server.Handler.questions.answer(1, {'answer': 'Yes'})  # on the page
        fresh = json.loads(self.run_cli('hook-stop', stdin=json.dumps(ev)))['reason']
        self.assertNotIn('answered: Yes', fresh)  # seconds old: his undo on the page still works
        self.assertEqual(self.server.Handler.questions.reopen(1)['status'], 'open')
        self.server.Handler.questions.answer(1, {'answer': 'Yes'})
        self.cli.UNDO_GRACE = 0
        reason = json.loads(self.run_cli('hook-stop', stdin=json.dumps(ev)))['reason']
        self.assertIn('wrap_up', reason)
        # naming the answer makes the session act on it, so it is this chat's now: the dispatcher never runs it too
        self.assertIn('?1 answered: Yes', reason)
        q = self.server.Handler.questions.get(1)
        self.assertEqual(q['taken_by'], 'Claude Code:sz (chat)')
        self.assertFalse(self.server.Handler.questions.claim(1, 'answer-dispatcher')[0])
        again = json.loads(self.run_cli('hook-stop', stdin=json.dumps(ev)))['reason']  # still the old box: handed in once
        self.assertNotIn('answered: Yes', again)
        self.assertIn('do not start carrying it out', again)
        prompt = {'session_id': 'sz', 'prompt': 'ok', 'cwd': '/nonexistent'}
        told_again = self.run_cli('hook-prompt', stdin=json.dumps(prompt))  # neither as its own answer nor as the box's
        self.assertNotIn('?1', told_again)
        with open(path, 'a') as f:  # the session replaced the box
            f.write(json.dumps({'type': 'assistant', 'timestamp': datetime.datetime.utcnow().isoformat() + 'Z', 'message': {'content': [
                {'type': 'tool_use', 'name': 'mcp__ccd_turn__wrap_up', 'input': {'recap': 'Brzda běží.'}}]}}) + '\n')
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps(ev)), '')

    def test_a_box_answer_the_dispatcher_took_is_not_handed_to_the_chat_again(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        os.environ['CLAUDE_CODE_SESSION_ID'] = 'sy'
        self.run_cli('ask', 'Smarter brake?', '-o', 'Yes', '-o', 'No')
        del os.environ['CLAUDE_CODE_SESSION_ID']
        path = os.path.join(os.environ['HOME'], 't.jsonl')
        box_at = datetime.datetime.utcfromtimestamp(time.time() - 60).isoformat() + 'Z'
        with open(path, 'w') as f:
            f.write(json.dumps({'type': 'assistant', 'timestamp': box_at, 'message': {'content': [
                {'type': 'tool_use', 'name': 'mcp__ccd_turn__wrap_up',
                 'input': {'recap': 'r', 'ask': 'Smarter brake?', 'actions': [{'label': 'Yes'}, {'label': 'No'}]}}]}}) + '\n')
        qs = self.server.Handler.questions
        qs.answer(1, {'answer': 'Yes'})
        self.assertTrue(qs.claim(1, 'answer-dispatcher')[0])
        self.cli.UNDO_GRACE = 0
        ev = {'session_id': 'sy', 'last_assistant_message': 'Brzda běží.', 'transcript_path': path}
        reason = json.loads(self.run_cli('hook-stop', stdin=json.dumps(ev)))['reason']
        self.assertIn('already carried it out in another run', reason)
        self.assertIn('wrap_up', reason)
        self.assertEqual(qs.get(1)['taken_by'], 'answer-dispatcher')

    def test_an_open_question_is_shown_in_the_box_and_never_filed_twice(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        os.environ['CLAUDE_CODE_SESSION_ID'] = 'sq'
        self.run_cli('ask', 'Finish labeling or stop at what is done?', '-o', 'Finish it', '-o', 'Stop at what is done')
        del os.environ['CLAUDE_CODE_SESSION_ID']
        self.server.Handler.questions.get(1)  # exists
        path = os.path.join(os.environ['HOME'], 't.jsonl')
        with open(path, 'w') as f:  # the turn ended with a box that has no question
            f.write(json.dumps({'type': 'assistant', 'timestamp': datetime.datetime.utcnow().isoformat() + 'Z', 'message': {'content': [
                {'type': 'tool_use', 'name': 'mcp__ccd_turn__wrap_up', 'input': {'recap': 'Brzda běží.'}}]}}) + '\n')
        ev = {'session_id': 'sq', 'last_assistant_message': '⚠️ Buildy čekají.', 'transcript_path': path}
        reason = json.loads(self.run_cli('hook-stop', stdin=json.dumps(ev)))['reason']
        self.assertIn('?1', reason)
        self.assertIn('Finish labeling or stop at what is done?', reason)
        box = {'session_id': 'sq', 'tool_use_id': 'tu-5', 'tool_name': 'mcp__ccd_turn__wrap_up',
               'tool_response': 'Shown in the next-step box.',
               'tool_input': {'ask': 'Dodělat označování, nebo skončit?', 'recap': 'r',
                              'actions': [{'label': 'Stop at what is done'}, {'label': 'Finish it'}]}}
        self.run_cli('hook-ask', stdin=json.dumps(box))  # same buttons: the same question, not a new one
        self.assertEqual(len(self.server.Handler.questions.list('all')), 1)
        with open(path, 'a') as f:
            f.write(json.dumps({'type': 'assistant', 'timestamp': datetime.datetime.utcnow().isoformat() + 'Z', 'message': {'content': [
                {'type': 'tool_use', 'name': 'mcp__ccd_turn__wrap_up', 'input': box['tool_input']}]}}) + '\n')
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps(ev)), '')  # shown now
        self.run_cli('hook-prompt', stdin=json.dumps({'session_id': 'sq', 'prompt': 'Stop at what is done', 'cwd': '/nonexistent'}))
        q = self.server.Handler.questions.get(1)
        self.assertEqual((q['status'], q['answer'], q['answered_via']), ('answered', 'Stop at what is done', 'chat'))

    def test_handoff_keeps_his_go_ahead_but_not_for_an_agents_idea(self):
        tasks = self.server.Handler.tasks
        his = tasks.create({'title': 'His ask', 'status': 'doing'})
        idea = tasks.create({'title': 'Agent idea', 'status': 'doing', 'tags': ['auto']})
        self.assertIn('picks it up', self.run_cli('handoff', str(his['id']), 'run the eval'))
        self.assertIn('waits for his OK', self.run_cli('handoff', str(idea['id']), 'try it'))
        his, idea = tasks.get(his['id']), tasks.get(idea['id'])
        self.assertEqual((his['status'], his['tags']), ('todo', ['claude']))
        self.assertEqual((idea['status'], idea['tags']), ('todo', ['auto']))
        self.assertIn('run the eval', his['comments'][-1]['text'])
        parked = tasks.create({'title': 'Not now', 'status': 'doing', 'tags': ['parked']})
        self.assertIn('stays parked', self.run_cli('handoff', str(parked['id']), 'later'))
        self.assertEqual(tasks.get(parked['id'])['tags'], ['parked'])
        running = tasks.create({'title': 'Agent on it', 'status': 'doing', 'tags': ['claude']})
        with self.assertRaises(SystemExit):
            self.run_cli('handoff', str(running['id']), 'x')

    def test_a_timed_handoff_waits_and_says_so(self):
        tasks = self.server.Handler.tasks
        old = 'Goal.\n\n**Not before 2000-01-01** (hand-off: old)'
        t = tasks.create({'title': 'Check the night run', 'status': 'doing', 'body': old})
        out = self.run_cli('handoff', str(t['id']), 'read the log', '--at', '2999-01-02T06:00')
        self.assertIn('after 2999-01-02 06:00 (Europe/Prague), not before', out)
        t = tasks.get(t['id'])
        self.assertEqual((t['status'], t['tags']), ('todo', ['claude']))
        self.assertTrue(t['body'].endswith('**Not before 2999-01-02T06:00** (hand-off: the task agent waits till then)'))
        self.assertNotIn('2000-01-01', t['body'])  # the old hand-off's line gave way
        self.assertIn('(not before 2999-01-02 06:00)', t['comments'][-1]['text'])
        now = tasks.create({'title': 'Now', 'status': 'doing'})
        self.assertIn('within about a minute', self.run_cli('handoff', str(now['id']), 'go'))
        for bad in ('2000-01-01T06:00', 'tomorrow', '2999-13-01'):
            with self.assertRaises(SystemExit):
                self.run_cli('handoff', str(t['id']), 'x', '--at', bad)

    def test_a_promise_to_act_later_needs_a_timed_handoff(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        tasks = self.server.Handler.tasks
        t = tasks.create({'title': 'LinkedIn ads', 'status': 'doing'})
        tasks.link(t['id'], 'Claude Code:sp')
        promise = '⚠️ First run tonight.\n\n🔍 **Tomorrow morning** I\'ll check the run log.'
        ev = {'session_id': 'sp', 'stop_hook_active': False, 'last_assistant_message': promise}
        out = json.loads(self.run_cli('hook-stop', stdin=json.dumps(ev)))
        self.assertEqual(out['decision'], 'block')
        self.assertIn("Tomorrow morning I'll check the run log.", out['reason'])
        self.assertIn('--at', out['reason'])
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps({**ev, 'stop_hook_active': True})), '')  # never twice
        self.assertIn('must live in a task', out['reason'])  # the ⚠️ check this block ends is folded in
        waiting = {**ev, 'last_assistant_message': "I'll report back once it finishes."}
        self.assertIn('acts later', self.run_cli('hook-stop', stdin=json.dumps(waiting)))
        woken = {**waiting, 'session_crons': [{'id': 'c1'}]}  # official Stop input: a session cron brings it back
        self.assertNotIn('acts later', self.run_cli('hook-stop', stdin=json.dumps(woken)))
        self.run_cli('handoff', str(t['id']), 'read the log', '--at', '2999-01-01T06:00')
        out = self.run_cli('hook-stop', stdin=json.dumps(ev))
        self.assertNotIn('promises that this session acts later', out)  # a timed hand-off stands behind it

    def test_not_before_is_read_on_the_hub_clock(self):
        cli = self.cli
        now = '2026-12-14T06:00'
        self.assertFalse(cli.not_yet('**Not before 2026-12-14T06:00**', now))  # that minute: it starts
        self.assertTrue(cli.not_yet('**Not before 2026-12-14T06:01**', now))
        self.assertFalse(cli.not_yet('Not before 2026-12-14', now))  # that day: it starts
        self.assertTrue(cli.not_yet('Not before 2026-12-14 7:30', now))  # a space and a one-digit hour
        self.assertEqual(len(cli.hub_now(0)), 16)

    def test_a_handoff_keeps_his_own_not_before_and_says_when_it_starts(self):
        tasks = self.server.Handler.tasks
        his = '**Not before 2999-05-01** (client replies first)'
        t = tasks.create({'title': 'Wait for the client', 'status': 'doing', 'body': his})
        out = self.run_cli('handoff', str(t['id']), 'send the draft', '--at', '2999-01-01T06:00')
        self.assertIn('after 2999-05-01', out)  # his later day wins, and the command says so
        self.assertIn(his, tasks.get(t['id'])['body'])
        self.assertIn('**Not before 2999-01-01T06:00** (hand-off', tasks.get(t['id'])['body'])
        tasks.update(t['id'], {'status': 'doing', 'tags': []})  # back with the session
        self.run_cli('handoff', str(t['id']), 'go on')  # a plain hand-off drops only its own old wait
        self.assertEqual(tasks.get(t['id'])['body'], his)

    def test_what_counts_as_a_promise_to_act_later(self):
        cli = self.cli
        for text in ("🔍 **Tomorrow morning** I'll check the run log.", "⏰ I'll check tomorrow at 8:40: photo counts.",
                     'Zítra ráno to zkontroluju.', "In a week I'll check real chats.",
                     "I'll confirm here once it finishes.", 'I\u2019ll check tomorrow morning.',
                     "I'll send a summary tomorrow.", "After tonight's run I'll show you the numbers.",
                     'I will look at it later.',
                     '👉 Když se to stane podruhé, postavím tu kontrolu bez dalšího ptaní.',
                     'Až doběhne research, uložím ho do stejné složky a pošlu ti plán.',
                     'Za pár hodin spustím import.', 'Zítra ráno na čísla pustím analytika.',
                     'Po dalším běhu to ověřím.', 'V pondělí ti pošlu fakturu.', 'Zítra budu kontrolovat logy.',
                     'Když se to stane znovu, opravím to.', 'Po víkendu to dodělám.',
                     'Zítra ti to připravím.'):
            self.assertTrue(cli.later_promise(text), text)
        for text in ("I'll fix it now.", "Tomorrow's picks will show whether it worked.",
                     "When the reminder comes tomorrow, write it here and I'll read the log.",
                     "Tell me and I'll start the import tonight.", 'Run `tomorrow I\'ll check` in the shell.',
                     'The scout runs every night at 01:00.', "If it fails tonight, I'll get a phone alarm.",
                     "I'll fix the Monday bug now.", "Next step: reply and I'll make the change tonight.",
                     'Napiš mi a zítra to zkontroluju.', 'Když chceš, zítra ti pošlu přehled.',
                     'Teď to opravím a pošlu ti odkaz.', 'Hned to uložím.', 'Zítra ráno běží scout sám.',
                     'Uložím tvůj styl jako skill, aby se příště nemusel opakovat.',
                     'Jakmile skok zopakuješ, uvidím, odkud jsi skočil, a test opravím.',
                     'Podruhé už to prošlo, opravím ještě test.', 'Opravím to, aby se to podruhé nestalo.',
                     'Po další úpravě to otestuju.'):
            self.assertFalse(cli.later_promise(text), text)
        self.assertFalse(cli.later_promise("I'll confirm here once it finishes.", woken=True))  # background work wakes it
        # a running agent wakes it
        self.assertFalse(cli.later_promise('Až doběhne research, pošlu ti plán.', woken=True))
        self.assertTrue(cli.later_promise("Tomorrow morning I'll check.", woken=True))  # but not tomorrow

    def test_a_done_reply_with_an_open_task_goes_back_once(self):
        os.environ['HOME'] = tempfile.mkdtemp()  # the hook remembers what it named under ~/.cache
        tasks = self.server.Handler.tasks
        took = tasks.create({'title': 'Fix the login', 'status': 'doing'})
        later = tasks.create({'title': 'Follow-up: docs'})
        other = tasks.create({'title': 'Someone else', 'status': 'doing'})
        tasks.link(took['id'], 'Claude Code:s9')
        tasks.link(later['id'], 'Claude Code:s9')
        tasks.link(other['id'], 'Claude Code:s8')
        ev = {'session_id': 's9', 'stop_hook_active': False, 'last_assistant_message': '✅ Login fixed.'}
        out = json.loads(self.run_cli('hook-stop', stdin=json.dumps(ev)))
        self.assertEqual(out['decision'], 'block')
        self.assertIn('#1 Fix the login', out['reason'])
        self.assertIn('#2 Follow-up: docs', out['reason'])
        self.assertNotIn('Someone else', out['reason'])
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps({**ev, 'stop_hook_active': True})), '')
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps(ev)), '')  # a later ✅: each task is named once
        third = tasks.create({'title': 'Taken later', 'status': 'doing'})
        tasks.link(third['id'], 'Claude Code:s9')
        out = json.loads(self.run_cli('hook-stop', stdin=json.dumps(ev)))
        self.assertIn('Taken later', out['reason'])
        self.assertNotIn('Fix the login', out['reason'])
        os.environ['TASKS_HOOKS'] = '0'  # forced off
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps({**ev, 'session_id': 's5'})), '')
        os.environ['TASKS_HOOKS'] = '1'
        self.assertEqual(self.run_cli('hook-stop', stdin=json.dumps({**ev, 'last_assistant_message': '⚠️ not yet'})), '')
        self.run_cli('hook-stop', stdin='not json')  # nothing raised

    def test_a_session_without_a_task_is_shown_the_ones_its_prompt_is_about(self):
        os.environ['HOME'] = tempfile.mkdtemp()
        tasks = self.server.Handler.tasks
        tasks.create({'title': 'Poslat Kovovi zprávu o reklamách', 'project': 'game'})
        tasks.create({'title': 'Koupit sůl na chodník', 'project': 'game'})
        ev = {'session_id': 's7', 'prompt': 'Pošli Kovovi tu zpravu o reklamach', 'cwd': '/nonexistent'}
        ctx = json.loads(self.run_cli('hook-prompt', stdin=json.dumps(ev)))['hookSpecificOutput']['additionalContext']
        self.assertIn('#1 [game] todo: Poslat Kovovi', ctx)
        self.assertNotIn('sůl', ctx)
        tasks.update(1, {'status': 'doing'})
        tasks.link(1, 'Claude Code:s7')
        self.assertEqual(self.run_cli('hook-prompt', stdin=json.dumps(ev)), '')  # it has its task: quiet
        ev = {**ev, 'session_id': 's6'}
        for _ in range(3):
            self.run_cli('hook-prompt', stdin=json.dumps(ev))
        self.assertEqual(self.run_cli('hook-prompt', stdin=json.dumps(ev)), '')  # 3 prompts at most
        self.run_cli('hook-prompt', stdin='not json')  # nothing raised

    def test_taking_a_parked_task_brings_it_back(self):
        t = self.server.Handler.tasks.create({'title': 'Old one', 'tags': ['parked', 'x']})
        self.run_cli('doing', str(t['id']))
        self.assertEqual(self.server.Handler.tasks.get(t['id'])['tags'], ['x'])

if __name__ == '__main__':
    unittest.main()


class HarvestTest(unittest.TestCase):
    """A question that links a PR shows the PR's screenshots on its card (2026-11-22: a slideshow)."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, 'u.db'))
        self.qs = Questions(self.store, Tasks(self.store))

    def tearDown(self):
        self.tmp.cleanup()

    def test_pr_screenshots_land_on_the_card_with_labels(self):
        import pictures
        png = b'\x89PNG\r\n\x1a\n' + b'x' * 20
        body = ('<img src="https://github.com/o/r/blob/feat/v1/docs/before/1-onboarding.png?raw=true">\n'
                '![x](https://github.com/o/r/blob/feat/v1/docs/pass4/a01-welcome.png?raw=true)')
        calls = []

        def gh(path, raw=False):
            calls.append(path)
            if path == 'repos/o/r/pulls/7':
                return json.dumps({'head': {'ref': 'feat/v1'}, 'body': body}).encode()
            if raw and 'ref=feat%2Fv1' in path:
                return png + path.encode()  # a different picture per path
            return None

        q = self.qs.create({'question': 'Merge the onboarding PR?', 'options': ['Yes'],
                            'context': 'PR: https://github.com/o/r/pull/7'})
        self.assertEqual(q['see'], [])  # harvesting is off in tests: asking never waits on GitHub
        with mock.patch.object(pictures, 'gh', gh):
            q = self.qs.harvest(q['id'])
        self.assertEqual([x.get('label') for x in q['see']], ['Before · Onboarding', 'Welcome'])
        self.assertTrue(all(x['picture'].startswith('/api/questions/file/') for x in q['see']))
        self.assertEqual(self.qs.file(q['see'][0]['picture'].rsplit('/', 1)[1])[1], 'image/png')
        # The branch with a slash was cut by the PR's own ref, not guessed: one fetch per picture.
        self.assertEqual(sum('contents/' in c for c in calls), 2)
        with mock.patch.object(pictures, 'gh', gh):
            self.assertEqual(len(self.qs.harvest(q['id'])['see']), 2)  # run again: no duplicates

    def test_a_tiny_picture_is_refused_and_a_full_window_kept(self):
        import base64
        import struct

        import pictures

        def png(w, h):
            return b'\x89PNG\r\n\x1a\n' + b'\0\0\0\rIHDR' + struct.pack('>II', w, h) + b'x' * 20
        with self.assertRaisesRegex(ValueError, '390 x 179 px, too small'):
            self.qs.check_see([{'name': 'shot.png', 'data': base64.b64encode(png(390, 179)).decode()}])
        see = self.qs.check_see([{'name': 'shot.png', 'data': base64.b64encode(png(1280, 720)).decode()}])
        self.assertTrue(see[0]['picture'].startswith('/api/questions/file/'))
        self.assertEqual(pictures.size(b'GIF89a' + struct.pack('<HH', 640, 480)), (640, 480))
        jpg = b'\xff\xd8\xff\xe0\0\x10' + b'J' * 14 + b'\xff\xc0\0\x11\x08' + struct.pack('>HH', 1080, 1920) + b'\0' * 10
        self.assertEqual(pictures.size(jpg), (1920, 1080))
        self.assertIsNone(pictures.size(b'nope'))

    def test_a_reply_that_is_not_a_picture_is_skipped(self):
        import pictures
        with mock.patch.object(pictures, 'gh', lambda path, raw=False: b'{"message": "Not Found"}'):
            self.assertEqual(pictures.harvest('https://github.com/o/r/blob/main/a.png'), [])


class BadQuestionsTest(LiveHub, unittest.TestCase):
    """A card he can't answer as asked (2026-11-22): caught on every ask, his 👎 kept, all in one log."""
    AGENT = {'Authorization': 'Bearer tok'}

    def test_a_strict_ask_without_context_is_refused_with_the_reason(self):
        code, out = self.call('/api/questions', {'question': 'Ship it?', 'options': ['Yes', 'No'], 'strict': True}, self.AGENT)
        self.assertEqual(code, 400)
        self.assertIn('no context', out['error'])
        code, q = self.call('/api/questions', {'question': 'Ship it?', 'options': ['Yes', 'No'], 'strict': True,
                                               'context': '- 🚀 the new page, tested on the phone'}, self.AGENT)
        self.assertEqual((code, q['lint']), (201, []))
        code, out = self.call('/api/questions', {'question': 'Ship it?', 'options': ['Yes'], 'strict': True,
                                                 'context': '- 🚀 another page'}, self.AGENT)
        self.assertEqual(code, 400)
        self.assertIn('the same words as 1 open card', out['error'])

    def test_a_strict_ask_must_fit_the_cards_shape(self):
        """The card shows one line of why under the title and folds the rest (2026-12-21: "we should constrain it")."""
        ask = {'question': 'Put the page live?', 'options': ['Yes', 'No'], 'strict': True}
        code, out = self.call('/api/questions', {**ask, 'context': '- 🎙️ ' + 'a very long reason ' * 12}, self.AGENT)
        self.assertEqual(code, 400)
        self.assertIn('a long first line', out['error'])
        many = '\n'.join(f'- 🧩 point {i}' for i in range(6))
        code, out = self.call('/api/questions', {**ask, 'context': many}, self.AGENT)
        self.assertEqual(code, 400)
        self.assertIn('too much context (6 lines)', out['error'])
        # The agent's own notes below a --- line are not his to read: they do not count.
        fits = '- 🎙️ Built and checked; it waits for you because it adds a table\n- ↩️ One revert takes it out\n---\n' + many
        code, q = self.call('/api/questions', {**ask, 'context': fits}, self.AGENT)
        self.assertEqual((code, q['lint']), (201, []))

    def test_a_non_strict_long_card_logs_no_shape_lint(self):
        """Endings, note asks and box cards write long contexts on purpose: kept, and not in the bad-card log."""
        code, q = self.call('/api/questions', {'question': 'Which plan?', 'options': ['Monthly', 'Yearly'],
                                               'context': 'A long recap. ' * 80}, self.AGENT)
        self.assertEqual((code, q['lint']), (201, []))

    def test_a_refused_ask_outside_any_task_files_no_task(self):
        before = len(self.call('/api/tasks')[1]['tasks'])
        code, _ = self.call('/api/questions', {'question': 'Ship it?', 'options': ['Yes', 'No'], 'strict': True,
                                               'session_id': 'lonely-session'}, self.AGENT)
        self.assertEqual(code, 400)
        self.assertEqual(len(self.call('/api/tasks')[1]['tasks']), before)
        for bad in ({'see_none': 'x' * 301}, {'created_at': 'soon'}):
            code, _ = self.call('/api/questions', {'question': 'Ship it?', 'options': ['Yes'], 'session_id': 'lonely-session',
                                                   'context': '- 🚀 the page', **bad}, self.AGENT)
            self.assertEqual(code, 400, bad)
            self.assertEqual(len(self.call('/api/tasks')[1]['tasks']), before, bad)

    def test_a_card_with_the_long_hub_link_is_refused(self):
        code, out = self.call('/api/questions', {'question': 'Try the talk page?', 'options': ['Works'], 'strict': True,
                                                 'context': '- 🎙️ the new voice', 'see': ['https://hub.example.ts.net/labs?talk']},
                              self.AGENT)
        self.assertEqual(code, 400)
        self.assertIn('http://hub/<page>', out['error'])
        for other in ('http://atlas.tail0.ts.net:3000/x', 'see shop.tail0.ts.net'):  # any app's long name, not just the hub's
            code, _ = self.call('/api/questions', {'question': 'Check the shop page?', 'options': ['Works'], 'strict': True,
                                                   'context': '- 🛒 ' + other}, self.AGENT)
            self.assertEqual(code, 400, other)

    def test_a_task_note_card_is_never_lost_only_logged(self):
        _, t = self.call('/api/tasks', {'title': 'Pick a plan', 'body': '## Goal\nx\n## Done-test\npicked\n## Steps\n1. z'}, self.AGENT)
        self.call(f"/api/tasks/{t['id']}/comments", {'text': '⏳ Needs you: monthly or yearly?', 'author': 'task-agent'}, self.AGENT)
        q = self.call('/api/questions?status=open')[1]['questions'][0]
        self.assertTrue(any(w.startswith('no context') for w in q['lint']), q['lint'])
        self.assertTrue(any(w.startswith('nothing to tap') for w in q['lint']), q['lint'])
        self.assertEqual([x['id'] for x in self.call('/api/questions/bad')[1]['questions']], [q['id']])

    def test_a_task_note_splits_into_question_and_context(self):
        _, t = self.call('/api/tasks', {'title': 'Pick a plan', 'body': '## Goal\nx\n## Done-test\npicked\n## Steps\n1. z'}, self.AGENT)
        self.call(f"/api/tasks/{t['id']}/comments",
                  {'text': '⏳ Needs you: Monthly or yearly?\n- 💰 yearly is 2 months free', 'author': 'task-agent'}, self.AGENT)
        q = self.call('/api/questions?status=open')[1]['questions'][0]
        self.assertEqual(q['question'], 'Monthly or yearly?')
        self.assertIn('yearly is 2 months free', q['context'])

    def test_a_one_line_task_note_takes_the_reasons_noted_just_before(self):
        body = '## Goal\nx\n## Done-test\npicked\n## Steps\n1. z'
        _, t = self.call('/api/tasks', {'title': 'Pick a plan', 'body': body}, self.AGENT)

        def say(text, who):
            self.call(f"/api/tasks/{t['id']}/comments", {'text': text, 'author': f'Claude Code {who}'}, self.AGENT)
            return self.call('/api/questions?status=open')[1]['questions']

        say('Old reasons from another run', 'aaaa1111')
        say('- 💰 yearly is 2 months free', 'bbbb2222')
        q = say('⏳ Needs you: Monthly or yearly?', 'bbbb2222')[0]
        self.assertEqual(q['question'], 'Monthly or yearly?')
        self.assertIn('yearly is 2 months free', q['context'])
        self.assertNotIn('Old reasons', q['context'])
        self.assertFalse(any(w.startswith('no context') for w in q['lint']), q['lint'])
        say('More reasons', 'bbbb2222')
        say('Someone else', 'cccc3333')  # another author's note just before is not this asker's reasons
        q = say('⏳ Needs you: Still monthly?', 'bbbb2222')[0]
        self.assertEqual((q['question'], q['context']), ('Still monthly?', f"Task #{t['id']}: Pick a plan"))
        _, t2 = self.call('/api/tasks', {'title': 'Old run', 'body': body}, self.AGENT)
        old = time.time() - 2 * 3600  # reasons older than an hour are another run's
        self.server.Handler.tasks.comment(t2['id'], 'Two hours ago', 'Claude Code dddd4444', at=old)
        ask = {'text': '⏳ Needs you: Stale?', 'author': 'Claude Code dddd4444'}
        self.call(f"/api/tasks/{t2['id']}/comments", ask, self.AGENT)
        q = next(x for x in self.call('/api/questions?status=open')[1]['questions'] if x['task_id'] == t2['id'])
        self.assertEqual(q['context'], f"Task #{t2['id']}: Old run")
        say('y' * 2000, 'eeee5555')
        q = say('⏳ Needs you: Long?', 'eeee5555')[0]
        self.assertLess(len(q['context']), 1600)
        self.assertTrue(q['context'].endswith('…'))

    def test_only_he_flags_and_the_asking_task_hears_it(self):
        _, t = self.call('/api/tasks', {'title': 'Pick a plan', 'body': '## Goal\nx\n## Done-test\npicked\n## Steps\n1. z'}, self.AGENT)
        _, q = self.call('/api/questions', {'question': 'Plan?', 'options': ['A', 'B'], 'context': '- x', 'task_id': t['id']}, self.AGENT)
        self.assertEqual(self.call(f"/api/questions/{q['id']}/flag", {}, self.AGENT)[0], 403)
        _, f = self.call(f"/api/questions/{q['id']}/flag", {}, self.me())  # the tap alone: flagged, still open
        self.assertEqual((f['status'], bool(f['flagged_at'])), ('open', True))
        notes = self.call(f"/api/tasks/{t['id']}")[1]['comments']
        self.assertIn('👎 He flagged card', notes[-1]['text'])
        _, f = self.call(f"/api/questions/{q['id']}/flag", {}, self.me())  # a second tap takes it back
        self.assertIsNone(f['flagged_at'])
        self.assertEqual(self.call('/api/questions/bad')[1]['questions'], [])
        code, f = self.call(f"/api/questions/{q['id']}/flag", {'note': 'which plan?'}, self.me())
        self.assertEqual((code, f['flag'], bool(f['flagged_at'])), (200, 'which plan?', True))
        # his words leave the feed as the card's answer, so its agent wakes and asks again
        self.assertEqual(f['status'], 'answered')
        self.assertIn('which plan?', f['answer'])
        self.assertEqual(self.call('/api/questions?status=open')[1]['questions'], [])
        self.assertEqual(self.call('/api/questions/bad')[1]['questions'][0]['flag'], 'which plan?')
