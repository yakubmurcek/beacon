"""A web answer reaches a chat that still waits on its question dialog (task 1990): the dispatcher forks it at once,
and a later tap on the old dialog is told the web answer won."""
import contextlib
import io
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from test_beacon_agent import load_dispatcher
from test_chat_card import load_cli

SID = '11111111-2222-3333-4444-555555555555'
ASKER = f'Claude Code:{SID}'


def said(role, *parts):
    return json.dumps({'type': role, 'cwd': '/work', 'message': {'role': role, 'content': list(parts)}})


def dialog(call, *asks):
    return {'type': 'tool_use', 'id': call, 'name': 'AskUserQuestion',
            'input': {'questions': [{'question': a, 'options': [{'label': 'Yes'}, {'label': 'No'}]} for a in asks]}}


def result(call):
    return {'type': 'tool_result', 'tool_use_id': call, 'content': 'answered'}


class DispatcherTest(unittest.TestCase):
    def setUp(self):
        self.d = load_dispatcher()
        self.home = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.home, 'projects', '-work'))
        self.d.CLAUDE_HOME = self.home
        self.cards = []

    def log(self, *lines):
        with open(os.path.join(self.home, 'projects', '-work', SID + '.jsonl'), 'w') as f:
            f.write('\n'.join(lines) + '\n')

    def card(self, qid, call='tu-1', n=0, **more):
        q = {'id': qid, 'question': f'Ship {qid}?', 'answer': 'Yes', 'status': 'answered', 'applied_at': None,
             'session_id': ASKER, 'source': f'chat:{SID}:{call}:{n}', 'answered_at': time.time() - 120,
             'kind': 'chat', 'project': 'beacon', 'task_id': None, **more}
        self.cards.append(q)
        return q

    def hub(self, path, body=None, auth=True):
        if path.startswith('/api/questions?status=all'):
            return {'questions': self.cards}
        if path.startswith('/api/questions?status=answered&pending=1'):
            return {'questions': [c for c in self.cards if c['status'] == 'answered' and not c['applied_at']]}
        if path == '/api/live':
            return {'machines': [{'online': True, 'sessions': [{'id': ASKER, 'state': self.state, 'idle_s': 100}]}]}
        raise AssertionError(path)

    def waits(self, q):
        with mock.patch.object(self.d.cli, 'call', side_effect=self.hub):
            return self.d.dialog_waits(q)

    def test_a_dialog_with_no_result_holds_its_chat(self):
        q = self.card(1)
        self.log(said('user', {'type': 'text', 'text': 'go'}), said('assistant', dialog('tu-1', 'Ship 1?')))
        self.assertEqual(self.waits(q), ('tu-1', []))

    def test_a_dialog_he_tapped_or_another_dialog_does_not(self):
        q = self.card(1)
        self.log(said('assistant', dialog('tu-1', 'Ship 1?')), said('user', result('tu-1')))
        self.assertIsNone(self.waits(q))  # tapped: the chat itself goes on
        self.log(said('assistant', dialog('tu-2', 'Something else?')))
        self.assertIsNone(self.waits(q))  # the chat shows another question: this answer waits for its turn to end
        self.assertIsNone(self.waits({**q, 'session_id': 'Claude Code:not-on-this-box'}))

    def test_a_dialog_left_behind_by_a_later_prompt_does_not(self):
        q = self.card(1)
        self.log(said('assistant', dialog('tu-1', 'Ship 1?')), said('user', {'type': 'text', 'text': 'never mind'}),
                 said('assistant', {'type': 'text', 'text': 'working on it'}))
        self.assertIsNone(self.waits(q))  # killed with the dialog up and resumed: the chat works for real now

    def test_a_tasks_ask_card_the_dialog_repeats_counts_too(self):
        q = self.card(1, source=None, question='Ship it today?')
        self.log(said('assistant', dialog('tu-1', 'ship it  today')))
        self.assertEqual(self.waits(q), ('tu-1', []))

    def test_it_waits_while_another_question_of_the_dialog_is_open(self):
        q = self.card(1)
        other = self.card(2, n=1, status='open', answer=None)
        self.log(said('assistant', dialog('tu-1', 'Ship 1?', 'Ship 2?')))
        self.assertIsNone(self.waits(q))
        other.update(status='answered', answer='No')
        self.assertEqual(self.waits(q), ('tu-1', [other]))
        other['applied_at'] = time.time()  # the chat's own tap settled that one
        self.assertEqual(self.waits(q), ('tu-1', []))

    def tick(self, state='working'):
        self.state = state
        out = io.StringIO()
        with mock.patch.object(self.d.cli, 'call', side_effect=self.hub), mock.patch.object(self.d, 'reap'), \
                mock.patch.object(self.d, 'task_agent_scope', return_value=[]), \
                mock.patch.object(self.d, 'asker_takes', return_value=False), \
                mock.patch.object(self.d, 'watchdog'), mock.patch.object(self.d, 'running', return_value=[]), \
                mock.patch.object(self.d, 'held_back', return_value=None), mock.patch.object(self.d, 'count_run'), \
                mock.patch.object(self.d, 'STATE', tempfile.mkdtemp()), \
                mock.patch.object(self.d, 'start_run', return_value='unit') as start, contextlib.redirect_stdout(out):
            self.d.tick()
        return [c.args[0]['id'] for c in start.call_args_list]

    def test_a_tick_forks_the_chat_held_by_the_dialog_and_leaves_a_working_one(self):
        self.card(1)
        self.log(said('assistant', dialog('tu-1', 'Ship 1?')))
        self.assertEqual(self.tick(), [1])
        self.log(said('assistant', dialog('tu-1', 'Ship 1?')), said('user', result('tu-1')))
        self.assertEqual(self.tick(), [])  # he tapped the dialog: the chat is mid-turn for real

    def test_a_dialog_left_alone_so_long_it_reads_as_waiting_is_forked_without_the_grace(self):
        self.card(1, answered_at=time.time() - 90)
        self.log(said('assistant', dialog('tu-1', 'Ship 1?')))
        self.assertEqual(self.tick('waiting'), [1])
        self.log(said('assistant', {'type': 'text', 'text': 'done'}))
        self.assertEqual(self.tick('waiting'), [])  # an idle chat with no dialog keeps its few minutes

    def test_a_claude_code_in_a_terminal_held_by_the_dialog_is_not_typed_into(self):
        q = self.card(1)
        self.log(said('assistant', dialog('tu-1', 'Ship 1?')))
        with mock.patch.object(self.d.cli, 'call', side_effect=self.hub), \
                mock.patch.object(self.d.agent, 'is_live', return_value=False), \
                mock.patch.object(self.d, 'hc_askers', return_value={ASKER: 't4'}), \
                mock.patch.object(self.d, 'hc_deliver') as typed:
            self.assertFalse(self.d.asker_takes(q, None, time.time(), False))
        typed.assert_not_called()

    def resume_two(self, done):
        """The dispatcher resumes a chat whose open dialog asked two questions, both answered on the page."""
        q = self.card(1, answered_at=time.time() - 120)
        other = self.card(2, n=1, answer='No', answer_note='not before Monday')
        self.log(said('assistant', dialog('tu-1', 'Ship 1?', 'Ship 2?')))
        os.makedirs(os.path.join(self.home, 'sessions'))
        with open(os.path.join(self.home, 'sessions', f'{os.getpid()}.json'), 'w') as f:
            json.dump({'pid': os.getpid(), 'sessionId': SID}, f)
        self.released = []

        def hub(path, body=None, auth=True):
            if path.endswith('/release'):
                self.released.append(path)
                return {'released': True}
            return self.hub(path, body, auth)
        state = tempfile.mkdtemp()
        with mock.patch.object(self.d.cli, 'call', side_effect=hub), mock.patch.object(self.d, 'STATE', state), \
                mock.patch.object(self.d.cli, 'session_size', return_value=(1000, 5)), \
                mock.patch.object(self.d.os.path, 'isdir', return_value=True), \
                mock.patch.object(self.d, 'claim', return_value=True) as claim, \
                mock.patch.object(self.d.agentrun, 'show'), mock.patch.object(self.d.agentrun, 'ended'), \
                mock.patch.object(self.d.agentrun, 'flags', return_value=[]), \
                mock.patch.object(self.d.subprocess, 'run', return_value=done) as run, \
                contextlib.redirect_stdout(io.StringIO()):
            why = self.d.resume(q)
        self.assertEqual(os.listdir(os.path.join(state, 'taken')), [])  # its marks for reap() go when it ends
        return why, other, claim, run

    def test_a_fork_that_fails_gives_the_dialogs_other_answers_back(self):
        why, _, _, _ = self.resume_two(mock.Mock(returncode=1, stdout='', stderr='boom'))
        self.assertIn('resuming it failed', why)
        self.assertEqual(self.released, ['/api/questions/2/release'])  # the fresh run knows only the first

    def test_the_fork_is_told_the_dialog_and_takes_its_other_answers(self):
        why, other, claim, run = self.resume_two(mock.Mock(returncode=0, stdout='✅ shipped', stderr=''))
        self.assertEqual((why, self.released), ('', []))
        cmd = run.call_args[0][0]
        self.assertIn('--fork-session', cmd)  # the chat is open: a copy, never two writers on one log
        text = cmd[cmd.index('-p') + 1]
        self.assertIn('„Ship 1?“ -> „Yes“', text)
        self.assertIn('?2 „Ship 2?“ -> „No“', text)
        self.assertIn('not before Monday', text)
        self.assertIn('still shows that dialog', text)
        claim.assert_called_once_with(other)  # one copy for the whole dialog

    def test_the_dialogs_other_answers_bring_their_drafts_too(self):
        q = {'id': 1, 'question': 'Ship 1?', 'answer': 'Yes'}
        mail = {'id': 2, 'question': 'Send it?', 'answer': 'Send', 'draft': 'See you Monday.', 'draft_final': 'See you Tuesday.'}
        text = self.d.answer_prompt(q, [mail, dict(mail, id=3, draft='Hi Bob.', draft_final=None)])
        self.assertIn('\nSee you Tuesday.\n', text)
        self.assertNotIn('Monday', text)
        self.assertIn('send nothing', text[text.index('?3'):])

    def test_an_ordinary_resume_reads_as_before(self):
        self.assertNotIn('dialog', self.d.answer_prompt({'id': 1, 'question': 'Q?', 'answer': 'A'}))


