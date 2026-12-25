"""The one agent policy (client/agentrun.py, task 2043): every launcher takes its claude flags from it."""
import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
import unittest.mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location('agentrun', os.path.join(ROOT, 'client', 'agentrun.py'))
agentrun = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agentrun)

LAUNCHERS = ('task-agent', 'answer-dispatcher', 'beacon-agent')


def starts(src):
    """Every `[CLAUDE, ...]` command in a launcher's source, to its closing bracket."""
    out = []
    for m in re.finditer(r'\[CLAUDE,', src):
        depth, i = 0, m.start()
        while True:
            depth += {'[': 1, ']': -1}.get(src[i], 0)
            if depth == 0:
                break
            i += 1
        out.append(src[m.start():i + 1])
    return out
# The only claude calls outside the policy: plain model one-shots with nothing loaded and no tools, never agents
# (task-agent's router and its login refresh).
ONE_SHOTS = 2


class PolicyTest(unittest.TestCase):
    def test_every_trigger_is_capped_or_says_why_not(self):
        for name, p in agentrun.POLICY.items():
            self.assertIn(p['mode'], ('auto', 'bypassPermissions', 'default'), name)
            if name != 'live':  # --max-budget-usd needs --print: a live chat is held by the live cap and idle reap
                self.assertTrue(p.get('budget'), name)
                self.assertIn('--max-budget-usd', agentrun.flags(name), name)
        self.assertNotIn('--max-budget-usd', agentrun.flags('live', printed=False))

    def test_every_agent_runs_at_medium_effort_unless_its_repo_pins_one(self):
        for name in agentrun.POLICY:
            f = agentrun.flags(name)
            self.assertEqual(f.count('--effort'), 1, name)
            self.assertEqual(f[f.index('--effort') + 1], 'medium', name)
        f = agentrun.flags('repo', effort='high')
        self.assertEqual(f[f.index('--effort') + 1], 'high')

    def test_every_agent_names_its_model_opus_unless_picked_and_never_fable(self):
        for name in agentrun.POLICY:
            f = agentrun.flags(name)
            self.assertEqual(f.count('--model'), 1, name)
            self.assertEqual(f[f.index('--model') + 1], agentrun.POLICY[name].get('model') or 'opus', name)
        f = agentrun.flags('repo', model='sonnet')
        self.assertEqual(f[f.index('--model') + 1], 'sonnet')
        for fable in ('fable', 'claude-fable-5-2', 'Fable'):
            f = agentrun.flags('task', model=fable)
            self.assertEqual(f[f.index('--model') + 1], 'opus', fable)
        old = agentrun.MODEL
        agentrun.MODEL = 'claude-fable-5-2'
        try:
            f = agentrun.flags('task')
            self.assertEqual(f[f.index('--model') + 1], 'opus')
        finally:
            agentrun.MODEL = old

    def test_no_agent_can_send_mail_or_invites_in_his_name(self):
        for name in agentrun.POLICY:
            for printed in (True, False):
                f = agentrun.flags(name, printed=printed)
                off = f[f.index('--disallowedTools') + 1].split(',')
                for tool in ('mcp__claude_ai_Gmail__send_message', 'mcp__claude_ai_Gmail__reply',
                             'mcp__claude_ai_Gmail__forward', 'mcp__claude_ai_Google_Calendar__create_event'):
                    self.assertIn(tool, off, name)
                self.assertNotIn('mcp__claude_ai_Gmail__create_draft', off)  # a draft is shown to him, never sent

    def test_answer_runs_are_capped_in_money_and_turns(self):
        f = agentrun.flags('answer')
        self.assertEqual(f[f.index('--max-turns') + 1], '80')
        self.assertEqual(f[f.index('--max-budget-usd') + 1], f"{agentrun.USD:g}")

    def test_a_repo_run_loads_only_the_repo_and_his_core_rules(self):
        f = agentrun.flags('repo')
        self.assertEqual(f[f.index('--setting-sources') + 1], 'project')
        self.assertIn('--strict-mcp-config', f)
        self.assertIn('--no-chrome', f)
        if agentrun.core_rules():
            self.assertEqual(f[f.index('--append-system-prompt') + 1], agentrun.core_rules())

    def test_the_reviewer_sees_nothing_but_what_it_is_given(self):
        f = agentrun.flags('review')
        self.assertEqual(f[f.index('--setting-sources') + 1], '')
        self.assertEqual(f[f.index('--tools') + 1], '')
        self.assertEqual(f[f.index('--model') + 1], 'sonnet')


