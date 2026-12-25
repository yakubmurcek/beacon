"""What the merge gate does with the owner's one yes (task 2764, client/yesgate.py): passes over fake pull requests, with
the hub's real list (hub/owneryes.py) and a real signature. Then going live and back, and a new passkey."""
import base64
import contextlib
import copy
import http.client
import importlib
import json
import os
import subprocess
import sys
import unittest
from typing import ClassVar

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_owneryes import NOW, Phone, owneryes
from test_task_agent import GateHarness
from test_tasks import ROOT

sys.path.insert(0, os.path.join(ROOT, 'client'))
yesgate = importlib.import_module('yesgate')

GREEN = [{'name': 'ci', 'conclusion': 'SUCCESS'}]


class TheGate(GateHarness):
    RULES: ClassVar[dict] = dict(GateHarness.RULES, types=['*'], per_day=50)

    def setUp(self):
        super().setUp()
        g = self.agent
        self.phone = Phone()
        self.yes = owneryes.YesList(os.path.join(self.dir.name, 'yes.json'), clock=g.NOW)
        self.files, self.behind, self.notes, self.tasks, self.reviews = {}, set(), [], [], []
        self.verdict = {'pass': True, 'findings': [], 'risk': 'high', 'risk_why': 'data', 'says': 'You see x.', 'pick': 'merge',
                        'pick_why': 'It works.'}
        g.pr_files = lambda pr, rules, env: self.files.get(int(pr['url'].rsplit('/', 1)[-1]), [self.file('lib/x.ts')])
        g.note = lambda tid, text, *a: self.notes.append(text)
        g.taken_elsewhere = lambda task: False
        g.up_to_date = lambda pr, repo, env: pr['url'] not in self.behind
        g.only_synced = lambda left, pr, rules, env: pr['headRefOid'] in (left, left + '+main')
        g.put_live = lambda rules, env: ''
        g.cli.call = self.hub
        self.fake(g.yesgate, 'trusted_keys', lambda tools, repo: [self.phone.key])
        self.fake(g.agentrun, 'review', self.review)
        self.fake(g.agentrun, 'comment_verdict', lambda *a: None)
        self.fake(g.agentrun, 'checks', lambda *a: ('pending', 'running'))

    def fake(self, module, name, value):
        self.addCleanup(setattr, module, name, getattr(module, name))
        setattr(module, name, value)

    def review(self, url, *a):
        self.reviews.append(url)
        return copy.deepcopy(self.verdict)

    def hub(self, path, body=None, **k):
        if path == '/api/yes':
            return self.yes.view()
        if path == '/api/yes/list':
            return self.yes.put(json.loads(json.dumps(body)))
        if path.startswith('/api/tasks/'):
            self.tasks.append(body)
        return {}

    def risky(self, n, line='+x = 1', **kw):
        """A change the fixed rules hold (a billing path)."""
        self.files[n] = [self.file('billing/a.py', patch=f'@@ -1 +1 @@\n{line}')]
        return self.pr(n, f'feat: change {n}', statusCheckRollup=GREEN, **kw)

    def listed(self):
        repo = self.yes.view()['repos'].get('o/app') or {'items': []}
        return {int(i['url'].rsplit('/', 1)[-1]): i for i in repo['items']}

    def say_yes(self, *numbers):
        self.yes.say(self.phone.yes([self.listed()[n] for n in numbers], at=self.agent.NOW()))

    def passes(self, *prs, times=1):
        self.prs = list(prs) or self.prs
        for _ in range(times):
            self.agent.automerge()
        return [int(u.rsplit('/', 1)[-1]) for u in self.merged]

    def test_one_yes_finishes_five_and_low_risk_never_asks(self):
        five = [self.risky(n) for n in range(1, 6)]
        self.assertEqual(self.passes(*five, self.pr(6, 'fix: small')), [6])
        self.assertEqual(sorted(self.listed()), [1, 2, 3, 4, 5])
        got = self.listed()[1]
        self.assertEqual([got[k] for k in ('title', 'says', 'pick', 'checks', 'state')],
                         ['Change 1', 'You see x.', 'merge', 1, 'ask'])
        self.assertEqual(len([s for s in self.sent if 'owner-yes' in s]), 1)
        self.say_yes(1, 2, 3, 4, 5)
        self.assertEqual(self.passes(*five), [6, 1, 2, 3, 4, 5])
        self.assertEqual(len(self.reviews), 5)  # read once each, not again after his yes
        self.assertEqual((self.listed(), len(self.yes.view()['repos']['o/app']['done'])), ({}, 5))
        self.assertTrue(any('with his yes' in n for n in self.notes))

    def test_nothing_risky_merges_on_a_yes_somebody_wrote_in(self):
        self.passes(self.risky(1))
        data = self.yes.view()  # an agent with the hub's token or its files
        data['yeses'].append(Phone().yes([self.listed()[1]], at=self.agent.NOW()))
        self.yes._write(data)
        self.assertEqual(self.passes(times=2), [])

    def test_a_change_after_his_yes_comes_back_and_a_sync_does_not(self):
        one, two, three = self.risky(1), self.risky(2), self.risky(3)
        self.passes(one, two, three)
        self.say_yes(1, 2, 3)
        one['headRefOid'] += '+main'
        three['headRefOid'] = 'pushed'  # the same lines, but someone's push
        self.assertEqual(self.passes(one, self.risky(2, line='+x = 2', headRefOid='pushed'), three), [1])
        self.assertEqual({n: i['state'] for n, i in self.listed().items()}, {2: 'ask', 3: 'ask'})
        self.assertIn('after your yes', self.listed()[2]['note'])
        self.prs.pop(0)
        self.assertEqual(self.passes(), [1])

    def test_one_at_a_time_and_a_failed_one_lets_the_next_go(self):
        one, two = self.risky(1), self.risky(2)
        self.passes(one, two)
        self.say_yes(1, 2)
        self.behind = {one['url']}
        self.assertEqual(self.passes(), [])
        self.assertEqual([self.listed()[n]['state'] for n in (1, 2)], ['going', 'yes'])
        self.agent.agentrun.checks = lambda *a: ('red', 'checks not green: ci')
        self.assertEqual(self.passes(), [2])
        self.assertIn('checks not green', self.listed()[1]['note'])
        self.assertEqual(self.tasks[0], {'status': 'todo', 'tags': ['claude']})  # its agent fixes it, not him

    def test_the_reviewer_may_only_raise_the_risk(self):
        self.fake(self.agent.agentrun, 'merge_gate', self.real_merge_gate)
        self.agent.agentrun.checks = lambda *a: ('green', 'checks green')
        self.verdict['risk'] = 'low'  # of a change the fixed rules hold: it stays his
        self.assertEqual(self.passes(self.pr(1, 'fix: a'), self.risky(2)), [1])
        self.assertEqual(list(self.listed()), [2])
        for n, risk in ((3, 'high'), (4, None)):  # not said = not sure = his
            self.verdict['risk'] = risk
            self.passes(self.pr(n, 'fix: b', statusCheckRollup=GREEN))
            self.verdict['risk'] = 'low'
            self.assertEqual(self.passes(), [1])
            self.assertEqual(list(self.listed()), [n])

    def test_a_conflict_or_a_finding_goes_to_the_agent_first(self):
        self.passes(self.risky(1, mergeable='CONFLICTING'), times=2)
        self.assertEqual((self.listed(), len(self.tasks), self.reviews), ({}, 1, []))
        self.assertIn('conflicts with main', self.notes[0])
        self.verdict.update({'pass': False, 'findings': ['it loses the note']})
        self.passes(self.risky(2))
        self.assertEqual((self.listed(), len(self.tasks)), ({}, 2))
        self.assertIn('loses the note', self.notes[-1])

    def test_his_no_stops_it_and_his_words_reach_the_agent(self):
        self.passes(self.risky(1))
        self.yes.no({'url': self.prs[0]['url'], 'note': 'smaller button'})
        self.assertEqual(self.passes(times=2), [])
        self.assertEqual((self.listed(), len(self.notes), len(self.tasks)), ({}, 1, 1))
        self.assertIn('smaller button', self.notes[0])
        self.passes(self.risky(1, line='+y = 2', headRefOid='new'))
        self.assertEqual(list(self.listed()), [1])  # reworked: asked again

    def test_after_his_no_or_a_risky_verdict_a_push_does_not_make_it_low_risk(self):
        self.fake(self.agent.agentrun, 'merge_gate', self.real_merge_gate)
        self.agent.agentrun.checks = lambda *a: ('green', 'checks green')
        one, two = (self.pr(n, 'fix: b', statusCheckRollup=GREEN) for n in (1, 2))
        self.passes(one, two, times=2)  # the fixed rules let them through, the reviewer calls them risky
        self.yes.no({'url': one['url'], 'note': ''})
        self.verdict['risk'] = 'low'
        for n, pr in ((1, one), (2, two)):
            self.files[n] = [self.file('lib/x.ts', patch='@@ -1 +1 @@\n+y = 2')]
            pr['headRefOid'] = 'new'
        self.assertEqual(self.passes(times=3), [])
        self.assertEqual({n: i['state'] for n, i in self.listed().items()}, {1: 'ask', 2: 'ask'})
        self.assertTrue(any('said no' in n for n in self.notes))  # pushed to before the gate saw his no: still heard

    def test_a_no_to_a_risky_path_holds_after_the_path_is_gone(self):
        self.passes(self.risky(1))
        self.yes.no({'url': self.prs[0]['url'], 'note': ''})
        self.passes()
        low = self.pr(1, 'fix: b', statusCheckRollup=GREEN, headRefOid='new')
        self.files[1] = [self.file('lib/x.ts')]
        self.assertTrue(self.agent.needs_signed_yes(low['url'], {}))  # a typed merge does not finish it either
        self.assertEqual(self.passes(low, times=2), [])
        self.assertEqual(self.listed()[1]['state'], 'ask')

    def test_a_listed_change_reworked_to_low_risk_leaves_the_list(self):
        self.passes(self.risky(1))
        self.files[1] = [self.file('lib/x.ts')]
        self.fake(self.agent, 'automerge_one', lambda *a: False)  # the gate's own review holds it
        self.passes(self.pr(1, 'fix: b', statusCheckRollup=GREEN, headRefOid='new'))
        self.assertEqual(self.listed(), {})

    def test_a_merge_github_keeps_refusing_is_commented_once(self):
        self.passes(self.risky(1))
        self.say_yes(1)
        real, said = self.agent.subprocess.run, []

        def run(args, **k):
            if 'comment' in args:
                said.append(args)
            if 'merge' in args:
                return subprocess.CompletedProcess(args, 1, '', 'not allowed')
            return real(args, **k)
        self.fake(self.agent.subprocess, 'run', run)
        self.assertEqual(self.passes(times=5), [])
        self.assertEqual(len(said), 1)

    def test_a_pass_that_could_not_look_keeps_his_yes(self):
        self.passes(self.risky(1))
        self.say_yes(1)
        look, self.agent.pr_files = self.agent.pr_files, lambda *a: json.loads('')
        self.assertEqual(self.passes(), [])
        self.assertEqual(len(self.yes.view()['yeses']), 1)
        self.agent.pr_files = look
        self.assertEqual(self.passes(), [1])

    def test_a_merge_that_breaks_live_stops_the_repo_and_keeps_its_task_open(self):
        two = self.risky(2)
        self.passes(self.risky(1), two)
        self.say_yes(1, 2)
        self.agent.put_live = lambda rules, env: 'a page did not open; the version before is live again'
        self.passes()
        self.assertEqual(self.passes(two), [1])
        self.assertTrue(any('not live' in ' '.join(s) for s in self.sent))
        self.assertFalse([b for b in self.tasks if b['status'] == 'done'])
        self.assertIn('Stopped', self.yes.view()['repos']['o/app']['paused'])
        self.assertEqual(list(self.listed()), [2])

    def test_a_yes_taken_back_during_the_pass_stops_the_merge(self):
        self.passes(self.risky(1))
        self.say_yes(1)
        self.agent.up_to_date = lambda pr, repo, env: bool(self.yes.back({'url': pr['url']}))
        self.assertEqual(self.passes(), [])

    def test_his_yes_needs_no_open_task_and_a_shared_task_stays_open(self):
        one, two = self.risky(1), self.risky(2)
        self.passes(one, two)
        self.say_yes(1)
        self.assertEqual(self.passes(), [1])
        self.assertFalse([b for b in self.tasks if b['status'] == 'done'])  # change 2 of the same task still waits
        self.say_yes(2)
        self.agent.task_of = lambda url: None  # somebody closed the task meanwhile
        self.assertEqual(self.passes(two), [1, 2])

    def test_a_change_stuck_in_its_checks_lets_the_next_go_after_two_hours(self):
        one, two = self.risky(1), self.risky(2)
        self.passes(one, two)
        self.say_yes(1, 2)
        self.behind, now = {one['url']}, self.agent.NOW()
        for minutes in range(0, 121, 10):
            self.agent.NOW = lambda at=now + minutes * 60: at
            self.assertEqual(self.passes(), [])
        self.agent.NOW = lambda: now + yesgate.GOING_MAX + 60
        self.assertEqual(self.passes(), [2])
        self.assertIn('two hours', self.listed()[1]['note'])

    def test_a_change_pushed_and_not_handed_over_says_so(self):
        one = self.risky(1)
        self.passes(one)
        self.say_yes(1)
        self.agent.head_problem = lambda pr, rules, env: self.agent.PUSHED_SINCE
        self.agent.ready_head = lambda url, runs_too=False: None
        self.assertEqual(self.passes(), [])
        self.assertEqual(self.listed()[1]['state'], 'fixing')
        self.assertIn('new yes', self.listed()[1]['note'])

    def test_the_page_is_told_which_yes_was_not_taken(self):
        self.passes(self.risky(1))
        self.say_yes(1)
        self.passes(self.risky(1, line='+x = 2', headRefOid='pushed'))
        self.assertEqual(self.listed()[1]['seen'], int(self.yes.view()['yeses'][0]['yes']['at']))

    def test_a_review_that_read_another_head_is_done_again(self):
        self.passes(self.risky(1))
        self.passes(self.risky(1, headRefOid='sha1+main'))
        self.assertEqual(len(self.reviews), 1)
        self.passes(self.risky(1, headRefOid='pushed'))  # the same lines, but where they stand may have moved
        self.assertEqual(len(self.reviews), 2)

    def test_a_deploy_that_could_not_start_is_tried_again_before_the_next_merge(self):
        two = self.risky(2)
        self.passes(self.risky(1), two)
        self.say_yes(1, 2)
        self.agent.put_live = lambda rules, env: yesgate.LATER
        self.assertEqual(self.passes(), [1])
        self.assertEqual(self.passes(two), [1])
        self.agent.put_live = lambda rules, env: 'live'
        self.assertEqual(self.passes(two), [1, 2])
        self.assertEqual([d['live'] for d in self.yes.view()['repos']['o/app']['done']], ['live', 'live'])

    def test_a_deploy_that_never_starts_stops_the_repo(self):
        two = self.risky(2)
        self.passes(self.risky(1), two)
        self.say_yes(1, 2)
        self.agent.put_live = lambda rules, env: yesgate.LATER
        self.passes()
        self.assertEqual(self.passes(two, times=self.agent.LIVE_TRIES + 2), [1])
        self.assertIn('Stopped', self.yes.view()['repos']['o/app']['paused'])

    def test_without_a_trusted_key_the_list_is_emptied(self):
        self.passes(self.risky(1))
        self.agent.yesgate.trusted_keys = lambda tools, repo: []
        self.passes()
        self.assertEqual(self.listed(), {})

    def test_an_unreadable_key_file_never_brings_the_typed_merge_back(self):
        self.assertFalse(self.agent.needs_signed_yes('https://github.com/o/app/pull/2', {}))
        self.agent.yesgate.trusted_keys = self.down
        self.assertTrue(self.agent.has_key({}))
        self.agent.pr_files = self.down
        self.assertTrue(self.agent.needs_signed_yes('https://github.com/o/app/pull/2', {}))

    @staticmethod
    def down(*a):
        raise RuntimeError('HTTP 502')

    def test_a_typed_merge_does_not_finish_what_only_the_reviewer_called_risky(self):
        self.fake(self.agent.agentrun, 'merge_gate', self.real_merge_gate)
        self.agent.agentrun.checks = lambda *a: ('green', 'checks green')
        self.passes(self.pr(1, 'fix: b', statusCheckRollup=GREEN), times=2)
        self.assertTrue(self.agent.needs_signed_yes('https://github.com/o/app/pull/1', {}))

    def test_a_yes_to_a_doubted_change_survives_a_sync(self):
        self.verdict.update({'pass': False, 'findings': ['it is slow']})
        self.agent.taken_elsewhere = lambda task: True  # its agent can't take it back, so he sees it with the doubt
        one = self.risky(1)
        self.passes(one)
        self.assertEqual(self.listed()[1]['pick'], 'look')
        self.say_yes(1)
        self.behind = {one['url']}
        self.passes()
        one['headRefOid'], self.behind = 'sha1+main', set()
        self.assertEqual(self.passes(), [1])

    def test_a_night_does_not_use_up_the_two_hours(self):
        one = self.risky(1)
        self.passes(one)
        self.say_yes(1)
        self.behind, now = {one['url']}, self.agent.NOW()
        self.passes()
        self.agent.NOW = lambda: now + 4 * 3600
        self.passes()
        self.assertEqual(self.listed()[1]['state'], 'going')

    def test_a_low_risk_merge_leaves_the_task_open_for_its_risky_sibling(self):
        self.passes(self.risky(2))
        self.assertEqual(self.passes(self.pr(1, 'fix: a'), self.risky(2)), [1])
        self.assertFalse([b for b in self.tasks if b['status'] == 'done'])

    def test_a_handed_over_sibling_not_judged_yet_keeps_the_task_open(self):
        url = 'https://github.com/o/app/pull/'
        prs = [{'url': url + '1'}, {'url': url + '2'}, {'url': url + '3'}]
        task = {'comments': [{'text': f'👉 PR {url}2 (a → b): x'}, {'text': f'it follows {url}3'}]}
        self.assertEqual(self.agent.other_changes(task, prs), {url + '2'})

    def test_unknown_keys_move_nothing_of_his_and_lower_no_risk(self):
        self.fake(self.agent.agentrun, 'merge_gate', self.real_merge_gate)
        self.agent.agentrun.checks = lambda *a: ('green', 'checks green')
        one = self.pr(1, 'fix: b', statusCheckRollup=GREEN)
        self.passes(one, times=2)  # only the reviewer calls it risky
        self.verdict['risk'], one['headRefOid'] = 'low', 'sha1+main'
        self.agent.yesgate.trusted_keys = self.down
        self.sent.clear()
        self.assertEqual(self.passes(times=2), [])
        self.assertEqual((list(self.listed()), self.sent), ([1], []))

    def test_a_gate_killed_during_the_deploy_takes_it_up_again(self):
        two = self.risky(2)
        self.passes(self.risky(1), two)
        self.say_yes(1, 2)

        def killed(rules, env):
            raise KeyboardInterrupt
        self.agent.put_live = killed
        with self.assertRaises(KeyboardInterrupt):
            self.passes()
        self.agent.put_live = lambda rules, env: yesgate.LATER
        self.assertEqual(self.passes(two), [1])  # the first is put live before the second merges

    def test_a_late_deploy_closes_its_task_only_once_live(self):
        self.passes(self.risky(1))
        self.say_yes(1)
        self.agent.put_live = lambda rules, env: yesgate.LATER
        self.passes()
        self.assertFalse([b for b in self.tasks if b['status'] == 'done'])
        self.agent.put_live = lambda rules, env: 'live'
        self.agent.automerge()
        self.assertTrue([b for b in self.tasks if b['status'] == 'done'])

    def test_nothing_else_merges_while_his_change_is_brought_up_to_date(self):
        one = self.risky(1)
        self.passes(one)
        self.say_yes(1)
        self.behind = {one['url']}
        self.assertEqual(self.passes(one, self.pr(2, 'fix: a')), [])
        self.behind = set()
        self.assertEqual(self.passes(), [1, 2])

    def test_risky_said_while_his_keys_could_not_be_read_is_kept(self):
        self.fake(self.agent.agentrun, 'merge_gate', self.real_merge_gate)
        self.agent.agentrun.checks = lambda *a: ('green', 'checks green')
        read, self.agent.yesgate.trusted_keys = self.agent.yesgate.trusted_keys, self.down
        self.passes(self.pr(1, 'fix: b', statusCheckRollup=GREEN))
        self.assertTrue(self.agent.needs_signed_yes('https://github.com/o/app/pull/1', {}))
        self.agent.yesgate.trusted_keys = read
        self.assertEqual(self.passes(), [])
        self.assertEqual((list(self.listed()), len(self.reviews)), ([1], 1))

    def test_a_change_nobody_can_review_reaches_him_with_that_said(self):
        self.agent.agentrun.review = lambda *a: self.agent.agentrun.Unfinished("the diff couldn't be read")
        self.passes(self.risky(1), times=2)
        self.assertEqual(self.listed(), {})
        self.passes()
        self.assertEqual((self.listed()[1]['pick'], self.listed()[1]['review'], self.tasks), ('look', 'Review has doubts', []))
        self.assertIn('nobody could review it', self.listed()[1]['pick_why'])

    def test_the_plans_limit_is_no_failed_review(self):
        self.agent.agentrun.review = lambda *a: self.agent.agentrun.AtLimit('waits')
        self.passes(self.risky(1), times=5)
        self.assertEqual(self.listed(), {})

    def test_a_refused_merge_is_tried_again_and_keeps_his_yes(self):
        one, two = self.risky(1), self.risky(2)
        self.passes(one, two)
        self.say_yes(1, 2)
        merge, tries = self.agent.automerge_one, []

        def refused(pr, rules, env, tried, *a):
            if pr['url'] == one['url'] and len(tries) < 2:
                tries.append(1)
                tried[pr['url']] = pr['headRefOid']
                return False
            return merge(pr, rules, env, tried, *a)
        self.agent.automerge_one = refused
        self.assertEqual(self.passes(), [2])
        self.assertIn('did not take', self.listed()[1]['note'])
        self.assertEqual(self.passes(one, times=2), [2, 1])
        self.assertFalse([b for b in self.tasks if b['status'] == 'todo'])

    def test_a_failed_check_goes_to_the_agent_before_any_review(self):
        self.passes(self.risky(1))
        self.prs[0]['statusCheckRollup'] = [{'name': 'ci', 'conclusion': 'FAILURE'}]
        self.passes()
        self.assertEqual((self.listed(), len(self.tasks)), ({}, 1))
        self.assertIn('a check failed: ci', self.notes[0])

    def test_a_typed_merge_does_not_finish_a_risky_change(self):
        self.risky(1)
        self.assertTrue(self.agent.needs_signed_yes('https://github.com/o/app/pull/1', {}))
        self.assertFalse(self.agent.needs_signed_yes('https://github.com/o/app/pull/2', {}))


