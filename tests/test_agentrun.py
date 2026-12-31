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
    def gate(self, reviewer, code=0, diff='+x', gh_code=0, policy=''):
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
            return agentrun.merge_gate('u', {'title': 'T'}, 'gh', 'claude', {}, policy)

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

    def test_a_github_call_that_hangs_never_costs_the_verdict(self):
        """The comment with the review's result hung: the no was lost, and the next pass asked another reviewer."""
        def run(cmd, **k):
            if hung in cmd:
                raise subprocess.TimeoutExpired(cmd, 60)
            out = json.dumps({'structured_output': {'pass': False, 'findings': ['it breaks login']}}) if cmd[0] == 'claude' \
                else '+x' if 'diff' in cmd else json.dumps({'statusCheckRollup': []})
            return subprocess.CompletedProcess(cmd, 0, out, '')
        with unittest.mock.patch.object(agentrun.subprocess, 'run', run):
            for hung, unfinished in (('comment', False), ('diff', True), ('statusCheckRollup', True)):
                ok, why = agentrun.merge_gate('u', {'title': 'T'}, 'gh', 'claude', {})
                self.assertEqual((ok, isinstance(why, agentrun.Unfinished)), (False, unfinished), hung)
                self.assertEqual('it breaks login' in why, not unfinished)

    def test_a_big_change_is_read_whole_and_every_part_must_pass(self):
        lines = [f'+line {i} ' + 'x' * 80 for i in range(3000)]
        diff = ''.join(f'diff --git a/f{n} b/f{n}\n' + '\n'.join(lines[n::3]) + '\n' for n in range(3))
        parts = agentrun.parts_of(diff + '+' + 'y' * 200_000)
        self.assertTrue(all(len(x) <= agentrun.DIFF_MAX for x in parts))
        self.assertEqual(sum(x.count('y') for x in parts), 200_000)
        for line in lines:
            self.assertTrue(any(line in x for x in parts), line[:12])
        self.assertEqual(agentrun.parts_of('diff --git a/x b/x\n+y\n'), ['diff --git a/x b/x\n+y\n'])
        for bad, passed in (('line 2999 ', False), ('nowhere', True)):  # a fault in the last lines only
            read = []

            def run(cmd, bad=bad, read=read, **k):
                if cmd[0] == 'gh':
                    return subprocess.CompletedProcess(cmd, 0, diff if 'diff' in cmd else '{}', '')
                read.append(k['input'])
                out = {'pass': bad not in k['input'], 'findings': ['a fault'] if bad in k['input'] else []}
                return subprocess.CompletedProcess(cmd, 0, json.dumps({'structured_output': out}), '')
            with unittest.mock.patch.object(agentrun.subprocess, 'run', run):
                got = agentrun.review('u', {'title': 'T'}, 'gh', 'claude', {})
            self.assertEqual(got, (passed, [] if passed else ['a fault']))
            self.assertGreater(len(read), 4)
            self.assertEqual(sum('outline' in x and 'diff --git' not in x for x in read), 1)  # one judges the whole
        with unittest.mock.patch.object(agentrun, 'PARTS_MAX', 2), unittest.mock.patch.object(agentrun.subprocess, 'run', run):
            self.assertFalse(agentrun.review('u', {'title': 'T'}, 'gh', 'claude', {})[0])

    def test_a_no_on_one_part_is_final_when_another_part_was_not_read(self):
        diff = ''.join(f'diff --git a/f{n} b/f{n}\n' + f'+{n} {"x" * 80}\n' * 700 for n in range(3))
        for said, unfinished in ((['a fault'], False), ([], False), (None, True)):
            def run(cmd, said=said, **k):
                if cmd[0] == 'gh':
                    return subprocess.CompletedProcess(cmd, 0, diff if 'diff' in cmd else '{}', '')
                if '+0 x' in k['input']:
                    raise subprocess.TimeoutExpired(cmd, 300)
                no = said is not None and '+2 x' in k['input']
                out = {'pass': not no, 'findings': said if no else []}
                return subprocess.CompletedProcess(cmd, 0, json.dumps({'structured_output': out}), '')
            with unittest.mock.patch.object(agentrun.subprocess, 'run', run):
                ok, found = agentrun.review('u', {'title': 'T'}, 'gh', 'claude', {})
            self.assertFalse(ok)
            self.assertEqual(isinstance(found[0], agentrun.Unfinished), unfinished, found)

    def test_a_reviewer_that_hangs_is_asked_once_more(self):
        good = subprocess.CompletedProcess([], 0, json.dumps({'structured_output': {'pass': True, 'findings': []}}), '')
        for answers, passed in ((['hangs', good], True), (['hangs', 'hangs'], False)):
            asked = []

            def run(cmd, answers=answers, asked=asked, **k):
                asked.append(k['timeout'])
                if (said := answers[len(asked) - 1]) == 'hangs':
                    raise subprocess.TimeoutExpired(cmd, k['timeout'])
                return said
            with unittest.mock.patch.object(agentrun.subprocess, 'run', run):
                ok, found = agentrun.ask_reviewer('n', 'p', 'claude', {})
            self.assertEqual((ok, asked), (passed, list(agentrun.REVIEW_SEC)))
            self.assertEqual([type(f) for f in found], [] if passed else [agentrun.Unfinished])
        self.assertLess(sum(agentrun.REVIEW_SEC), 600 - 120)  # the dispatcher waits 600 s for the whole gate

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
            for flag in ('--permission-mode', '--max-budget-usd', '--max-turns', '--dangerously-skip-permissions',
                         '--append-system-prompt'):
                self.assertNotIn(f"'{flag}'", src, f'{name} sets {flag} itself: take it from agentrun.flags')

    def test_every_agent_start_takes_the_policy(self):
        """Each `claude` agent command in a launcher carries agentrun.flags(...): a new start path that skips the
        policy fails here."""
        for name in LAUNCHERS:
            src = self.source(name)
            cmds = starts(src)
            policed = [s for s in cmds if 'agentrun.flags(' in s]
            loose = [s for s in cmds if 'agentrun.flags(' not in s]
            self.assertTrue(policed, f'{name} starts no agent through the policy')
            for s in loose:  # only a one-shot with nothing loaded and no tools may skip it
                self.assertIn("'--setting-sources', ''", s, f'{name}: {s[:120]}')
                self.assertIn("'--tools', ''", s, f'{name}: {s[:120]}')
        self.assertEqual(sum(len([s for s in starts(self.source(n)) if 'agentrun.flags(' not in s])
                             for n in LAUNCHERS), ONE_SHOTS)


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