class GateTest(unittest.TestCase):
    def gate(self, reviewer, code=0, diff='+x', gh_code=0):
        """merge_gate with this reviewer output; the comments it left on the PR are in self.said."""
        self.said = []
        def run(cmd, **k):
            out = reviewer
            if cmd[0] == 'gh':
                out = json.dumps({'statusCheckRollup': []}) if 'statusCheckRollup' in cmd else diff if 'diff' in cmd else '{}'
                if 'comment' in cmd:
                    self.said.append(cmd[-1])
            return subprocess.CompletedProcess(cmd, code if cmd[0] == 'claude' else gh_code, out, '')
        with unittest.mock.patch.object(agentrun.subprocess, 'run', run):
            return agentrun.merge_gate('u', {'title': 'T'}, 'gh', 'claude', {})

    def test_only_a_call_that_failed_is_unfinished_never_the_reviewers_words(self):
        no = {'pass': False, 'findings': ['the review did not run in CI', "its checks couldn't be read"]}
        ok, why = self.gate(json.dumps({'structured_output': no}))
        self.assertEqual((ok, isinstance(why, agentrun.Unfinished), len(self.said)), (False, False, 1))
        for reviewer in ('', 'not json', json.dumps({'result': 'I could not'}), '{}', json.dumps({'structured_output': {}})):
            ok, why = self.gate(reviewer)
            self.assertEqual((ok, isinstance(why, agentrun.Unfinished), self.said), (False, True, []), reviewer)
        ok, why = self.gate('', diff='')
        self.assertEqual((ok, isinstance(why, agentrun.Unfinished)), (False, True))
        ok, why = self.gate('', gh_code=1)
        self.assertEqual((ok, isinstance(why, agentrun.Unfinished)), (False, True))
        self.assertTrue(self.gate(json.dumps({'structured_output': {'pass': True, 'findings': []}}))[0])

    def test_a_reviewer_at_the_plans_limit_is_asked_later(self):
        out = json.dumps({'is_error': True, 'result': "You've hit your 5-hour limit · resets 6pm (Europe/Prague)"})
        self.assertIsNone(self.gate(out, code=1)[0])
        self.assertEqual(self.said, [])
        no = {'pass': False, 'findings': ['the text "hit your 5-hour limit" is not handled']}
        self.assertIs(self.gate(json.dumps({'structured_output': no}))[0], False)