class WhyItIsHis(unittest.TestCase):
    def test_the_reason_reads_as_one_plain_area(self):
        for why, area in (('it touches lib/billing/a.ts', 'Money'), ("it adds 'ALTER TABLE t' in hub/x.py", 'Stored data'),
                          ('it touches hub/logins.py', 'Sign-in and keys'),
                          ('it touches .github/workflows/ci.yml', 'Merge rules and checks'),
                          ('it touches client/task-agent (+2)', 'Merge rules and checks'),
                          ('too big to merge on its own', 'Big change'), ('it touches hub/server.py', 'Core of the app'),
                          ('the reviewer calls it risky: mails strangers', 'Risky')):
            self.assertEqual(yesgate.area(why), area, why)


class GoingLive(unittest.TestCase):
    OLD, NEW = 'a' * 40, 'b' * 40

    def go(self, dead=(), fails=(), start=OLD, page_down=()):
        self.live, self.ran = start, []

        def run(cmd, **k):
            self.ran.append(cmd[-1])
            self.live = self.live if cmd[-1] in dead else cmd[-1]
            return subprocess.CompletedProcess(cmd, int(cmd[-1] in fails), '', 'no space')

        def get(url):
            if url == 'page' and self.live in page_down:
                raise http.client.IncompleteRead(b'')  # cut off by its restart
            return 200, json.dumps({'commit': self.live}).encode()
        conf = {'run': ['deploy', '{sha}'], 'check': 'version', 'pages': ['page'], 'wait': 6}
        return yesgate.go_live(conf, self.NEW, run, get, lambda s: None)

    def test_it_goes_live_and_says_so(self):
        self.assertEqual((self.go(), self.live), ('live', self.NEW))
        self.assertEqual((self.go(start=self.NEW), self.ran), ('live', []))
        self.assertIn('did not open', self.go(start=self.NEW, page_down=[self.NEW]))  # a deploy cut short is looked at too

    def test_what_breaks_is_put_back(self):
        for kw, why in (({'dead': [self.NEW]}, 'did not start'), ({'page_down': [self.NEW]}, 'did not open'),
                        ({'fails': [self.NEW]}, 'no space')):
            said = self.go(**kw)
            self.assertIn(why, said)
            self.assertIn('the version before is live again', said)
            self.assertEqual(self.live, self.OLD)
        self.assertIn('failed too', self.go(page_down=[self.NEW, self.OLD]))

    def test_no_way_back_means_no_deploy(self):
        self.assertEqual(self.go(start=''), yesgate.LATER)
        self.assertEqual(self.ran, [])


