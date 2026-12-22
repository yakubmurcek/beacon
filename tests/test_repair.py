"""Self-repair (hub/repair.py, client/job_repair.py): one test per rule it promises in docs/reference.md."""
import importlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tasks import ROOT, LiveHub

sys.path.insert(0, os.path.join(ROOT, 'hub'))
sys.path.insert(0, os.path.join(ROOT, 'client'))
import repair

T0 = 1_797_000_000.0  # any moment: every rule is about time passed
MIN, HOUR, DAY = 60, 3600, 86400


class FakeTasks:
    def __init__(self):
        self.rows, self.notes = {}, []

    def create(self, fields, author):
        tid = len(self.rows) + 1
        self.rows[tid] = {'id': tid, 'updated_at': T0, **fields}
        return self.rows[tid]

    def update(self, tid, fields):
        self.rows[tid].update(fields)

    def comment(self, tid, text, author):
        self.notes.append((tid, text))

    def list(self, status='open', limit=500):
        return [t for t in self.rows.values() if t['status'] == status]


class Rules(unittest.TestCase):
    """The hub's side, driven by hand: what the machines report, what the worker says, and the clock."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, 'repairs.json')
        self.jobs, self.told, self.talk = {}, [], []
        self.tasks = FakeTasks()
        self.r = repair.Repairs(self.path, lambda: self.jobs, self.tasks, self.told.append, None, lambda: self.talk)
        self.r.switch(True)
        self.now = T0

    def job(self, name='nightly', why='exit code 1', machine='devbox', **rule):
        wf = {'name': name, 'title': f'{name} copy', 'why': 'keeps the numbers fresh', 'area': 'work',
              'repair': {'mode': 'on', 'retry': False, 'repo': 'app', 'live': True, **rule}}
        pol = repair.policy(wf)
        if pol:
            self.jobs[name] = {'policy': pol, 'units': [{
                'id': f'systemd:{name}', 'name': name, 'machine': machine, 'kind': 'timer', 'status': 'failed', 'why': why,
                'bad_since': self.now, 'last_start': self.now - 5, 'next_run': self.now + DAY}]}
        return pol

    def unit(self, name='nightly', **now):
        self.jobs[name]['units'][0].update(now)

    def pass_(self, after=0):
        self.now += after
        self.r.tick(self.now)

    def next(self, after=0, held=''):
        self.pass_(after)
        return self.r.next(held, self.now)

    def done(self, **said):
        self.r.done({'job': 'nightly', **said}, self.now)
        self.pass_()

    def look(self, **answer):
        """An agent starts and answers."""
        o = self.next()
        self.assertEqual(o['do'], 'look')
        self.now += 5 * MIN
        self.done(did='look', **answer)
        return o

    def runs(self, ok=True, name='nightly'):
        """The job ran just now."""
        self.unit(name, status='ok' if ok else 'failed', last_start=self.now, why=None if ok else 'exit code 1')
        self.pass_()

    def phase(self, name='nightly'):
        return (self.r.view(self.now)['jobs'].get(name) or {}).get('phase')

    # -------------------------------------------------------- which jobs, and the switch

    def test_a_job_the_registry_says_nothing_about_is_never_touched(self):
        self.assertIsNone(repair.policy({'name': 'x'}))
        self.assertIsNone(repair.policy({'name': 'x', 'repair': {'mode': 'never'}}))
        self.assertIsNone(repair.policy({'name': 'x', 'state': 'off', 'repair': {'mode': 'on'}}))
        self.assertIsNone(repair.policy({'name': 'job-repair', 'repair': {'mode': 'on'}}), 'it never repairs itself')

    def test_a_job_that_reaches_people_or_money_is_shadow_whatever_its_mode(self):
        for risk in ('people', 'money', 'data'):
            self.assertTrue(repair.policy({'name': 'x', 'repair': {'mode': 'on', 'risk': risk}})['shadow'], risk)
        self.assertFalse(repair.policy({'name': 'x', 'repair': {'mode': 'on'}})['shadow'])

    def test_it_is_off_until_switched_on_and_off_stops_everything(self):
        fresh = repair.Repairs(self.path + '.new', lambda: self.jobs)
        self.assertFalse(fresh.view()['on'])
        self.job()
        fresh.tick(T0)
        self.assertEqual(fresh.next(), {'do': None, 'on': False})
        self.assertEqual(self.next()['do'], 'look')
        self.r.switch(False)
        self.assertEqual(self.r.view()['jobs'], {})
        self.assertIsNone(self.next(HOUR)['do'])
        self.assertEqual(
            self.r.done({'did': 'look', 'job': 'nightly', 'verdict': 'rerun'}), {'ok': False}, 'a late answer changes nothing'
        )
        self.assertFalse(self.r.owns('devbox', 'nightly'), 'the ordinary alarms speak again')

    def test_a_record_that_does_not_read_is_off_and_kept(self):
        with open(self.path, 'w', encoding='utf-8') as f:
            f.write('{half')
        with self.assertLogs('beacon.repair', 'WARNING'):
            self.assertFalse(self.r.view()['on'])
            self.job()
            self.pass_()
            self.assertRaises(ValueError, self.r.switch, True)
        with open(self.path, encoding='utf-8') as f:
            self.assertEqual(f.read(), '{half')

    # -------------------------------------------------------- the plain retry

    def test_a_job_safe_to_repeat_is_run_again_first_and_nobody_hears_when_that_helps(self):
        self.job(why='connection refused', retry=True)
        self.assertIsNone(self.next()['do'], 'not at once: it backs off')
        self.assertEqual(self.next(5 * MIN)['do'], 'run')
        self.assertIsNone(self.next()['do'], 'started once')
        self.now += MIN
        self.runs()
        self.assertEqual(self.phase(), 'fixed')
        self.assertEqual((self.told, self.tasks.rows), ([], {}))
        self.assertIn('it ran again and worked', self.r.view(self.now)['jobs']['nightly']['words'])

    def test_two_retries_then_an_agent(self):
        self.job(why='connection refused', retry=True)
        self.pass_()
        for wait in repair.RETRY_WAITS:
            self.assertEqual(self.next(wait)['do'], 'run')
            self.now += MIN
            self.unit(status='failed', last_start=self.now)
            self.pass_()
        self.assertEqual(self.next()['do'], 'look')

    def test_no_retry_for_a_job_not_marked_or_a_cause_that_will_not_pass(self):
        self.job(why='connection refused')
        self.assertEqual(self.next()['do'], 'look')
        self.r.switch(False)
        self.r.switch(True)
        self.job(why='command not found', retry=True)
        self.assertEqual(self.next()['do'], 'look')

    def test_a_retry_that_keeps_helping_hides_something(self):
        for _ in range(repair.FLAPS):
            self.job(why='connection refused', retry=True)
            self.pass_()
            self.assertEqual(self.next(5 * MIN)['do'], 'run')
            self.now += MIN
            self.runs()
            self.now += HOUR
        self.job(why='connection refused', retry=True)
        self.assertEqual(self.next()['do'], 'look')

    def test_a_job_that_runs_again_in_a_moment_gets_that_run_before_an_agent(self):
        self.job()
        self.unit(next_run=T0 + 2 * MIN)
        self.assertIsNone(self.next()['do'])
        self.now += 2 * MIN
        self.runs()
        self.assertEqual((self.phase(), self.told), ('fixed', []))

    # -------------------------------------------------------- one agent, never two

    def test_one_agent_per_failure_and_one_at_a_time(self):
        self.job()
        self.job('other', machine='box2')
        self.assertEqual(self.next()['do'], 'look')
        for _ in range(5):
            self.assertIsNone(self.next(MIN)['do'])
        self.assertEqual(len(self.tasks.rows), 1)
        self.done(did='look', verdict='unknown', cause='A mystery')
        self.assertEqual(self.next()['job'], 'other')
        self.assertEqual(self.phase(), 'needs_you')

    def test_none_starts_while_somebody_is_on_it(self):
        self.job()
        self.tasks.create({'title': 'Fix nightly copy on devbox', 'status': 'doing', 'tags': []}, 'someone')
        self.assertIsNone(self.next()['do'])
        self.assertIn('Somebody is on it already', self.r.view(self.now)['jobs']['nightly']['words'])
        self.tasks.rows.clear()
        self.talk.append('why does nightly fail?')
        self.assertIsNone(self.next()['do'])
        self.talk.clear()
        self.assertEqual(self.next()['do'], 'look')

    def test_its_task_never_reaches_another_agent(self):
        self.job()
        self.look(verdict='owner', step='Plug it in')
        self.assertEqual(self.tasks.rows[1]['status'], 'todo')
        self.assertIn('parked', self.tasks.rows[1]['tags'])
        self.assertNotIn('claude', self.tasks.rows[1]['tags'])
        for part in ('## Goal', '## Done-test', '## Steps'):
            self.assertIn(part, self.tasks.rows[1]['body'])

    # -------------------------------------------------------- the proof

    def test_a_repair_is_proven_by_the_next_run_not_by_the_agent(self):
        self.job()
        self.look(
            verdict='fix',
            cause='A renamed column',
            fix='It reads the new name.',
            pr='https://github.com/o/app/pull/1',
            gate=True,
        )
        self.assertEqual(self.phase(), 'proving')
        self.assertEqual(self.next()['do'], 'pr')
        self.done(did='pr', state='MERGED', at=self.now)
        self.assertEqual(self.phase(), 'proving')
        self.assertEqual(self.tasks.rows[1]['status'], 'doing')
        self.now += 10 * HOUR
        self.runs()
        self.assertEqual(self.phase(), 'fixed')
        self.assertEqual((self.told, self.tasks.rows[1]['status']), ([], 'done'))
        self.assertIn('It reads the new name', self.r.view(self.now)['jobs']['nightly']['words'])

    def test_a_repair_that_fails_is_told_once_and_not_repaired_again(self):
        self.job(retry=True, why='command not found')
        self.look(verdict='rerun', cause='A service was down')
        self.assertEqual(self.next()['do'], 'run')
        self.now += MIN
        self.unit(status='failed', last_start=self.now)
        for _ in range(4):
            self.pass_(10 * MIN)
        self.assertEqual((self.phase(), len(self.told)), ('needs_you', 1))
        self.assertIsNone(self.next(HOUR)['do'])
        n = self.told[0]
        self.assertEqual(n['level'], 'normal', 'the digest: quiet at night')
        self.assertFalse(n['title'].startswith('🔴'))
        for part in ('👉', 'Why: A service was down.', 'What it is for: keeps the numbers fresh.', 'Tried: '):
            self.assertIn(part, n['body'])

    def test_broken_again_after_a_repair_goes_to_him_not_into_a_loop(self):
        self.job(retry=True, why='command not found')
        self.look(verdict='rerun', cause='A service was down')
        self.next()
        self.now += MIN
        self.runs()
        self.assertEqual(self.phase(), 'fixed')
        self.now += 2 * DAY
        self.job(retry=True, why='command not found')
        self.assertIsNone(self.next()['do'])
        self.assertEqual((self.phase(), len(self.told)), ('needs_you', 1))

    def test_a_red_run_before_the_merge_could_reach_the_machine_proves_nothing(self):
        self.job()
        self.look(verdict='fix', fix='x', pr='https://github.com/o/app/pull/1', gate=True)
        self.next()
        self.done(did='pr', state='MERGED', at=self.now)
        self.now += 5 * MIN
        self.unit(status='failed', last_start=self.now)
        self.pass_()
        self.assertEqual(self.phase(), 'proving')
        self.now += 3 * HOUR
        self.unit(last_start=self.now)
        self.pass_()
        self.assertEqual(self.phase(), 'needs_you')

    def test_after_the_merge_a_job_safe_to_repeat_is_run_to_prove_it(self):
        self.job(retry=True, why='command not found')
        self.look(verdict='fix', fix='x', pr='https://github.com/o/app/pull/1', gate=True)
        self.next()
        self.done(did='pr', state='MERGED', at=self.now)
        self.assertIsNone(self.next()['do'], 'the merge needs a while to reach the machine')
        self.assertEqual(self.next(repair.PROVE_WAITS[0])['do'], 'run')
        self.assertIsNone(self.next(MIN)['do'])
        self.runs()
        self.assertEqual((self.phase(), self.told), ('fixed', []))

    def test_no_run_to_prove_it_is_said_not_assumed(self):
        self.job(retry=True, why='command not found')
        self.look(verdict='rerun')
        self.next()
        self.unit(status='running')
        self.pass_(MIN)
        self.unit(status='unknown')
        self.pass_(repair.PROVE_SEC + MIN)
        self.assertEqual(self.phase(), 'needs_you')
        self.assertIn('nothing proves it', self.told[0]['body'])

    def test_an_always_on_job_works_again_once_it_stays_up(self):
        self.job()
        self.unit(kind='daemon')
        self.pass_()
        self.unit(status='ok', last_start=self.now + 1)
        self.pass_(2 * MIN)
        self.assertNotEqual(self.phase(), 'fixed', 'a crash loop is up between two crashes')
        self.pass_(repair.STEADY_SEC)
        self.assertEqual(self.phase(), 'fixed')

    def test_without_a_gate_or_a_way_to_the_machine_he_is_told_the_step(self):
        self.job(live=False)
        self.look(verdict='fix', fix='It waits for the network.', pr='https://github.com/o/setup/pull/2', gate=False)
        self.assertIn('Merge the repair', self.told[0]['body'])
        self.assertEqual(self.told[0]['link'], 'https://github.com/o/setup/pull/2')
        self.assertFalse(self.r.view(self.now)['jobs']['nightly']['again'], 'no second repair while one waits')
        self.assertEqual(self.next()['do'], 'pr')
        self.done(did='pr', state='MERGED', at=self.now)
        self.assertIn('install the merged repair', self.told[1]['body'])
        self.now += DAY
        self.runs()
        self.assertEqual(self.phase(), 'fixed')
        self.assertTrue(self.told[-1]['resolved'], 'what he was told about is taken back')

    # -------------------------------------------------------- what is never an agent's

    def test_causes_only_his_hands_fix_never_start_an_agent(self):
        for why in ("cannot open 'vault': no such pool", 'No space left on device', 'HTTP 401', 'Permission denied (publickey)',
                    'insufficient scope', 'insufficient credit'):
            with self.subTest(why):
                self.r.switch(False)
                self.r.switch(True)
                self.told.clear()
                self.job(why=why, retry=True)
                self.assertIsNone(self.next()['do'])
                self.assertIsNone(self.next(HOUR)['do'])
                self.assertEqual((self.phase(), len(self.told)), ('needs_you', 1))

    def test_every_hands_only_cause_is_one_the_history_can_say(self):
        said = {words for _rx, words in repair.jobruns.CAUSES}
        self.assertEqual(set(repair.HANDS) - said, set())
        self.assertEqual({c for c in repair.PASSING if 'had an error of its own' not in c} - said, set())

    def test_one_missing_disk_is_one_notice_for_all_its_jobs(self):
        for name in ('backup', 'snapshots', 'health'):
            self.job(name, why='no such pool', step='Plug the two archive disks back in.')
        self.pass_()
        self.pass_(HOUR)
        self.assertEqual(len(self.told), 1)
        self.assertIn('3 jobs on devbox', self.told[0]['title'])
        self.assertIn('👉 Plug the two archive disks back in.', self.told[0]['body'])
        self.now += DAY
        self.runs(name='backup')
        self.assertEqual(len(self.told), 1, 'not over while two still wait')
        self.runs(name='snapshots')
        self.runs(name='health')
        self.assertTrue(self.told[-1]['resolved'])
        self.assertEqual(self.told[-1]['key'], self.told[0]['key'])

    def test_a_shadow_job_is_looked_at_and_nothing_is_changed_until_he_taps(self):
        self.job(risk='people', retry=True, why='connection refused')
        o = self.look(verdict='rerun', cause='The mail service was down')
        self.assertFalse(o['act'])
        self.assertEqual(self.phase(), 'needs_you')
        self.assertIsNone(self.next(HOUR)['do'])
        self.assertIn('Nothing was changed', json.dumps(self.r.view(self.now), ensure_ascii=False))
        self.r.again('nightly', self.now)
        self.assertTrue(self.next()['act'], 'his tap is his yes, for this failure')

    # -------------------------------------------------------- limits

    def test_the_day_has_a_limit(self):
        for i in range(repair.DAY_RUNS + 1):
            self.job(f'job{i}', machine=f'box{i}')
        for _ in range(repair.DAY_RUNS):
            o = self.next()
            self.r.done({'did': 'look', 'job': o['job'], 'verdict': 'owner', 'step': 'x'}, self.now)
        self.assertIsNone(self.next(HOUR)['do'])
        waiting = next(j for j in self.r.view(self.now)['jobs'].values() if j['phase'] == 'looking')
        self.assertIn('are used', waiting['words'])
        self.assertEqual(self.next(23 * HOUR)['do'], 'look')

    def test_repairs_that_do_not_hold_pause_it_and_he_hears_once(self):
        for i in range(repair.MISSES + 1):
            self.job(f'job{i}', machine=f'box{i}')
        for _ in range(repair.MISSES):
            o = self.next()
            self.r.done({'did': 'look', 'job': o['job'], 'verdict': 'unknown'}, self.now)
        self.assertIsNone(self.next()['do'])
        self.pass_(HOUR)
        self.assertEqual(sum(n['key'] == 'repair:paused' for n in self.told), 1)
        self.assertEqual(self.next(repair.PAUSE_SEC - HOUR + MIN)['do'], 'look')

    def test_the_agents_own_stop_holds_agents_but_not_retries(self):
        self.job()
        self.job('light', why='connection refused', retry=True)
        self.pass_()
        self.assertEqual(self.next(5 * MIN, held='The agents are stopped')['job'], 'light')
        self.assertIsNone(self.next(held='The agents are stopped')['do'])
        self.assertIn('The agents are stopped.', self.r.view(self.now)['jobs']['nightly']['words'])

    def test_an_agent_that_never_comes_back_is_not_waited_for(self):
        self.job()
        self.assertEqual(self.next()['do'], 'look')
        self.job('other', machine='box2')
        self.jobs['nightly']['units'].clear()  # its machine went to sleep meanwhile
        self.pass_(repair.LOST_SEC + MIN)
        self.assertEqual((self.phase(), len(self.told)), ('needs_you', 1))
        self.assertEqual(self.next()['job'], 'other', 'a lost run holds nobody else up')

    def test_nobody_got_to_it_in_a_day_he_hears(self):
        self.job()
        self.next(held='The agents are stopped')
        self.pass_(repair.WAIT_SEC + MIN)
        self.assertEqual((self.phase(), len(self.told)), ('needs_you', 1))

    def test_many_jobs_of_one_machine_at_once_are_the_machine(self):
        for i in range(repair.STORM):
            self.job(f'job{i}')
        self.assertIsNone(self.next()['do'])
        self.assertEqual(len(self.told), 1)
        self.assertIn('Check devbox itself', self.told[0]['body'])

    # -------------------------------------------------------- Try again

    def test_try_again_after_his_step_runs_the_job_once(self):
        self.job(why='no such pool', retry=True)
        self.pass_()
        self.r.again('nightly', self.now)
        self.assertEqual(self.next()['do'], 'run')
        self.now += MIN
        self.runs()
        self.assertEqual(self.phase(), 'fixed')

    def test_try_again_with_the_disk_still_gone_tells_him_again_and_starts_no_agent(self):
        self.job(why='no such pool', retry=True)
        self.pass_()
        self.r.again('nightly', self.now)
        self.next()
        self.now += MIN
        self.unit(status='failed', last_start=self.now)
        self.assertIsNone(self.next()['do'])
        self.assertEqual((self.phase(), len(self.told)), ('needs_you', 2))

    def test_try_again_says_why_not(self):
        self.assertRaises(ValueError, self.r.again, 'nightly')
        self.job()
        self.next()
        self.assertRaises(ValueError, self.r.again, 'nightly')

    # -------------------------------------------------------- the ordinary alarms

    def test_alarms_stay_quiet_only_while_somebody_handles_the_job(self):
        self.job()
        keys = ('job:devbox:systemd:nightly', 'job:devbox:systemd:nightly:gone')
        with mock.patch('repair.time.time', lambda: self.now):
            self.assertFalse(self.r.silences(keys[0]), 'no worker yet')
            self.next()
            self.assertTrue(all(map(self.r.silences, keys)))
            self.assertTrue(self.r.silences('failed-nightly.service', '🖥️ devbox'))
            self.assertFalse(self.r.silences('failed-nightly.service', '🖥️ otherbox'))
            self.assertFalse(self.r.silences('job:devbox:systemd:someone-elses'))
            self.assertFalse(self.r.silences('machine:devbox:disk'))
            self.now += MIN
            with mock.patch.object(self.r, 'facts', side_effect=OSError), self.assertLogs('beacon.repair', 'ERROR'):
                self.assertFalse(self.r.silences(keys[0]), 'when in doubt the alarm speaks')
            self.now += repair.WORKER_SEC + MIN
            self.assertFalse(self.r.silences(keys[0]), 'the worker died: the alarm speaks')

    def test_facts_leave_out_a_machine_that_is_asleep(self):
        doc = {'workflow': [{'name': 'nightly', 'repair': {'mode': 'on'}}, {'name': 'quiet'}]}
        box = {'machine': 'devbox', 'online': True, 'jobs': [{'name': 'nightly', 'id': 'systemd:nightly', 'status': 'failed'}]}

        def units(_doc, machines, name):
            return [{'machine': m['machine'], 'name': j['name']} for m in machines for j in m['jobs'] if j['name'] == name]
        self.assertEqual(repair.facts_from(doc, [box], units)['nightly']['units'][0]['machine'], 'devbox')
        self.assertEqual(repair.facts_from(doc, [dict(box, online=False)], units)['nightly']['units'], [])
        self.assertEqual(list(repair.facts_from(doc, [box], units)), ['nightly'])


class Routes(LiveHub, unittest.TestCase):
    """Who may ask and tell (hub/server.py)."""

    def setUp(self):
        super().setUp()
        self.jobs = {}
        self.server.Handler.repairs = repair.Repairs(os.path.join(self.tmp.name, 'repairs.json'), lambda: self.jobs)
        self.addCleanup(delattr, self.server.Handler, 'repairs')

    def test_only_he_or_the_token_and_try_again_only_he(self):
        token = {'Authorization': 'Bearer tok'}
        self.assertEqual(self.call('/api/repairs')[0], 401)
        self.assertEqual(self.call('/api/repairs/switch', {'on': True})[0], 401)
        self.assertFalse(self.call('/api/repairs', headers=token)[1]['on'])
        self.assertTrue(self.call('/api/repairs/switch', {'on': True}, token)[1]['on'])
        self.assertEqual(self.call('/api/repairs/next', {}, token), (200, {'do': None, 'on': True}))
        self.assertEqual(self.call('/api/repairs/again', {'job': 'x'}, token)[0], 403, 'an agent never says his yes')
        code, said = self.call('/api/repairs/again', {'job': 'x'}, self.me())
        self.assertEqual((code, 'Nothing to try again' in said['error']), (409, True))
        self.assertFalse(self.call('/api/repairs/switch', {'on': False}, self.me())[1]['on'])

    def test_a_boxs_own_alarm_for_a_handled_job_is_kept_out_of_the_inbox(self):
        posted = []
        self.server.Handler.notify = mock.Mock(post=lambda n: posted.append(n) or {'id': 1})
        self.addCleanup(delattr, self.server.Handler, 'notify')
        r = self.server.Handler.repairs
        r.switch(True)
        r.next()
        self.jobs['nightly'] = {'policy': {}, 'units': [{'name': 'nightly', 'machine': 'devbox', 'status': 'failed'}]}
        note = {'key': 'failed-nightly.service', 'source': '🖥️ devbox', 'title': 'x'}
        self.assertEqual(self.call('/api/notify', note, {'Authorization': 'Bearer tok'})[1]['state'], 'self-repair')
        self.assertEqual(
            self.call('/api/notify', dict(note, key='failed-other.service'), {'Authorization': 'Bearer tok'})[1]['id'], 1
        )
        self.assertEqual(len(posted), 1)


class Worker(unittest.TestCase):
    """client/job_repair.py: what the code around the model lets through."""

    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {'TASK_AGENT_STATE': d, 'TASK_AGENT_CONTROL': d}):
            sys.modules.pop('job_repair', None)
            cls.w = importlib.import_module('job_repair')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tree, self.copy = os.path.join(tmp.name, 'tree'), os.path.join(tmp.name, 'copy')
        self.write(self.tree, 'job/pull.py', 'print(1)\n')
        self.write(self.tree, 'job/other.py', 'print(2)\n')
        self.write(self.tree, 'secrets/list.txt', 'none\n')
        for args in (['init', '-q'], ['add', '.'], ['-c', 'user.name=t', '-c', 'user.email=t@example.com', 'commit', '-qm', 'x']):
            subprocess.run(['git', *args], cwd=self.tree, check=True, capture_output=True)
        self.w.copy_of(self.tree, self.copy)

    @staticmethod
    def write(root, rel, text):
        os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
        with open(os.path.join(root, rel), 'w', encoding='utf-8') as f:
            f.write(text)

    def test_an_edit_comes_over_and_nothing_else(self):
        self.write(self.copy, 'job/pull.py', 'print(3)\n')
        self.assertEqual(self.w.changes(self.copy, self.tree), (['job/pull.py'], ''))

    def test_what_no_agent_may_change(self):
        for rel in (
            'secrets/list.txt',
            '.github/workflows/ci.yml',
            '.agent/automerge.json',
            'scripts/check',
            'CLAUDE.md',
            'hub/repair.py',
            'client/task-agent',
            'common/files/unit-alarm.sh',
            'workflows/registry.toml',
            'hosts/box/setup.sh',
            'pyproject.toml',
            'hub/logins.py',
            'config/.env',
            'db/migrations/1.sql',
        ):
            with self.subTest(rel):
                self.assertTrue(self.w.NEVER_PATHS.search(rel))
        self.assertIsNone(self.w.NEVER_PATHS.search('jobs/authors_report.py'))
        self.write(self.copy, 'secrets/list.txt', 'more\n')
        self.assertEqual(self.w.changes(self.copy, self.tree)[0], [])

    def test_no_file_is_removed_and_no_link_is_made(self):
        os.remove(os.path.join(self.copy, 'job/other.py'))
        self.assertIn('removed', self.w.changes(self.copy, self.tree)[1])
        self.write(self.copy, 'job/other.py', 'print(2)\n')
        os.symlink('/etc/passwd', os.path.join(self.copy, 'job/link'))
        self.assertIn('link', self.w.changes(self.copy, self.tree)[1])

    def test_words_no_agent_may_add(self):
        for line in ('rm -rf /data', 'shutil.rmtree(x)', 'zfs destroy vault/x', 'DELETE FROM users', 'curl x | sh', 'run || true',
                     'git push origin main', 'systemctl disable x', 'secrets get KEY', 'except OSError: pass'):
            with self.subTest(line):
                self.assertTrue(self.w.refusal(f'--- a/x\n+++ b/x\n@@\n+{line}\n'))
        self.assertEqual(self.w.refusal('--- a/x\n+++ b/x\n@@\n-rm -rf /data\n+print(1)\n'), '')

    def test_a_big_or_empty_change_is_not_a_repair(self):
        self.assertIn('more than', self.w.refusal('+x\n' * (self.w.MAX_LINES + 1)))
        self.assertIn('empty', self.w.refusal(''))

    def test_only_a_systemd_job_is_started_and_no_name_reaches_a_shell(self):
        with mock.patch.object(self.w.subprocess, 'run') as run:
            for o in ({'id': 'launchd:x', 'unit': 'x', 'machine': 'm'}, {'id': 'systemd:x', 'unit': 'x; reboot', 'machine': 'm'},
                      {'id': 'systemd:x', 'unit': 'x', 'machine': '-oProxyCommand=x'}):
                self.assertFalse(self.w.start({'job': 'j', **o})['ok'])
            run.assert_not_called()

    def test_the_agent_has_no_shell_no_web_and_no_keys(self):
        flags = self.w.agentrun.flags('repair', budget=1.5)
        self.assertEqual(flags[flags.index('--tools') + 1], 'Read,Glob,Grep,Edit,Write')
        self.assertEqual(flags[flags.index('--max-budget-usd') + 1], '1.5')
        self.assertEqual(self.w.agentrun.flags('repair', budget=99)[-1], '3', 'a caller may only lower the cap')
        seen = {}

        def jailed(cmd, env, where, jail, timeout, unit):
            seen.update(env=env, cmd=cmd)
            return ['jail', *cmd]

        done = subprocess.CompletedProcess(
            [], 0, json.dumps({'structured_output': {'verdict': 'unknown'}, 'total_cost_usd': 0.1}), ''
        )
        o = {
            'job': 'j',
            'unit': 'j',
            'machine': 'm',
            'minutes': 1,
            'usd': 1,
            'cause': 'c',
            'policy': {'title': 't', 'why': '', 'retry': False},
        }
        with mock.patch.dict(os.environ, {'GH_TOKEN': 'x', 'TASKS_TOKEN': 'y'}), mock.patch.multiple(
                self.w.ta, jailed=jailed, login_lasts=lambda s: True, stop_unit=lambda u: None, log_run=lambda: None,
                spend=lambda *a: None, run_timed=lambda run, *a, **k: seen.update(run=run) or done):
            self.assertEqual(self.w.ask(o, '/w', True), ({'verdict': 'unknown'}, ''))
        self.assertFalse({'GH_TOKEN', 'TASKS_TOKEN'} & set(seen['env']))
        self.assertIn('TemporaryFileSystem=/etc:ro', ' '.join(seen['run']))

    def test_the_kill_switch_stops_a_running_agent(self):
        with mock.patch.multiple(self.w.ta, stopped=lambda: '', paused=lambda: False):
            with mock.patch.object(self.w, 'hub', lambda path, body=None: {'on': True, 'jobs': {'j': {}}}):
                self.assertEqual(self.w.off_now('gone'), 'self-repair was switched off')
            with mock.patch.object(self.w, 'hub', lambda path, body=None: {'on': True, 'jobs': {'j': {'phase': 'looking'}}}):
                self.assertEqual(self.w.off_now('j'), '')
            with mock.patch.object(self.w, 'hub', lambda path, body=None: {'on': False, 'jobs': {}}):
                self.assertTrue(self.w.off_now('j'))
        with mock.patch.multiple(self.w.ta, stopped=lambda: 'stop', paused=lambda: False):
            self.assertTrue(self.w.off_now('j'))


if __name__ == '__main__':
    unittest.main()
