"""Facts he states in passing (client/tasks, task 2403): the prompt hook starts a background read of his message, the
Stop hook hands what it found back once (alone or riding on another block), and a read the Stop could not hand on
(late, superseded by a newer prompt, or the hook failed) goes to a saver run of its own, exactly once."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from test_tasks_cli import load_cli

FACTS = ['His home server sits in his bedroom.']


class HookFacts(unittest.TestCase):
    def setUp(self):
        self.cli = load_cli()
        self.cli.FACTS_DIR = tempfile.mkdtemp()
        self.cli.FACTS_WAIT = 0.3
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        patch = mock.patch.dict(os.environ, {'HOME': home.name, 'USERPROFILE': home.name, 'TASKS_HOOKS': '1'})
        patch.start()
        self.addCleanup(patch.stop)
        self.spawned = []
        popen = mock.patch.object(self.cli.subprocess, 'Popen', side_effect=lambda argv, **k: self.spawned.append(argv))
        popen.start()
        self.addCleanup(popen.stop)

    def log(self, *records):
        with tempfile.NamedTemporaryFile('w', suffix='.jsonl', delete=False, encoding='utf-8') as f:
            for r in records:
                f.write(json.dumps(r) + '\n')
        self.addCleanup(os.unlink, f.name)
        return f.name

    @staticmethod
    def his(text):
        return {'type': 'user', 'message': {'role': 'user', 'content': text}}

    @staticmethod
    def tool(name, **inp):
        return {'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': name, 'input': inp}]}}

    def quiet(self, fn, *a):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            fn(*a)
        return out.getvalue(), err.getvalue()

    def prompt(self, text, sid='s1'):
        ev = {'session_id': sid, 'prompt': text, 'transcript_path': self.log(self.his(text)), 'cwd': self.cli.FACTS_DIR}
        with mock.patch.object(self.cli, 'hooks_off', return_value=True), \
                mock.patch.object(self.cli, 'facts_wanted', return_value=True):  # only the facts part runs
            out, _ = self.quiet(self.cli.hook_prompt, io.StringIO(json.dumps(ev)))
        return out

    def read_done(self, sid='s1', facts=FACTS):
        saved = []
        with mock.patch.object(self.cli, 'facts_budget', return_value=True), \
                mock.patch.object(self.cli, 'ask_haiku_facts', return_value=facts), \
                mock.patch.object(self.cli, 'save_late_facts', side_effect=saved.append):
            self.quiet(self.cli.facts_bg, sid)
        return saved

    def stop(self, path, sid='s1', **ev):
        ev = {'session_id': sid, 'transcript_path': path, 'last_assistant_message': 'Ok.', **ev}
        with mock.patch.object(self.cli, 'manual_here', return_value=False), \
                mock.patch.object(self.cli, 'post_ending'), \
                mock.patch.object(self.cli, 'hooks_off', return_value=False), \
                mock.patch.object(self.cli, 'facts_wanted', return_value=True), \
                mock.patch.object(self.cli._StopCheck, 'run', lambda s: s.done()):
            out, _ = self.quiet(self.cli.hook_stop, io.StringIO(json.dumps(ev)))
        return json.loads(out) if out.strip() else None

    def test_a_fact_he_states_comes_back_once_at_stop(self):
        self.prompt('its in my bedroom for now but ill go with ironwolf')
        self.assertEqual(self.spawned[0][-3:], ['hook-facts', '--bg', 's1'])
        self.read_done()
        path = self.log(self.his('its in my bedroom for now but ill go with ironwolf'))
        got = self.stop(path)
        self.assertEqual(got['decision'], 'block')
        self.assertIn('His home server sits in his bedroom.', got['reason'])
        self.assertIn('brain-save', got['reason'])
        self.assertIsNone(self.stop(path))  # handed over once, never twice

    def test_a_read_later_than_the_stop_goes_to_its_own_saver_once(self):
        self.prompt('the box is in my bedroom')
        self.assertIsNone(self.stop(self.log(self.his('the box is in my bedroom'))))  # still pending at Stop
        saved = self.read_done()
        self.assertEqual([r['facts'] for r in saved], [FACTS])
        self.assertTrue(saved[0]['cwd'])

    def test_a_read_that_lands_in_time_goes_back_in_the_session_not_to_a_saver(self):
        self.prompt('the box is in my bedroom')
        self.assertEqual(self.read_done(), [])  # not late: no saver
        self.assertIsNotNone(self.stop(self.log(self.his('the box is in my bedroom'))))

    def test_only_one_of_stop_and_saver_claims_a_read(self):
        rec = {'state': 'done', 'facts': FACTS, 'at': 5}
        self.assertEqual([self.cli.facts_claim('s1', rec) for _ in range(2)], [True, False])
        self.assertTrue(self.cli.facts_claim('s1', {**rec, 'at': 6}))  # the next turn's read is its own

    def test_the_saver_is_capped_a_day(self):
        self.cli.SAVER_DAILY = 1
        runs = []
        with mock.patch.object(self.cli.subprocess, 'run', side_effect=lambda argv, **k: runs.append((argv, k)) or
                               mock.Mock(returncode=0, stdout='{}', stderr='')):
            self.quiet(self.cli.save_late_facts, {'facts': FACTS, 'message': 'x', 'cwd': '/nonexistent'})
            self.quiet(self.cli.save_late_facts, {'facts': FACTS, 'message': 'x', 'cwd': '/nonexistent'})
        self.assertEqual(len(runs), 1)
        argv, kw = runs[0]
        self.assertIn('sonnet', argv)
        self.assertEqual((kw['env']['TASKS_HOOKS'], kw['env']['TASKS_FACTS']), ('0', '0'))  # no loop, even in a test
        self.assertIn(FACTS[0], argv[2])

    def test_facts_ride_on_another_block(self):
        facts = self.cli.StopFacts('s1', {'state': 'done', 'facts': FACTS, 'at': 1})
        check = self.cli._StopCheck({'transcript_path': None}, 's1', 'Plain.', facts=facts)
        out, _ = self.quiet(check.emit, 'Your reply says ✅, but tasks are open.')
        reason = json.loads(out)['reason']
        self.assertIn('tasks are open', reason)
        self.assertIn(FACTS[0], reason)
        out, _ = self.quiet(check.done)
        self.assertEqual(out, '')  # not twice

    def test_a_broken_hub_still_hands_the_facts_back(self):
        self.prompt('the box is in my bedroom')
        self.read_done()
        ev = {'session_id': 's1', 'transcript_path': self.log(self.his('x')), 'last_assistant_message': 'Ok.'}
        with mock.patch.object(self.cli, 'manual_here', return_value=False), \
                mock.patch.object(self.cli, 'post_ending'), \
                mock.patch.object(self.cli, 'hooks_off', return_value=False), \
                mock.patch.object(self.cli, 'facts_wanted', return_value=True), \
                mock.patch.object(self.cli._StopCheck, 'run', side_effect=OSError('hub down')):
            out, err = self.quiet(self.cli.hook_stop, io.StringIO(json.dumps(ev)))
        self.assertIn(FACTS[0], json.loads(out)['reason'])
        self.assertIn('hub down', err)

    def test_a_stop_that_never_handed_its_facts_on_leaves_them_to_the_next_prompt(self):
        self.prompt('the box is in my bedroom')
        self.read_done()
        self.assertIsNotNone(self.cli.facts_due({'session_id': 's1'}))  # read at Stop, then the hook was killed
        with mock.patch.object(self.cli, 'facts_wanted', return_value=True):
            self.prompt('ok whats next')
        saves = [a for a in self.spawned if '--save' in a]
        self.assertEqual(len(saves), 1)
        with open(saves[0][-1], encoding='utf-8') as f:
            self.assertEqual(json.load(f)['facts'], FACTS)
        self.prompt('and again')
        self.assertEqual(len([a for a in self.spawned if '--save' in a]), 1)  # once

    def test_a_read_a_newer_prompt_replaced_goes_to_a_saver(self):
        self.prompt('the box is in my bedroom')
        old = self.cli._facts_read('s1')
        self.prompt('ok')  # he typed again before the read landed
        saved = []
        with mock.patch.object(self.cli, '_facts_read', side_effect=[old, self.cli._facts_read('s1')]), \
                mock.patch.object(self.cli, 'facts_budget', return_value=True), \
                mock.patch.object(self.cli, 'ask_haiku_facts', return_value=FACTS), \
                mock.patch.object(self.cli, 'save_late_facts', side_effect=saved.append):
            self.quiet(self.cli.facts_bg, 's1')
        self.assertEqual([r['facts'] for r in saved], [FACTS])
        self.assertEqual(self.cli._facts_read('s1')['state'], 'none')  # the newer turn's record is untouched

    def test_no_facts_no_block_and_short_or_slash_prompts_spawn_nothing(self):
        self.prompt('[Image #1] the box is in my bedroom now')  # a pasted picture first is still his message
        self.assertEqual(len(self.spawned), 1)
        self.spawned.clear()
        for text in ('ok', '/compact', 'continue', '<task-notification>\n<task-id>b1</task-id> done',
                     '[SYSTEM NOTIFICATION - NOT USER INPUT] the box is in my bedroom',
                     'Another Claude session sent a message: the box is in my bedroom'):
            self.prompt(text)
        self.assertEqual(self.spawned, [])
        self.prompt('how much quieter is it then')
        self.read_done(facts=[])
        self.assertIsNone(self.stop(self.log(self.his('how much quieter is it then'))))

    def test_automations_and_helpers_are_left_alone(self):
        with mock.patch.dict(os.environ, {'TASKS_HOOKS': '0'}):
            self.assertFalse(self.cli.facts_wanted())
        with mock.patch.dict(os.environ, {'TASKS_FACTS': '0', 'TASKS_HOOKS': '1'}):
            self.assertFalse(self.cli.facts_wanted())
        with mock.patch.dict(os.environ, {'TASKS_FACTS': '1', 'TASKS_HOOKS': '0'}):
            self.assertTrue(self.cli.facts_wanted())
        env = {k: v for k, v in os.environ.items() if k not in ('TASKS_HOOKS', 'BEACON_ENDINGS')}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(self.cli, 'hooks_off', return_value=True):
            self.assertFalse(self.cli.facts_wanted())  # an automation's claude -p
            with mock.patch.dict(os.environ, {'BEACON_ENDINGS': '1'}):
                self.assertTrue(self.cli.facts_wanted())  # the dispatcher carrying his answer from the hub

    def test_a_claude_p_run_never_gets_a_block_its_facts_go_to_a_saver(self):
        self.prompt('the box is in my bedroom')
        self.read_done()
        ev = {'session_id': 's1', 'transcript_path': self.log(self.his('x')), 'last_assistant_message': 'Ok.'}
        with mock.patch.object(self.cli, 'manual_here', return_value=False), \
                mock.patch.object(self.cli, 'post_ending'), \
                mock.patch.object(self.cli, 'hooks_off', return_value=True), \
                mock.patch.object(self.cli, 'facts_wanted', return_value=True):
            out, _ = self.quiet(self.cli.hook_stop, io.StringIO(json.dumps(ev)))
        self.assertEqual(out, '')  # the dispatcher's output reaches his phone untouched
        saves = [a for a in self.spawned if '--save' in a]
        self.assertEqual(len(saves), 1)
        with open(saves[0][-1], encoding='utf-8') as f:
            self.assertEqual(json.load(f)['facts'], FACTS)

    def test_the_same_words_again_are_read_once(self):
        self.prompt('check the backup on the box in my bedroom')
        self.read_done(facts=[])
        self.spawned.clear()
        self.prompt('check the backup on the box in my bedroom')  # a /loop tick
        self.assertEqual(self.spawned, [])
        self.prompt('<task-notification>\n<task-id>b1</task-id> done')  # a notification between two ticks
        self.prompt('ok')
        self.prompt('check the backup on the box in my bedroom')
        self.assertEqual(self.spawned, [])
        self.prompt('the box moved to the hall today')
        self.assertEqual(len(self.spawned), 1)

    def test_a_stop_killed_before_it_printed_leaves_its_facts_to_the_watch(self):
        self.prompt('the box is in my bedroom')
        self.read_done()
        self.assertIsNotNone(self.cli.facts_due({'session_id': 's1'}))  # read at Stop, then the hook was killed
        watch = [a for a in self.spawned if '--watch' in a]
        self.assertEqual(len(watch), 1)
        self.cli.FACTS_WATCH = 0
        saved = []
        with mock.patch.object(self.cli, 'save_late_facts', side_effect=saved.append):
            self.cli.facts_watch(*watch[0][-2:])
            self.cli.facts_watch(*watch[0][-2:])
        self.assertEqual([r['facts'] for r in saved], [FACTS])  # once

    def test_the_watch_leaves_a_read_the_stop_handed_back(self):
        self.prompt('the box is in my bedroom')
        self.read_done()
        self.assertIsNotNone(self.stop(self.log(self.his('the box is in my bedroom'))))
        watch = [a for a in self.spawned if '--watch' in a]
        self.cli.FACTS_WATCH = 0
        saved = []
        with mock.patch.object(self.cli, 'save_late_facts', side_effect=saved.append):
            self.cli.facts_watch(*watch[0][-2:])
        self.assertEqual(saved, [])

    def test_the_daily_cap_holds(self):
        self.cli.FACTS_DAILY = 2
        self.assertEqual([self.cli.facts_budget() for _ in range(3)], [True, True, False])


if __name__ == '__main__':
    unittest.main()
