"""Leftovers in a chat (task 2763): what the prompt hook adds, what his answer does, and what is never offered."""
import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_leftovers import DAY, Hub, cli, lead


class Chat(Hub, unittest.TestCase):
    def hook(self, sid, prompt='write me a post'):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.hook_prompt(io.StringIO(json.dumps({'session_id': sid, 'prompt': prompt, 'cwd': '/nonexistent'})))
        return json.loads(out.getvalue())['hookSpecificOutput']['additionalContext'] if out.getvalue() else ''

    def test_his_own_tools_come_after_what_a_user_or_client_sees(self):
        self.leads = []
        self.left.conf['last'] = ['hub']
        self.session('tool', days=2, project='hub')
        self.session('shop', days=9, project='shop')
        self.assertEqual(self.titles(), ['shop', 'tool'])

    def test_later_waits_some_hours_and_never_floods_the_day(self):
        self.leads = [lead(f'P{i}') for i in range(20)]
        self.titles()
        first = self.left.offer('a')
        self.left.answer(first['id'], 'later', '', None)
        self.assertNotEqual((again := self.left.offer('b'))['key'], first['key'])
        self.left.answer(again['id'], 'later', '', None)
        given = 2
        while x := self.left.offer('c'):
            self.left.answer(x['id'], 'later', '', None)
            given += 1
        self.assertEqual(given, 6)
        self.shift(1)
        self.assertEqual(self.left.offer('d')['key'], first['key'])

    def test_a_pitch_he_said_yes_to_comes_back_while_it_is_still_unsent(self):
        self.leads = [lead('Gym')]
        self.titles()
        self.left.answer(self.left.offer('a')['id'], 'do', 'yes', None)
        self.shift(5)
        self.assertIsNone(self.left.offer('b'))
        self.left.state = lambda *a: 'on'
        self.shift(3)
        self.assertIsNotNone(self.left.offer('c'))
        self.leads[0]['status'] = 'sent'
        self.shift(3)
        self.assertIsNone(self.left.offer('d'))

    def test_what_changed_since_the_last_read_is_not_offered(self):
        self.leads = [lead('Agent has it', agent={'status': 'doing'}), lead('Just made', agent={'status': 'done', 'fresh': True})]
        self.session('his', line='❓ Which one?', actions=['A', 'B'])
        self.assertEqual(self.titles(), ['his'])
        qs = self.server.Handler.questions
        qs.answer(qs.list('open')[0]['id'], {'answer': 'A'})  # answered on the deck
        self.assertIsNone(self.left.offer('a'))

    def test_a_chat_that_carried_an_offer_is_no_leftover_itself(self):
        self.titles()
        self.left.offer('Claude Code:carrier')
        self.session('carrier', next='The Gym pitch is ready: send it, give it to an agent, or drop it?')
        self.assertNotIn('carrier', self.titles())

    def test_a_new_chat_gets_it_once_and_his_answer_is_logged(self):
        self.titles()
        ctx = self.hook('s1')
        self.assertIn('Pitch for Gym', ctx)
        self.assertIn('No task at http://beacon', ctx)  # the task hint still comes
        self.assertNotIn('old output', self.hook('s1', 'and now shorter'))
        cli.main(['leftover', '1', 'do', '-m', 'yes, send it'])
        row = self.left.view()['log'][-1]
        self.assertEqual((row['verdict'], row['qid'], json.loads(row['rules'])), ('do', 1, ['yes, send it']))
        self.assertEqual(self.rules.checks(0), [])  # not in the card-check log

    def test_an_agent_only_prepares_what_reaches_a_person(self):
        self.titles()
        self.left.offer('a')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(['leftover', '1', 'agent'])
        self.assertIn('never sends', out.getvalue())

    def test_never_for_a_program_a_running_chat_or_a_hub_without_it(self):
        self.titles()
        self.assertNotIn('old output', self.hook('p', '<scheduled-task>go'))
        os.makedirs(os.path.expanduser('~/.cache/tasks-hook'), exist_ok=True)
        with open(os.path.expanduser('~/.cache/tasks-hook/going.prompts'), 'w') as f:
            f.write('2')
        self.assertNotIn('old output', self.hook('going'))
        with mock.patch.dict(os.environ, {'BEACON_AGENT': '1'}):
            self.assertNotIn('old output', self.hook('agent'))
        with mock.patch.object(cli, 'quick', side_effect=OSError):
            self.assertIn('No task at http://beacon', self.hook('away'))
        self.assertEqual(self.left.view()['counts']['offered'], 0)

    def test_a_failed_task_hint_neither_loses_the_offer_nor_the_other_way_round(self):
        self.titles()
        with mock.patch.object(cli, '_task_hint', side_effect=OSError):
            self.assertIn('Pitch for Gym', self.hook('s2'))

    def test_the_reply_with_the_offer_is_not_sent_back_as_an_unsaved_promise(self):
        self.titles()
        self.hook('s3')
        log = os.path.join(self.tmp.name, 's3.jsonl')
        with open(log, 'w', encoding='utf-8') as f:
            f.write(json.dumps({'type': 'user', 'message': {'role': 'user', 'content': 'three names'}}) + '\n')
        ev = json.dumps({'session_id': 's3', 'cwd': '/nonexistent', 'transcript_path': log,
                         'last_assistant_message': 'Three names: A, B, C.\n\nThe Gym pitch is ready. Should I send it now?'})
        outs = []
        for _ in range(2):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli.hook_stop(io.StringIO(ev))
            outs.append('nothing was saved this turn' in out.getvalue())
        self.assertEqual(outs, [False, True])

    def test_unanswered_comes_back_once_later_and_an_answered_one_never(self):
        self.leads = [lead('Gym')]
        self.titles()
        n = self.left.offer('a')['id']
        self.assertIsNone(self.left.offer('b'))
        self.shift(3)
        self.assertEqual(self.left.offer('c')['title'], 'Pitch for Gym')
        self.shift(3)
        self.assertIsNone(self.left.offer('d'))
        self.left.answer(n, 'drop', 'no', None)
        with self.assertRaises(ValueError):
            self.left.answer(n, 'do', '', None)
        self.assertIsNone(self.left.answer(999, 'do', '', None))

    def test_his_answer_takes_the_sessions_open_card_along(self):
        self.leads = []
        qs = self.server.Handler.questions
        for verdict in ('drop', 'do', 'gone'):
            self.session(verdict, line='❓ Which one?', actions=['A', 'B'])
            self.titles()
            self.assertEqual(len(qs.list('open')), 1)
            self.left.answer(self.left.offer(f'in-{verdict}')['id'], verdict, 'ok', None)
            self.assertEqual(qs.list('open'), [])

    def test_the_trial_ends_itself(self):
        self.leads = [lead(f'P{i}') for i in range(9)]
        self.titles()
        ids = [self.left.offer(str(i))['id'] for i in range(3)]
        self.shift(8)
        self.assertEqual(self.left.view()['state'], 'off: 0 answers in the first week')
        self.assertIsNone(self.left.offer('x'))
        for i in ids:
            self.left.answer(i, 'do', '', None)
        with self.server.Handler.store.connect() as con:
            con.execute("UPDATE card_checks SET ts = ts - ? WHERE verdict = 'do'", (7 * DAY,))
        self.assertEqual(self.left.view()['state'], 'on')
        self.shift(7)
        self.assertEqual(self.left.view()['state'], 'off: the trial is over')
        self.left.conf['on'] = False
        self.assertEqual(self.left.view()['state'], 'off: settings')


if __name__ == '__main__':
    unittest.main()