class TapAfterWebTest(unittest.TestCase):
    """The PostToolUse hook: he taps the old dialog after his web answer."""

    def setUp(self):
        self.cli = load_cli()
        self.home = mock.patch.dict(os.environ, {'HOME': tempfile.mkdtemp()})
        self.home.start()
        self.addCleanup(self.home.stop)
        self.card = {'id': 5, 'question': 'Ship it?', 'answer': 'Yes', 'answered_via': 'page', 'kind': 'chat',
                     'source': 'chat:sx:tu-1:0', 'applied_at': None, 'taken_by': None, 'task_id': 8,
                     'answered_at': time.time() - 30, 'session_id': 'Claude Code:sx', 'status': 'answered'}
        self.posts = []
        self.won = True

    def hub(self, path, body=None, timeout=3):
        if body is not None:
            self.posts.append((path, body))
            if path.endswith('/claim'):
                return {'won': self.won}
            raise AssertionError(f'no new card or answer expected: {path}')
        if path.startswith('/api/questions?'):
            return {'questions': [self.card] if 'status=answered' in path else []}
        return self.card

    def logged(self, path, body=None, auth=True):
        self.posts.append((path, body))

    def tap(self, answer, call='tu-1', shown_ago=None):
        log = os.path.join(os.environ['HOME'], 'log.jsonl')
        if shown_ago is not None:
            at = time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime(time.time() - shown_ago))
            with open(log, 'w') as f:
                f.write(json.dumps({'type': 'assistant', 'timestamp': at,
                                    'message': {'content': [{'type': 'tool_use', 'id': call}]}}) + '\n')
        ev = {'session_id': 'sx', 'tool_use_id': call, 'cwd': '/nonexistent', 'hook_event_name': 'PostToolUse',
              'transcript_path': log,
              'tool_input': {'questions': [{'question': 'Ship it?', 'options': [{'label': 'Yes'}, {'label': 'No'}]}]},
              'tool_response': {'answers': {'Ship it?': answer}}}
        out = io.StringIO()
        with mock.patch.object(self.cli, 'quick', side_effect=self.hub), \
                mock.patch.object(self.cli, 'call', side_effect=self.logged), \
                contextlib.redirect_stdout(out):
            self.cli.hook_ask_answered(ev)
        text = out.getvalue()
        return json.loads(text)['hookSpecificOutput'] if text else None

    def test_a_tap_after_the_web_answer_still_brings_the_text_he_left(self):
        self.card.update(draft='See you Monday.', draft_final='See you Tuesday.')
        for tapped in ('Yes', 'No'):
            self.assertIn('\nSee you Tuesday.\n', self.tap(tapped)['additionalContext'])

    def test_a_copy_already_carries_it_on_so_the_chat_must_not(self):
        self.card.update(applied_at=time.time(), taken_by='answer-dispatcher')
        said = self.tap('Yes')
        self.assertEqual(said['hookEventName'], 'PostToolUse')
        self.assertIn('the web answer won', said['additionalContext'])
        self.assertIn('Do not do that work again', said['additionalContext'])
        self.assertIn('task #8', said['additionalContext'])
        self.assertNotIn('differs', said['additionalContext'])
        self.assertEqual(self.posts, [])
        self.assertEqual(self.cli._told('sx'), {5})  # his next prompt there does not repeat it

    def test_a_different_tap_after_the_copy_started_is_asked_not_acted_on(self):
        self.card.update(applied_at=time.time(), taken_by='answer-dispatcher')
        self.assertIn("('No') differs: don't act on it", self.tap('No')['additionalContext'])

    def test_before_any_copy_the_chat_takes_the_web_answer_itself(self):
        self.assertIsNone(self.tap('Yes (Recommended)'))  # the same pick: the chat just goes on
        self.assertEqual(self.posts, [('/api/questions/5/claim', {'by': 'Claude Code:sx (chat)'})])
        self.assertIn('Go on with what he tapped here', self.tap('No')['additionalContext'])

    def test_a_claim_lost_to_the_dispatcher_this_second_reads_as_carried_on(self):
        self.won = False
        real = self.hub

        def hub(path, body=None, timeout=3):
            out = real(path, body, timeout)
            if path.endswith('/claim'):
                self.card.update(applied_at=time.time(), taken_by='answer-dispatcher')
            return out
        self.hub = hub
        self.assertIn('the web answer won', self.tap('Yes')['additionalContext'])

    def test_a_tasks_ask_card_the_dialog_repeated_is_found_by_its_words(self):
        self.card.update(source=None, applied_at=time.time(), taken_by='answer-dispatcher')
        self.assertIn('the web answer won', self.tap('Yes', call='tu-other', shown_ago=300)['additionalContext'])

    def test_an_old_card_with_the_same_words_is_not_taken_for_this_dialog(self):
        self.card.update(source=None, applied_at=time.time(), taken_by='answer-dispatcher')
        self.assertIsNone(self.tap('Yes', call='tu-other', shown_ago=5))  # answered before this dialog came up
        self.assertEqual(self.posts[-1][0], '/api/questions')  # the tap is logged as its own answered card
        self.assertEqual(self.posts[-1][1]['answer'], 'Yes')

    def test_a_web_answer_he_undid_this_second_leaves_the_tap_as_the_answer(self):
        self.won = False
        real = self.hub

        def hub(path, body=None, timeout=3):
            if path.endswith('/answer'):
                self.posts.append((path, body))
                return self.card
            out = real(path, body, timeout)
            if path.endswith('/claim'):
                self.card.update(status='open', answer=None)
            return out
        self.hub = hub
        self.card['status'] = 'answered'
        self.assertIsNone(self.tap('No'))
        self.assertEqual(self.posts[-1], ('/api/questions/5/answer',
                                          {'answer': 'No', 'via': 'chat', 'session_id': 'Claude Code:sx'}))


