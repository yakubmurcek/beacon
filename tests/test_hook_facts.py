"""Facts he states in passing (client/tasks, task 2403): the prompt hook starts a background read of his message, the
Stop hook hands what it found back once (alone or riding on another block), a read later than the Stop goes to a
saver run of its own, and a turn that already saved something is never nagged."""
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

    def test_a_turn_that_already_saved_is_not_nagged(self):
        self.prompt('the box is in my bedroom')
        self.read_done()
        for saved in (self.tool('Edit', file_path='/home/u/projects/ai-brain/knowledge/me.md'),
                      self.tool('Bash', command='tasks note 12 "the box is in his bedroom"'),
                      self.tool('mcp__gbrain__put_page', slug='x'),
                      self.tool('Bash', command='cd ~/Projects/ai-brain && git add knowledge/me.md && git commit -qm x')):
            with self.subTest(saved['message']['content'][0]['name']):
                self.cli._facts_write('s1', {**self.cli._facts_read('s1'), 'at': id(saved)})  # a fresh turn
                self.assertIsNone(self.stop(self.log(self.his('the box is in my bedroom'), saved)))

    def test_reads_and_project_memory_are_not_a_save(self):
        self.prompt('the box is in my bedroom')
        self.read_done()
        path = self.log(self.his('the box is in my bedroom'),
                        self.tool('Bash', command='ls ~/.claude/projects/x/memory/ 2>/dev/null; cat ai-brain/me.md > /dev/null'),
                        self.tool('Write', file_path='/home/u/.claude/projects/-x/memory/user-box.md'))
        self.assertIsNotNone(self.stop(path))  # one project's memory on one machine: the shared store still lacks it

    def test_a_save_before_his_message_does_not_count(self):
        self.prompt('the box is in my bedroom')
        self.read_done()
        path = self.log(self.tool('Edit', file_path='/x/ai-brain/me.md'), self.his('the box is in my bedroom'),
                        self.tool('Bash', command='ls'))
        self.assertIsNotNone(self.stop(path))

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
        self.assertEqual(kw['env']['TASKS_HOOKS'], '0')  # its own hooks stay off: no loop
        self.assertIn(FACTS[0], argv[2])

    def test_facts_ride_on_another_block(self):
        check = self.cli._StopCheck({'transcript_path': None}, 's1', 'Plain.', facts='FACTS HERE')
        out, _ = self.quiet(check.emit, 'Your reply says ✅, but tasks are open.')
        reason = json.loads(out)['reason']
        self.assertIn('tasks are open', reason)
        self.assertIn('FACTS HERE', reason)
        out, _ = self.quiet(check.done)
        self.assertEqual(out, '')  # not twice

    def test_no_facts_no_block_and_short_or_slash_prompts_spawn_nothing(self):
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

    def test_a_newer_prompt_wins_over_an_older_read(self):
        self.prompt('the box is in my bedroom')
        old = self.cli._facts_read('s1')
        self.prompt('and I bought the IronWolf')
        with mock.patch.object(self.cli, '_facts_read', side_effect=[old, self.cli._facts_read('s1')]), \
                mock.patch.object(self.cli, 'facts_budget', return_value=True), \
                mock.patch.object(self.cli, 'ask_haiku_facts', return_value=FACTS):
            self.quiet(self.cli.facts_bg, 's1')
        self.assertEqual(self.cli._facts_read('s1')['state'], 'pending')

    def test_the_daily_cap_holds(self):
        self.cli.FACTS_DAILY = 2
        self.assertEqual([self.cli.facts_budget() for _ in range(3)], [True, True, False])


if __name__ == '__main__':
    unittest.main()