class LaunchersTest(unittest.TestCase):
    def source(self, name):
        with open(os.path.join(ROOT, 'client', name), encoding='utf-8') as f:
            return f.read()

    def test_no_launcher_sets_its_own_permission_mode_or_caps(self):
        for name in LAUNCHERS:
            src = self.source(name)
            for one_shot in starts(src):  # a plain model call with nothing loaded is not an agent
                src = src.replace(one_shot, '')
            for flag in agentrun.OWNED:
                self.assertFalse(f"'{flag}'" in src, f'{name} sets {flag} itself: the policy sets it')

    def test_no_launcher_builds_an_agent_command_itself(self):
        """The only `[CLAUDE, ...]` left in a launcher is a plain model one-shot with nothing loaded and no tools;
        every agent's command comes out of agentrun.start. A new start path that skips it fails here."""
        loose = 0
        for name in LAUNCHERS:
            src = self.source(name)
            self.assertNotIn('agentrun.flags(', src, f'{name} builds its own command: start it with agentrun.start')
            self.assertNotIn('agentrun.command(', src, f'{name} skips the run record: start it with agentrun.start')
            self.assertIn('agentrun.start(', src, f'{name} starts no agent through the one start')
            for s in starts(src):
                loose += 1
                self.assertIn("'--setting-sources', ''", s, f'{name}: {s[:120]}')
                self.assertIn("'--tools', ''", s, f'{name}: {s[:120]}')
            # the binary goes nowhere else: its definition, the one-shots, and agentrun's own calls
            uses = [line.strip() for line in src.split('\n') if re.search(r'\bCLAUDE\b(?!\.md)', line)
                    and not line.lstrip().startswith('#')]
            for line in uses:
                self.assertTrue(line.startswith('CLAUDE = ') or '[CLAUDE,' in line or 'claude=CLAUDE' in line
                                or re.search(r'agentrun\.merge_gate\(.*\bCLAUDE\b', line), f'{name}: {line[:120]}')
        self.assertEqual(loose, ONE_SHOTS)

    def test_every_trigger_of_the_policy_is_started_by_a_launcher(self):
        """Each trigger's name sits in a launcher next to its agentrun.start (task-agent picks one of three in a
        line of its own); `review` is the merge gate's own run inside agentrun."""
        srcs = ''.join(self.source(n) for n in LAUNCHERS)
        direct = set(re.findall(r"agentrun\.start\(\s*'(\w+)'", srcs))
        picked = set(re.findall(r"'(\w+)'", re.search(r'\n    trigger = (.*)\n', self.source('task-agent')).group(1)))
        self.assertIn('agentrun.start(trigger,', self.source('task-agent'))
        self.assertEqual(direct | picked | {'review'}, set(agentrun.POLICY))