class ANewKey(unittest.TestCase):
    def test_it_becomes_one_pull_request_with_the_code_on_his_screen(self):
        phone, old, calls, told, log, self.open_prs = Phone(), Phone(), [], [], {}, []
        self.touched, self.inside = [yesgate.KEYS_FILE], [old.key, phone.key]

        def gh(args, env):
            calls.append(args)
            if args[-1].endswith('/files?per_page=100'):
                return [{'filename': f} for f in self.touched]
            if args[-1].endswith('/pulls/9'):
                return {'head': {'sha': 'h'}}
            if args[-1].endswith('?ref=h'):
                return {'keys': self.inside}
            if '/contents/' in args[-1]:
                raise RuntimeError('HTTP 404')
            if '/pulls?' in args[-1]:
                return self.open_prs
            return {'default_branch': 'main', 'sha': 's', 'html_url': 'https://github.com/o/hub/pull/9'}
        tools = yesgate.Tools(hub=lambda p, b: told.append(b), gh_json=gh, task_of=None, note=None, busy=None, judge=None,
                              synced=None, send=None, now=lambda: NOW)
        for _ in range(2):
            yesgate.offer_key(tools, 'o/hub', [old.key], {'offer': phone.key}, log)
        puts = [c for c in calls if 'PUT' in c]
        self.assertEqual(len(puts), 1)
        saved = json.loads(base64.b64decode(next(a for a in puts[0] if a.startswith('content='))[8:]))
        self.assertEqual([k['id'] for k in saved['keys']], [old.key['id'], phone.key['id']])
        code = owneryes.key_code(phone.key['key'])
        self.assertTrue(any(a.startswith('title=') and code in a for c in calls for a in c))
        self.assertEqual(told[-1]['offer_pr'], 'https://github.com/o/hub/pull/9')
        self.open_prs, count = [{'html_url': 'https://github.com/o/hub/pull/9'}], len(puts)
        yesgate.offer_key(tools, 'o/hub', [old.key], {'offer': phone.key}, {})  # its memory was lost: found, not made again
        self.assertEqual(len([c for c in calls if 'PUT' in c]), count)
        theirs = Phone().key  # an agent's own key: a look-alike pull request, or a push to the real one
        for touched, inside in (([yesgate.KEYS_FILE], [old.key, theirs]), ([yesgate.KEYS_FILE], [old.key, phone.key, theirs]),
                                ([yesgate.KEYS_FILE], [{**phone.key, 'key': theirs['key']}]),
                                ([yesgate.KEYS_FILE, 'client/yesgate.py'], [old.key, phone.key]), ([], [phone.key]),
                                ([yesgate.KEYS_FILE], [phone.key])):  # the last one drops the key he has
            self.touched, self.inside = touched, inside
            yesgate.offer_key(tools, 'o/hub', [old.key], {'offer': phone.key}, log)
            self.assertEqual((told[-1]['offer_pr'], told[-1]['offer_note']), ('', yesgate.KEY_ALTERED))
        self.touched, self.inside = [yesgate.KEYS_FILE], [old.key, phone.key]
        for error, note in ((ValueError('no JSON'), yesgate.KEY_ALTERED), (RuntimeError('HTTP 502'), None)):
            def broken(args, env, error=error):
                if args[-1].endswith('?ref=h'):
                    raise error
                return gh(args, env)
            tools.gh_json = broken
            with contextlib.suppress(RuntimeError):
                yesgate.offer_key(tools, 'o/hub', [old.key], {'offer': phone.key}, log)
            self.assertEqual((told[-1]['offer_pr'], told[-1].get('offer_note')), ('', note))  # never the old link

    def test_only_a_missing_file_means_no_keys(self):
        def fails(why, seen=True):
            def gh(args, env):
                if args[-1] == 'repos/o/hub' and seen:
                    return {}
                if isinstance(why, str):
                    raise RuntimeError(why)
                return why
            return yesgate.Tools(hub=None, gh_json=gh, task_of=None, note=None, busy=None, judge=None, synced=None,
                                 send=None, now=None)
        self.assertEqual(yesgate.trusted_keys(fails('gh: Not Found (HTTP 404)'), 'o/hub'), [])
        with self.assertRaises(RuntimeError):  # GitHub is down: the unsigned way must not come back
            yesgate.trusted_keys(fails('HTTP 502'), 'o/hub')
        with self.assertRaises(RuntimeError):  # the whole repo is out of sight, which also reads as 404
            yesgate.trusted_keys(fails('HTTP 404', seen=False), 'o/hub')
        for odd in ({}, [], {'keys': [{'id': 1}]}):
            with self.assertRaises(ValueError):
                yesgate.trusted_keys(fails(odd), 'o/hub')
        self.assertEqual(yesgate.trusted_keys(fails({'keys': []}), 'o/hub'), [])


if __name__ == '__main__':
    unittest.main()
