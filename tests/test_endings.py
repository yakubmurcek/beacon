"""Endings (task 1857): every session's last reply is one card in the feed; a tap goes back into the session."""
import importlib.machinery
import importlib.util
import json
import os
os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')  # the example settings, never the box's own
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tasks import ROOT, LiveHub  # noqa: E402
from store import Store  # noqa: E402
from tasks import Tasks  # noqa: E402
from questions import Questions  # noqa: E402
from endings import Endings, state_of, strip_mark  # noqa: E402


def load(name, path):
    spec = importlib.util.spec_from_loader(name, importlib.machinery.SourceFileLoader(name, path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cli = load('tasks_cli_endings', os.path.join(ROOT, 'client', 'tasks'))
HUB_KEY, BAD_KEY = 'tok', 'wrong'  # what LiveHub's hub accepts from an agent, and what it refuses


class EndingsStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, 'u.db'))
        self.tasks = Tasks(self.store)
        self.qs = Questions(self.store, self.tasks)
        self.e = Endings(self.store, self.qs)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_line_of_stars_is_read_at_once(self):
        """`**` could be read two ways, so 36 stars took over three seconds and each one more made it worse."""
        began = time.process_time()
        cli.NEXT_LEAD.search('*' * 36 + 'x')
        self.assertLess(time.process_time() - began, 1)
        self.assertEqual(cli.NEXT_LEAD.sub('', '- **Next step: ship it'), 'ship it')

    def test_the_mark_is_the_state(self):
        self.assertEqual([state_of(x) for x in ('✅ Done', '⚠️ Not yet', '❓ Need you', '**✅ Done**', 'Just chat')],
                         ['done', 'stuck', 'needs', 'done', 'done'])
        self.assertEqual(strip_mark('⚠️ **Not yet**: tests fail'), 'Not yet: tests fail')

    def test_one_card_per_session_and_a_new_reply_brings_it_back(self):
        a = self.e.post({'session_id': 'abc', 'line': '✅ Site live', 'next': 'open it', 'actions': ['Go ahead']})
        self.assertEqual((a['session_id'], a['state'], a['line'], a['actions']), ('Claude Code:abc', 'done', 'Site live', ['Go ahead']))
        self.e.clear(a['id'])
        self.assertEqual(self.e.feed(), [])
        self.e.post({'session_id': 'abc', 'line': '✅ Site live', 'next': 'open it', 'actions': ['Go ahead']})  # the same reply again (a block, a re-stop): stays cleared
        self.assertEqual(self.e.feed(), [])
        b = self.e.post({'session_id': 'abc', 'line': '⚠️ Deploy failed'})
        self.assertEqual(b['id'], a['id'])
        self.assertEqual([(x['state'], x['line']) for x in self.e.feed()], [('stuck', 'Deploy failed')])

    def test_the_backstop_never_overwrites_the_hook(self):
        self.e.post({'session_id': 'abc', 'line': '✅ Site live'})
        got = self.e.post({'session_id': 'abc', 'line': '⚠️ guessed', 'source': 'backstop'})
        self.assertEqual(got['line'], 'Site live')  # the job is told what stands
        self.assertEqual(self.e.feed()[0]['line'], 'Site live')

    def test_the_feed_never_carries_the_replys_words_or_folder(self):
        self.e.post({'session_id': 'abc', 'line': '✅ Site live', 'reply': 'the whole private reply', 'cwd': '/home/me/secret'})
        card, = self.e.feed()  # any device on the network may read the feed
        self.assertEqual(self.e.get(card['id'])['reply'], 'the whole private reply')  # kept for a tap's run
        self.assertEqual({'reply', 'cwd'} & set(card), set())
        self.assertNotIn('private', json.dumps(card))

    def test_a_needs_card_is_the_open_decision_and_goes_once_answered(self):
        self.e.post({'session_id': 'abc', 'line': '❓ Merge it?'})
        q = self.qs.create({'question': 'Merge it?', 'options': ['Yes', 'No'], 'session_id': 'Claude Code:abc'})
        self.assertEqual(self.e.feed()[0]['open_question'], q['id'])  # the page shows the decision, not this
        self.qs.answer(q['id'], {'answer': 'Yes'})
        self.assertEqual(self.e.feed(), [])

    def test_needs_and_stuck_are_deck_cards(self):
        a = self.e.post({'session_id': 'abc', 'line': '⚠️ Build fails', 'next': 'retry with the old Node', 'actions': ['Retry']})
        [q] = self.qs.list('open')
        self.assertEqual((q['kind'], q['session_id'], q['default_answer']), ('ending', 'Claude Code:abc', 'Retry'))
        self.assertIn('retry with the old Node', q['context'])
        self.e.post({'session_id': 'abc', 'line': '⚠️ Build fails', 'next': 'retry with the old Node', 'actions': ['Retry']})
        self.assertEqual([x['id'] for x in self.qs.list('open')], [q['id']])  # a re-stop deals no second card
        self.qs.withdraw(q['id'], 'dismissed by him: not needed')
        self.e.post({'session_id': 'abc', 'line': '⚠️ Build fails', 'next': 'retry with the old Node', 'actions': ['Retry']})
        self.assertEqual(self.qs.list('open'), [])  # ...nor brings back one he dropped
        self.e.post({'session_id': 'abc', 'line': '❓ Use Node 20?', 'title': 'Build fix'})
        [n] = self.qs.list('open')
        self.assertEqual((n['question'], n['options'], n['default_answer']), ('Use Node 20?', [], None))  # no made-up button
        self.assertIn('Build fix', n['context'])
        self.e.post({'session_id': 'abc', 'line': '✅ Fixed it myself'})
        self.assertEqual(self.qs.list('open'), [])  # the next reply settles it
        self.e.post({'session_id': 'def', 'line': '✅ Shipped'})
        self.assertEqual(self.qs.list('open'), [])  # done is never a card
        self.assertEqual(self.e.get(a['id'])['state'], 'done')

    def test_a_decision_the_session_files_replaces_its_card(self):
        self.e.post({'session_id': 'abc', 'line': '❓ Merge it?'})
        q = self.qs.create({'question': 'Merge the one-pile change?', 'options': ['Yes', 'No'], 'session_id': 'Claude Code:abc'})
        self.assertEqual([x['id'] for x in self.qs.list('open')], [q['id']])
        self.e.post({'session_id': 'abc', 'line': '❓ Merge it, really?'})
        self.assertEqual([x['id'] for x in self.qs.list('open')], [q['id']])  # its own decision stands alone

    def test_a_not_yet_reply_without_buttons_is_no_card(self):
        self.e.post({'session_id': 'abc', 'line': '⚠️ Keeping the key for now', 'next': 'tell me once you renew'})
        self.assertEqual(self.qs.list('open'), [])  # a status, not a decision: it stays in the log
        self.assertEqual([x['state'] for x in self.e.feed()], ['stuck'])

    def test_a_backstop_guess_or_a_stand_in_button_is_no_card(self):
        self.e.post({'session_id': 'abc', 'line': '❓ Needs spend details to continue', 'source': 'backstop'})
        self.e.post({'session_id': 'def', 'line': '⚠️ Keeping the key', 'next': 'tell me', 'actions': ['Go ahead']})
        self.assertEqual(self.qs.list('open'), [])

    def test_the_card_carries_the_reply_as_its_why(self):
        self.e.post({'session_id': 'abc', 'line': '❓ Spend cap for the ads?',
                     'reply': '❓ Spend cap for the ads?\n- The campaign stops at 0 Robux\n👉 Next: say a cap'})
        [q] = self.qs.list('open')
        self.assertIn('The campaign stops at 0 Robux', q['context'])

    def test_a_needs_reply_is_reworded_into_a_decision(self):
        asked = []
        def model(prompt):
            asked.append(prompt)
            return {'question': 'Stop agents offering a "not yet" button?', 'pick': 'Build it',
                    'options': [{'label': 'Build it', 'detail': 'agents use Later instead'}, {'label': 'Leave it'}],
                    'why': ['A "not yet" tap starts a whole new session for nothing']}
        e = Endings(self.store, self.qs, model=model)
        e.post({'session_id': 'abc', 'line': '❓ Yes, I agree: build it?', 'title': 'Decisions polish',
                'reply': '❓ Yes, I agree: build it?\n- a tap wastes a run\n👉 Next: reply udělej'})
        for _ in range(200):
            if (opened := self.qs.list('open')):
                break
            time.sleep(0.02)
        [q] = opened  # one card, born reworded: never a plain one first
        self.assertEqual((q['question'], [o['label'] for o in q['options']], q['default_answer']),
                         ('Stop agents offering a "not yet" button?', ['Build it', 'Leave it'], 'Build it'))
        self.assertIn('starts a whole new session', q['context'])
        self.assertIn('a tap wastes a run', asked[0])
        self.assertEqual(q['lint'], [])
        self.assertEqual(len(self.qs.list('all')), 1)

    def test_a_failed_rewording_leaves_the_plain_card(self):
        e = Endings(self.store, self.qs, model=lambda p: None)
        a = self.e.post({'session_id': 'abc', 'line': '❓ Which logo?', 'reply': '❓ Which logo?\nthe blue or the red'})
        with self.store.connect() as con:
            con.execute('DELETE FROM questions')
        e.reword_then_card(a, e.source_of(a))
        [q] = self.qs.list('open')
        self.assertEqual((q['question'], q['context'].split('\n\n')[0]), ('Which logo?', 'the blue or the red'))

    def test_a_newer_reply_while_the_model_reads_gets_no_old_card(self):
        e = Endings(self.store, self.qs, model=lambda p: {'question': 'Which logo?', 'options': [{'label': 'Blue'}]})
        a = self.e.post({'session_id': 'abc', 'line': '❓ Which logo?', 'reply': '❓ Which logo?\nblue or red'})
        old_src = e.source_of(a)
        with self.store.connect() as con:
            con.execute('DELETE FROM questions')
        self.e.post({'session_id': 'abc', 'line': '✅ Went with blue', 'reply': '✅ Went with blue'})
        self.assertIsNone(e.reword_then_card(a, old_src))
        self.assertEqual(self.qs.list('open'), [])

    def test_cards_from_the_older_rule_are_rebuilt_once(self):
        a = self.e.post({'session_id': 'abc', 'line': '⚠️ Keeping the key', 'actions': ['Drop it']})
        self.e.post({'session_id': 'def', 'line': '❓ Which logo?', 'title': 'Logo'})
        with self.store.connect() as con:  # as the older rule dealt them: no rule mark, made-up button, title prefix
            con.execute("UPDATE endings SET actions = '[]' WHERE id = ?", (a['id'],))
            con.execute("UPDATE questions SET source = 'ending-card:' || substr(source, 13, instr(substr(source, 13), ':')) "
                        "|| 'abcdef123456', question = 'Logo: Which logo?'")
        Endings(self.store, self.qs)
        [q] = self.qs.list('open')
        self.assertEqual((q['question'], q['session_id']), ('Which logo?', 'Claude Code:def'))
        Endings(self.store, self.qs)
        self.assertEqual([x['id'] for x in self.qs.list('open')], [q['id']])  # once, not every start

    def test_old_cards_join_the_deck_when_the_hub_starts(self):
        bare = Endings(self.store, None)
        bare.post({'session_id': 'abc', 'line': '⚠️ Deploy failed', 'actions': ['Retry']})
        self.assertEqual(self.qs.list('open'), [])
        Endings(self.store, self.qs)
        self.assertEqual([x['kind'] for x in self.qs.list('open')], ['ending'])

    def test_a_hub_start_leaves_an_old_reply_off_the_deck(self):
        bare = Endings(self.store, None)
        a = bare.post({'session_id': 'abc', 'line': '❓ Remove the not-yet button?'})
        with self.store.connect() as con:  # a reply from yesterday, its work shipped by another session since
            con.execute('UPDATE endings SET updated_at = updated_at - 17 * 3600 WHERE id = ?', (a['id'],))
        Endings(self.store, self.qs)
        self.assertEqual(self.qs.list('open'), [])

    def test_a_tap_is_an_answer_the_dispatcher_takes(self):
        a = self.e.post({'session_id': 'abc', 'line': '✅ Built it', 'next': 'deploy', 'actions': ['Deploy it'], 'project': 'beacon'})
        out = self.e.act(a['id'], 'Deploy it')
        q = out['question']
        self.assertEqual((q['kind'], q['status'], q['answer'], q['session_id'], q['answered_via']),
                         ('ending', 'answered', 'Deploy it', 'Claude Code:abc', 'page'))
        self.assertIsNone(q['applied_at'])  # pending: answer-dispatcher claims it
        self.assertIn('deploy', q['context'])
        self.assertEqual(self.e.feed(), [])
        again = self.e.act(a['id'], 'Deploy it')  # a double tap files nothing twice
        self.assertEqual(again['question']['id'], q['id'])
        pending = self.qs.list('answered', pending=True)
        self.assertEqual([x['id'] for x in pending], [q['id']])

    def test_a_card_answered_on_the_deck_leaves_no_second_button(self):
        self.e.post({'session_id': 'abc', 'line': '❓ Ship the build to TestFlight?', 'actions': ['Ship it', 'Not now']})
        q = self.qs.list('open')[0]
        self.qs.answer(q['id'], {'answer': 'Ship it'})  # on Decisions, not through the card's own tap
        self.assertEqual(self.e.feed(), [])  # nothing left to tap: a second tap would carry it out twice

    def test_his_own_words_are_the_answer(self):
        a = self.e.post({'session_id': 'abc', 'line': '❓ Build it?', 'actions': ['Go ahead']})
        q = self.e.act(a['id'], None, words='Yes, but keep the old button for a week')['question']
        self.assertEqual((q['status'], q['answer'], q['options']),
                         ('answered', 'Yes, but keep the old button for a week', [{'label': 'Go ahead'}]))
        self.assertIn('own words', q['context'])
        b = self.e.post({'session_id': 'def', 'line': '⚠️ Stuck'})  # no buttons at all: still answerable
        self.assertEqual(self.e.act(b['id'], '', words='try the other port')['question']['answer'], 'try the other port')
        with self.assertRaises(ValueError):
            self.e.act(self.e.post({'session_id': 'ghi', 'line': '✅ x'})['id'], '', words='   ')

    def test_a_machine_outside_beacon_gets_no_card_and_no_backstop(self):
        now = time.time()
        self.e.saw('laptop', self.store.clean_live([  # config.example.json: the laptop is manual
            {'id': 'm', 'agent': 'Claude Code', 'state': 'waiting', 'doing': '⚠️ exploring', 'last': now - 600}]))
        self.assertEqual(self.e.missed(), [])
        self.assertIn('skipped', self.e.post({'session_id': 'm', 'line': '❓ Which one?', 'machine': 'laptop'}))
        self.assertEqual((self.e.feed(), self.qs.list('open')), ([], []))

    def test_missed_turns_for_the_backstop(self):
        now = time.time()
        self.e.saw('devbox', self.store.clean_live([
            {'id': 'a', 'agent': 'Claude Code', 'state': 'waiting', 'doing': '✅ did a', 'last': now - 600},
            {'id': 'b', 'agent': 'Claude Code', 'state': 'waiting', 'doing': '⚠️ b stuck', 'last': now - 600},
            {'id': 'c', 'agent': 'Claude Code', 'state': 'working', 'doing': 'Editing x', 'last': now},
            {'id': 'd', 'agent': 'Claude Code', 'state': 'waiting', 'doing': '✅ old', 'last': now - 3 * 86400},
        ]))
        self.e.post({'session_id': 'a', 'line': '✅ did a'})
        self.assertEqual([m['session_id'] for m in self.e.missed()], ['Claude Code:b'])

    def test_a_new_turn_with_the_same_line_is_a_new_card(self):
        a = self.e.post({'session_id': 'abc', 'line': '✅ Done.', 'next': 'deploy', 'reply': '✅ Done.\nnext: deploy'})
        self.e.act(a['id'], 'Go ahead')
        b = self.e.post({'session_id': 'abc', 'line': '✅ Done.', 'next': 'check it', 'reply': '✅ Done.\nnext: check it'})
        self.assertEqual((b['cleared_at'], b['acted'], b['question_id']), (None, None, None))
        self.assertEqual(self.e.act(b['id'], 'Go ahead')['question']['answer'], 'Go ahead')
        self.assertEqual(len(self.qs.list('answered', kind='ending')), 2)

    def test_the_backstop_fills_a_turn_the_hook_missed(self):
        self.e.post({'session_id': 'abc', 'line': '✅ A'})
        later = time.time() + 1000
        self.e.saw('devbox', self.store.clean_live([{'id': 'abc', 'agent': 'Claude Code', 'state': 'waiting', 'doing': '⚠️ B', 'last': later}]))
        self.assertEqual([m['session_id'] for m in self.e.missed()], ['Claude Code:abc'])
        self.assertEqual(self.e.post({'session_id': 'abc', 'line': '⚠️ B', 'source': 'backstop'})['line'], 'B')

    def test_a_tap_never_copies_the_reply(self):
        a = self.e.post({'session_id': 'abc', 'line': '✅ Built', 'next': 'deploy', 'reply': 'SECRET-ish reply body'})
        q = self.e.act(a['id'], 'Go ahead')['question']
        self.assertNotIn('SECRET', q['context'])
        self.assertNotIn('SECRET', json.dumps(self.tasks.get(q['task_id'])))

    def test_clear_all_done(self):
        for s in ('a', 'b'):
            self.e.post({'session_id': s, 'line': '✅ ok'})
        self.e.post({'session_id': 'c', 'line': '⚠️ no'})
        ids = [x['id'] for x in self.e.feed() if x['state'] == 'done']
        self.assertEqual(self.e.clear(ids=ids), {'cleared': 2})
        self.assertEqual([x['state'] for x in self.e.feed()], ['stuck'])

    CLAIMS = json.dumps({'claims': [{'page': 'Start small', 'ok': True},
                                    {'page': '3 tips', 'ok': False, 'why': 'number: 5 in the note'}]}, indent=1)
    IN_WORDS = ('2 claims, 1 not ok: number: 5 in the note', None, [])

    def json_reply(self, sid, reply, **kw):
        """As the Stop hook posts a job's JSON reply: its first line, its last as the next step, the stand-in button."""
        rows = reply.splitlines()
        return self.e.post({'session_id': sid, 'line': rows[0], 'next': rows[-1], 'actions': ['Go ahead'], 'reply': reply, **kw})

    def test_a_json_reply_is_told_in_words(self):
        e = self.json_reply('j', self.CLAIMS)
        self.assertEqual((e['line'], e['next'], e['actions']), self.IN_WORDS)
        q = self.e.act(e['id'], None, words='ok')['question']
        self.assertEqual(q['question'], f'Session: {self.IN_WORDS[0]}')

    def test_a_stored_json_row_reads_as_words_and_stays_as_it_was(self):
        e = self.e.post({'session_id': 'j', 'line': 'x', 'reply': self.CLAIMS})
        with self.store.connect() as con:  # as the hub wrote it before
            con.execute("UPDATE endings SET line = '{', next = '}', actions = '[\"Go ahead\"]'")
        shown = self.e.feed()[0]
        self.assertEqual((shown['line'], shown['next'], shown['actions']), self.IN_WORDS)
        self.assertEqual(self.e.get(e['id'])['line'], '{')
        self.e.clear(e['id'])
        self.json_reply('j', self.CLAIMS)  # the same reply again keeps his "Got it"
        self.assertEqual(self.e.feed(), [])

    def test_words_of_any_json(self):
        for text, want in ((self.CLAIMS[:60], 'A list of claims: Start small'), ('{"claims": [', 'A list of claims'),
                           ('{', 'Sent back data, with no words in it'),
                           ('```json\n{"summary": "All good", "n": 2}\n```', 'All good'),
                           ('{"rows": 3, "failed": 0}', 'rows: 3, failed: 0'),
                           ('[{"title": "A"}]', '1 item: A'), ('{"claims": [{"ok": true}]}', '1 claim, all ok'),
                           ('Done.', None), ('[x] all done', None), ('[ ] left', None),
                           ('[the page](http://x) is live', None), ('', None)):
            with self.subTest(text=text):
                self.assertEqual(sys.modules['endings'].data_words(text), want)