class StartTest(unittest.TestCase):
    """agentrun.start / command: the one way an agent starts."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.old = os.environ.get('BEACON_AGENTS_DIR'), agentrun.HC
        os.environ['BEACON_AGENTS_DIR'], agentrun.HC = self.dir.name, os.path.join(self.dir.name, 'no-hc')

    def tearDown(self):
        os.environ.pop('BEACON_AGENTS_DIR')
        if self.old[0] is not None:
            os.environ['BEACON_AGENTS_DIR'] = self.old[0]
        agentrun.HC = self.old[1]
        self.dir.cleanup()

    def record(self, sid):
        with open(agentrun.run_file(sid)) as f:
            return json.load(f)

    def test_every_trigger_starts_under_its_policy(self):
        for trigger in agentrun.POLICY:
            seen = []
            got = agentrun.start(trigger, lambda cmd, seen=seen: seen.append(cmd) or 'result', claude='claude',
                                 sid='11111111-aaaa', title='A title', task=7, prompt='do it')
            self.assertEqual(got, 'result', trigger)  # the launcher's own result passes through
            cmd = seen[0]
            self.assertEqual(cmd[cmd.index('--permission-mode') + 1], agentrun.POLICY[trigger]['mode'], trigger)
            self.assertEqual('-p' in cmd, trigger != 'live', trigger)
            self.assertEqual('--max-budget-usd' in cmd, trigger != 'live', trigger)
            self.assertIn('--disallowedTools', cmd, trigger)
            rec = self.record('11111111-aaaa')
            self.assertEqual((rec['trigger'], rec['task'], rec['title']), (trigger, 7, 'A title'))
            self.assertGreaterEqual(rec['ended'], rec['started'])

    def test_the_record_says_running_while_it_runs_and_ended_even_when_the_run_fails(self):
        def run(cmd):
            self.assertIsNone(self.record('22222222')['ended'])
            raise subprocess.TimeoutExpired(cmd, 1)
        with self.assertRaises(subprocess.TimeoutExpired):
            agentrun.start('task', run, claude='claude', sid='22222222', title='x', prompt='p')
        self.assertIsNotNone(self.record('22222222')['ended'])

    def test_a_launcher_cannot_override_the_policy(self):
        for flag in ('--permission-mode', '--max-budget-usd', '--dangerously-skip-permissions', '--setting-sources',
                     '--model'):
            with self.assertRaises(ValueError, msg=flag):
                agentrun.command('claude', 'task', prompt='p', extra=[flag, 'x'])
        # a repo conf may still narrow its tools and pin its model, which comes through the policy (never Fable)
        cmd = agentrun.command('claude', 'repo', prompt='p', model='sonnet', extra=['--tools', 'Read'])
        self.assertEqual(cmd[-2:], ['--tools', 'Read'])
        self.assertEqual(cmd[cmd.index('--model') + 1], 'sonnet')
        self.assertEqual(cmd.count('--model'), 1)
        fable = agentrun.command('claude', 'repo', prompt='p', model='claude-fable-5-2')
        self.assertEqual(fable[fable.index('--model') + 1], 'opus')

    def test_fresh_resumed_and_forked_sessions(self):
        self.assertEqual(agentrun.command('claude', 'answer', prompt='p', sid='s1')[:5],
                         ['claude', '-p', 'p', '--session-id', 's1'])
        resumed = agentrun.command('claude', 'answer', prompt='p', sid='s1', resume='s1')
        self.assertEqual(resumed[3:5], ['--resume', 's1'])
        self.assertNotIn('--fork-session', resumed)
        forked = agentrun.command('claude', 'answer', prompt='p', sid='s2', resume='s1')
        self.assertEqual(forked[3:8], ['--resume', 's1', '--fork-session', '--session-id', 's2'])
        live = agentrun.command('claude', 'live', sid='s1', resume='s1', extra=['--remote-control', 'Name'])
        self.assertEqual(live[:3], ['claude', '--resume', 's1'])
        self.assertNotIn('-p', live)

    def test_no_value_can_be_swallowed_by_a_list_flag(self):
        """--disallowedTools, --tools and --mcp-config take lists: whatever follows one must be a flag."""
        for trigger in agentrun.POLICY:
            cmd = agentrun.command('claude', trigger, prompt='p', sid='s', name='N',
                                   extra=['--mcp-config', 'm.json', '--output-format', 'json'])
            for flag in ('--disallowedTools', '--tools', '--mcp-config'):
                if flag in cmd and cmd.index(flag) + 2 < len(cmd):
                    self.assertTrue(cmd[cmd.index(flag) + 2].startswith('--'), (trigger, flag))

    def test_a_herdr_tab_only_for_a_run_without_a_terminal_of_its_own(self):
        log = os.path.join(self.dir.name, 'hc.log')
        agentrun.HC = os.path.join(self.dir.name, 'hc')
        with open(agentrun.HC, 'w') as f:
            f.write(f'#!/bin/sh\nprintf "%s\\n" "$*" >> {log}\n')
        os.chmod(agentrun.HC, 0o700)
        old, agentrun.VIEW_DIR = agentrun.VIEW_DIR, os.path.join(self.dir.name, 'Beacon agents')
        try:
            agentrun.start('live', lambda cmd: 0, claude='claude', sid='33333333', title='Chat', home='/home')
            self.assertFalse(os.path.exists(log))
            agentrun.start('answer', lambda cmd: 0, claude='claude', sid='33333333', title='Chat', task=9,
                           prompt='p', home='/home')
            with open(log) as f:
                self.assertIn('beacon.trigger=answer --label beacon.task=9', f.read())
        finally:
            agentrun.VIEW_DIR = old
        self.assertEqual(agentrun.labels('live', None), ['--label', 'beacon.trigger=live', '--label', 'beacon.task='])


class ViewTest(unittest.TestCase):
    """A headless run's Herdr tab (agentrun.show / watch)."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.log = os.path.join(self.dir.name, 'hc.log')
        stub = os.path.join(self.dir.name, 'hc')
        with open(stub, 'w') as f:
            f.write(f'#!/bin/sh\nprintf "%s\\n" "$*" >> {self.log}\n')
        os.chmod(stub, 0o700)
        self.old = agentrun.HC, agentrun.VIEW_DIR
        agentrun.HC, agentrun.VIEW_DIR = stub, os.path.join(self.dir.name, 'Beacon agents')

    def tearDown(self):
        agentrun.HC, agentrun.VIEW_DIR = self.old
        self.dir.cleanup()

    def test_the_tab_sits_in_the_beacon_agents_space_and_never_takes_a_live_chats_name(self):
        name = agentrun.show('abcdef12-3456', 'Write the draft', 'move', 2043, '/home')
        with open(self.log) as f:
            run = next(x for x in f.read().splitlines() if x.startswith('run '))
        self.assertRegex(name, r'^view-abcdef12-\d{8}$')  # a live chat is beacon-<sid8>: answers are typed into it
        self.assertLessEqual(len(name), 32)  # hc's limit
        self.assertIn(f'--name {name}', run)
        self.assertIn('herdr.space=beacon-agents', run)
        self.assertIn(f'herdr.tab=beacon-agents-{name}', run)
        self.assertIn('beacon.trigger=move', run)
        self.assertIn('Write the draft · move · task 2043', run)
        self.assertTrue(os.path.isdir(agentrun.VIEW_DIR))  # a new space is named after this folder

    def test_no_hc_means_no_tab_and_no_error(self):
        agentrun.HC = os.path.join(self.dir.name, 'missing')
        self.assertEqual(agentrun.show('abcdef12', 'x', 'task', None, '/home'), '')
        self.assertFalse(os.path.exists(self.log))
        agentrun.ended('')  # nothing to mark

    def test_it_shows_words_and_tools_not_thinking(self):
        entry = {'type': 'assistant', 'message': {'content': [
            {'type': 'thinking', 'thinking': 'secret'}, {'type': 'text', 'text': 'Looking at the page'},
            {'type': 'tool_use', 'name': 'Bash', 'input': {'command': 'git   status'}}]}}
        self.assertEqual(agentrun.lines_of(entry), ['💬 Looking at the page', '🔧 Bash: git status'])
        self.assertEqual(agentrun.lines_of({'type': 'user', 'message': {'content': []}}), [])

    def watch(self, lines, pid=None, done=''):
        sid = 'feed0000'
        folder = os.path.join(self.dir.name, 'projects', 'x')
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, sid + '.jsonl'), 'w') as f:
            f.writelines(json.dumps(x) + '\n' for x in lines)
        if pid is None:
            gone = subprocess.Popen(['true'])
            gone.wait()
            pid = gone.pid
        out = io.StringIO()
        old_linger, agentrun.LINGER = agentrun.LINGER, 0
        try:
            with contextlib.redirect_stdout(out):
                self.assertEqual(agentrun.watch(sid, self.dir.name, pid, 'Write the draft', 1795600000.0, done), 0)
        finally:
            agentrun.LINGER = old_linger
        return out.getvalue()

    @staticmethod
    def said(text, when):
        return {'type': 'assistant', 'timestamp': when, 'message': {'content': [{'type': 'text', 'text': text}]}}

    def test_it_follows_the_transcript_and_ends_with_the_run(self):
        out = self.watch([self.said('Done.', '2026-11-25T22:00:00.000Z')])
        self.assertIn('💬 Done.', out)
        self.assertIn('The run ended', out)

    def test_a_resumed_sessions_history_stays_out(self):
        out = self.watch([self.said('Old work', '2026-11-20T10:00:00.000Z'), self.said('New work', '2026-11-25T22:00:00Z')])
        self.assertNotIn('Old work', out)
        self.assertIn('New work', out)

    def test_ended_closes_the_tab_while_its_launcher_goes_on(self):
        mark = os.path.join(self.dir.name, 'done')
        with open(mark, 'w'):
            pass
        out = self.watch([self.said('Round one', '2026-11-25T22:00:00Z')], pid=os.getpid(), done=mark)
        self.assertIn('The run ended', out)
        self.assertFalse(os.path.exists(mark))

if __name__ == '__main__':
    unittest.main()