class SeveralQuestionsTest(unittest.TestCase):
    """One dialog, several questions: each has its own card and its own answer."""

    def setUp(self):
        self.cli = load_cli()
        self.cards, self.slow = [], set()
        ask = {'options': [{'label': 'Blue'}, {'label': 'Red'}]}
        self.ev = {'session_id': SID, 'tool_use_id': 'tu-1', 'tool_name': 'AskUserQuestion', 'cwd': '/work',
                   'tool_input': {'questions': [{'question': 'Which logo for A?', **ask},
                                                {'question': 'Which logo for B?', **ask}]}}
        for patch in (mock.patch.object(self.cli, 'quick', side_effect=self.hub),
                      mock.patch.object(self.cli, 'call', side_effect=self.hub),
                      mock.patch.object(self.cli, 'hooks_off', return_value=False),
                      mock.patch.object(self.cli, 'manual_here', return_value=False),
                      mock.patch.dict(os.environ, {'BEACON_AGENT': '0', 'HOME': tempfile.mkdtemp()})):
            patch.start()
            self.addCleanup(patch.stop)

    def hub(self, path, body=None, timeout=3):
        if body is None:
            status = 'answered' if 'status=answered' in path else 'open'
            return {'questions': [dict(c) for c in self.cards if c['status'] == status]}
        if path == '/api/questions':
            self.cards.append({'id': len(self.cards) + 1, 'status': 'answered' if body.get('answer') else 'open',
                               'answered_via': body.get('via'), **body})
            return self.cards[-1]
        card = self.cards[int(path.split('/')[3]) - 1]
        if path.endswith('/claim'):
            return {'won': True}
        if card['id'] in self.slow:
            raise TimeoutError('timed out')
        card.update(status='answered', answer=body['answer'], answered_via=body['via'])
        return card

    def hook(self, **ev):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            self.cli.hook_ask(io.StringIO(json.dumps({**self.ev, **ev})))
        return err.getvalue()

    def tap(self, a, b):
        return self.hook(hook_event_name='PostToolUse', tool_response={
            'answers': {'Which logo for A?': a, 'Which logo for B?': b}})

    def test_questions_with_the_same_buttons_each_get_a_card(self):
        self.hook(hook_event_name='PreToolUse')
        self.assertEqual([c['question'] for c in self.cards], ['Which logo for A?', 'Which logo for B?'])

    def test_a_tap_never_answers_the_other_question(self):
        source = 'chat:' + SID + ':tu-1:'
        labels = [{'label': 'Blue'}, {'label': 'Red'}]
        self.cards = [{'id': 1, 'question': 'Which logo for A?', 'options': labels, 'session_id': ASKER, 'source': source + '0',
                       'status': 'answered', 'answer': 'Blue', 'answered_via': 'page', 'answered_at': time.time(),
                       'applied_at': None},  # A was answered on the page before he tapped the dialog
                      {'id': 2, 'question': 'Which logo for B?', 'options': labels, 'session_id': ASKER, 'source': source + '1',
                       'status': 'open'}]
        self.tap('Red', 'Blue')
        self.assertEqual([c['answer'] for c in self.cards], ['Blue', 'Blue'])

    def test_one_answer_that_fails_does_not_lose_the_next(self):
        self.hook(hook_event_name='PreToolUse')
        self.slow = {1}
        self.assertIn('question 1: timed out', self.tap('Red', 'Blue'))
        self.assertEqual(self.cards[1].get('answer'), 'Blue')


if __name__ == '__main__':
    unittest.main()