class EndingsServerTest(LiveHub, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.server.Handler.endings = Endings(self.server.Handler.store, self.server.Handler.questions)

    def tearDown(self):
        self.server.Handler.endings = None
        super().tearDown()

    def test_post_read_act(self):
        self.assertEqual(self.call('/api/endings', {'session_id': 'x', 'line': '✅ a'})[0], 401)
        code, e = self.call('/api/endings', {'session_id': 'x', 'line': '✅ Shipped', 'actions': ['Go ahead']},
                            {'Authorization': 'Bearer tok'})
        self.assertEqual(code, 201)
        code, out = self.call('/api/endings', headers=self.me())
        self.assertEqual([x['line'] for x in out['endings']], ['Shipped'])
        code, out = self.call(f"/api/endings/{e['id']}/act", {'label': 'Go ahead'}, self.me())
        self.assertEqual((code, out['question']['answered_via']), (200, 'page'))
        self.assertEqual(self.call('/api/endings')[1]['endings'], [])


class HookEndingDeliveryTest(LiveHub, unittest.TestCase):
    """The Stop hook's card gets through: a miss is queued and tried again, the newest reply wins (task 1899)."""

    def setUp(self):
        super().setUp()
        self.server.Handler.endings = Endings(self.server.Handler.store, self.server.Handler.questions)
        self.env = {k: os.environ.get(k) for k in ('TASKS_TOKEN', 'HOME', 'TASKS_HOOKS')}
        self.home = tempfile.TemporaryDirectory()
        os.environ.update({'TASKS_TOKEN': HUB_KEY, 'HOME': self.home.name, 'TASKS_HOOKS': '1'})
        self.cli_saved = (cli.URL, cli.quick, cli.retry_ending_later, cli.ENDING_WAIT)
        cli.URL = self.base
        self.later = []
        cli.retry_ending_later = self.later.append  # the detached helper, run by hand below

    def tearDown(self):
        cli.URL, cli.quick, cli.retry_ending_later, cli.ENDING_WAIT = self.cli_saved
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.home.cleanup()
        self.server.Handler.endings = None
        super().tearDown()

    def lines(self):
        return [(e['session_id'], e['line']) for e in self.server.Handler.endings.feed(include_cleared=True)]

    def stop(self, reply, sid='s1'):
        cli.post_ending({'session_id': sid, 'cwd': self.home.name}, reply)

    def hub_down(self, times):
        real, left = self.cli_saved[1], [times]

        def quick(path, body=None, timeout=3):
            if path == '/api/endings' and body is not None and left[0]:
                left[0] -= 1
                raise ConnectionRefusedError('the hub is restarting')
            return real(path, body, timeout)
        cli.quick = quick

    def test_a_reply_is_posted_inside_the_hook(self):
        self.stop('✅ Shipped.')
        self.assertEqual(self.lines(), [('Claude Code:s1', 'Shipped.')])
        self.assertEqual(self.later, [])
        self.assertTrue(cli.ending_sent('s1'))

    def test_a_missed_post_is_retried_in_the_background(self):
        self.hub_down(2)
        self.stop('⚠️ Tests fail.')
        self.assertEqual((self.lines(), self.later), ([], ['s1']))  # not on the hub, handed to the helper
        self.assertTrue(cli.retry_ending('s1', waits=(0, 0)))  # its second try gets through
        self.assertEqual(self.lines(), [('Claude Code:s1', 'Tests fail.')])
        self.assertTrue(cli.retry_ending('s1', waits=()))  # nothing left: no second post
        self.assertEqual(len(self.lines()), 1)

    def test_the_helper_gives_up_and_leaves_it_queued(self):
        self.hub_down(99)
        self.stop('✅ Done.')
        self.assertFalse(cli.retry_ending('s1', waits=(0,)))
        self.assertFalse(cli.ending_sent('s1'))

    def test_a_late_retry_posts_the_newest_reply_not_the_one_it_was_started_for(self):
        self.hub_down(1)
        self.stop('⚠️ First reply.')
        self.stop('✅ Second reply.')  # the hub is back: the next turn's card lands
        self.assertEqual(self.lines(), [('Claude Code:s1', 'Second reply.')])
        self.assertTrue(cli.retry_ending('s1', waits=()))  # the first turn's helper wakes up late
        self.assertEqual(self.lines(), [('Claude Code:s1', 'Second reply.')])

    def test_a_reply_queued_while_an_older_one_is_on_its_way_is_sent_next(self):
        self.hub_down(99)
        self.stop('⚠️ First reply.')
        real = self.cli_saved[1]

        def quick(path, body=None, timeout=3):  # the next turn ends while the first post is in flight
            out = real(path, body, timeout)
            if body and body.get('line') == '⚠️ First reply.':
                cli.queue_ending('s1', {**body, 'line': '✅ Second reply.', 'reply': '✅ Second reply.'})
            return out
        cli.quick = quick
        self.assertFalse(cli.send_ending('s1'))  # posted the old one, but a newer one is waiting
        self.assertTrue(cli.send_ending('s1'))
        self.assertEqual(self.lines(), [('Claude Code:s1', 'Second reply.')])

    def test_an_old_reply_that_lands_after_the_newer_one_is_put_right(self):
        self.hub_down(99)
        self.stop('⚠️ First reply.')
        real = self.cli_saved[1]

        def quick(path, body=None, timeout=3):  # the next turn's hook queues and posts while the old post is in flight
            if body and body.get('line') == '⚠️ First reply.':
                cli.queue_ending('s1', {**body, 'line': '✅ Second reply.', 'reply': '✅ Second reply.'})
                cli.quick = real
                self.assertTrue(cli.send_ending('s1'))
            return real(path, body, timeout)
        cli.quick = quick
        self.assertTrue(cli.retry_ending('s1', waits=(0,)))  # the old one landed last: the newest goes again
        self.assertEqual(self.lines(), [('Claude Code:s1', 'Second reply.')])

    def test_a_failed_vault_lookup_is_looked_up_again_on_the_next_try(self):
        del os.environ['TASKS_TOKEN']
        run, vault = cli.subprocess.run, ['']

        def fake_run(cmd, *a, **kw):
            if list(cmd[:2]) == ['secrets', 'get']:
                return type('R', (), {'stdout': vault[0]})()
            return run(cmd, *a, **kw)
        cli.subprocess.run = fake_run
        try:
            cli._vault = None
            self.stop('✅ Shipped.')  # the vault gave nothing: refused by the hub, kept
            self.assertEqual((self.lines(), self.later), ([], ['s1']))
            vault[0] = HUB_KEY
            self.assertTrue(cli.retry_ending('s1', waits=(0,)))  # refused once more, looks the vault up, gets through
        finally:
            cli.subprocess.run, cli._vault = run, None
        self.assertEqual(self.lines(), [('Claude Code:s1', 'Shipped.')])

    def test_a_slow_token_lookup_never_holds_the_hook(self):
        cli.ENDING_WAIT = 0.2
        real, gate = self.cli_saved[1], __import__('threading').Event()

        def quick(path, body=None, timeout=3):
            if path == '/api/endings' and body is not None:
                gate.wait(5)  # the vault lookup hangs
            return real(path, body, timeout)
        cli.quick = quick
        t = time.monotonic()
        self.stop('✅ Shipped.')
        self.assertLess(time.monotonic() - t, 2)
        self.assertEqual(self.later, ['s1'])
        gate.set()
        for _ in range(100):  # the hook's own try lands once the lookup returns (while the test's home still stands)
            if cli.ending_sent('s1'):
                break
            time.sleep(0.05)
        self.assertEqual(self.lines(), [('Claude Code:s1', 'Shipped.')])

    def test_a_token_that_was_not_found_is_tried_again_not_dropped(self):
        os.environ['TASKS_TOKEN'] = BAD_KEY
        self.stop('✅ Shipped.')
        self.assertEqual((self.lines(), self.later), ([], ['s1']))
        os.environ['TASKS_TOKEN'] = HUB_KEY
        self.assertTrue(cli.retry_ending('s1', waits=()))
        self.assertEqual(self.lines(), [('Claude Code:s1', 'Shipped.')])

    def test_the_helper_runs_from_the_command_line(self):
        self.hub_down(1)
        self.stop('✅ Shipped.')
        cli.quick = self.cli_saved[1]
        cli.main(['hook-stop', '--post', 's1'])
        self.assertEqual(self.lines(), [('Claude Code:s1', 'Shipped.')])


class HookEndingTest(unittest.TestCase):
    def test_first_line_next_step_and_button(self):
        self.assertEqual(cli.ending_of('✅ **Done**: [feed](http://x) live.\n\nmore\n\n👉 Next step: open it on your phone'),
                         ('✅ Done: feed live.', 'open it on your phone', ['Go ahead']))
        self.assertEqual(cli.ending_of('⚠️ Not yet\n**Next:** I fix it', ['Fix now', 'Later']),
                         ('⚠️ Not yet', 'I fix it', ['Fix now', 'Later']))
        self.assertEqual(cli.ending_of('Just chat.'), ('Just chat.', None, []))
        self.assertIsNone(cli.ending_of('  \n'))

    def test_a_job_on_a_box_without_ps_posts_no_card(self):
        """Windows has no `ps`, so every job's `claude -p` there counted as a session he talks to (108 cards, 2026-12-26)."""
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ), \
                mock.patch.object(cli.subprocess, 'run', side_effect=FileNotFoundError('ps')):
            for k in ('TASKS_HOOKS', 'BEACON_ENDINGS'):
                os.environ.pop(k, None)
            for entry, wanted in (('sdk-cli', False), ('remote-control', True), ('claude-desktop', True), (None, True)):
                log = os.path.join(d, f'{entry}.jsonl')
                with open(log, 'w', encoding='utf-8') as f:
                    rows = [{'entrypoint': 'cli'}, {'entrypoint': entry, 'text': 'says "entrypoint":"sdk-cli"'}]
                    f.write('\n'.join(json.dumps(r, separators=(',', ':')) for r in rows if entry))
                ev = {'session_id': 's', 'transcript_path': log}
                with self.subTest(entry=entry):
                    self.assertEqual(cli._ending_wanted(ev, '✅ Done'), wanted)
            self.assertTrue(cli._ending_wanted({'session_id': 's'}, '✅ Done'))  # no log to ask
            os.environ['BEACON_ENDINGS'] = '1'  # answer-dispatcher's runs keep their card
            ev = {'session_id': 's', 'transcript_path': os.path.join(d, 'sdk-cli.jsonl')}
            self.assertTrue(cli._ending_wanted(ev, '✅ Done'))


if __name__ == '__main__':
    unittest.main()
