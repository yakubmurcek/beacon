"""What the merge gate does with the owner's one yes (task 2764, client/yesgate.py): passes over fake pull requests, with
the hub's real list (hub/owneryes.py) and a real signature. Then going live and back, and a new passkey."""
import base64
import copy
import json
import os
import subprocess
import sys
import unittest
from typing import ClassVar

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_owneryes import NOW, Phone
from test_task_agent import GateHarness
from test_tasks import ROOT

sys.path[:0] = [os.path.join(ROOT, 'hub'), os.path.join(ROOT, 'client')]
import owneryes
import yesgate

GREEN = [{'name': 'ci', 'conclusion': 'SUCCESS'}]


class TheGate(GateHarness):
    RULES: ClassVar[dict] = dict(GateHarness.RULES, types=['*'], per_day=50)

    def setUp(self):
        super().setUp()
        g = self.agent
        self.phone = Phone()
        self.yes = owneryes.YesList(os.path.join(self.dir.name, 'yes.json'), clock=lambda: g.NOW())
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
        self.assertEqual([got[k] for k in ('title', 'says', 'pick', 'checks', 'state')], ['Change 1', 'You see x.', 'merge', 1, 'ask'])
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

    def test_a_typed_merge_does_not_finish_a_risky_change(self):
        self.risky(1)
        self.assertTrue(self.agent.needs_signed_yes('https://github.com/o/app/pull/1', {}))
        self.assertFalse(self.agent.needs_signed_yes('https://github.com/o/app/pull/2', {}))


class WhyItIsHis(unittest.TestCase):
    def test_the_reason_reads_as_one_plain_area(self):
        for why, area in (('it touches lib/billing/a.ts', 'Money'), ("it adds 'ALTER TABLE t' in hub/x.py", 'Stored data'),
                          ('it touches hub/logins.py', 'Sign-in and keys'), ('it touches .github/workflows/ci.yml', 'Merge rules and checks'),
                          ('it touches client/task-agent (+2)', 'Merge rules and checks'), ('too big to merge on its own', 'Big change'),
                          ('it touches hub/server.py', 'Core of the app'), ('the reviewer calls it risky: mails strangers', 'Risky')):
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
                raise OSError
            return 200, json.dumps({'commit': self.live}).encode()
        conf = {'run': ['deploy', '{sha}'], 'check': 'version', 'pages': ['page'], 'wait': 6}
        return yesgate.go_live(conf, self.NEW, run, get, lambda s: None)

    def test_it_goes_live_and_says_so(self):
        self.assertEqual((self.go(), self.live), ('live', self.NEW))
        self.assertEqual((self.go(start=self.NEW), self.ran), ('live', []))

    def test_what_breaks_is_put_back(self):
        for kw, why in (({'dead': [self.NEW]}, 'did not start'), ({'page_down': [self.NEW]}, 'did not open'),
                        ({'fails': [self.NEW]}, 'no space')):
            said = self.go(**kw)
            self.assertIn(why, said)
            self.assertIn('the version before is live again', said)
            self.assertEqual(self.live, self.OLD)
        self.assertIn('failed too', self.go(page_down=[self.NEW, self.OLD]))

    def test_no_way_back_means_no_deploy(self):
        self.assertIn('no way back', self.go(start=''))
        self.assertEqual(self.ran, [])


class ANewKey(unittest.TestCase):
    def test_it_becomes_one_pull_request_with_the_code_on_his_screen(self):
        phone, old, calls, told, log = Phone(), Phone(), [], [], {}

        def gh(args, env):
            calls.append(args)
            if '/contents/' in args[-1]:
                raise RuntimeError('404')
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


if __name__ == '__main__':
    unittest.main()
