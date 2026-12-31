"""Machines and background jobs: what the hub shows at /api/machines and when it tells him."""
import datetime
import importlib
import json
import os

os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')  # the example settings, never the box's own
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, 'collector'), os.path.join(ROOT, 'hub')]

import host  # noqa: E402
import machines  # noqa: E402
from store import Store  # noqa: E402

collect = importlib.import_module('collect')  # the collector, from the path set above


def job(name, state='ok', **kw):
    return dict({'id': 'systemd:' + name, 'name': name, 'kind': 'timer', 'desc': None, 'state': state,
                 'last_run': None, 'next_run': None, 'code': None, 'alarm': False, 'alarm_failed': False,
                 'why': None}, **kw)


class Box(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.dir.name, 'u.db'), 'Europe/Prague')
        self.m = machines.Machines(self.store, alarms=False)
        self.m._ts = (time.time() + 10 ** 6, {})  # no tailscale in tests
        self.sent = []

    def tearDown(self):
        self.dir.cleanup()

    def send(self, text, key, quiet=False):
        self.sent.append((key, text))
        return True

    def push(self, name, jobs, at=None, disks=()):
        at = at or time.time()
        self.m.save(name, {'stats': {'disks': list(disks)}, 'versions': {}, 'jobs': jobs, 'jobs_at': at})
        with self.store.connect() as con:
            con.execute('INSERT OR REPLACE INTO live(machine, seen_at, sessions) VALUES (?, ?, ?)', (name, at, '[]'))

    def age(self, table, sec):
        """Everything stored happened `sec` earlier."""
        with self.store.connect() as con:
            if table == 'jobs_seen':
                con.execute('UPDATE jobs_seen SET first_seen = first_seen - ?, last_seen = last_seen - ?, '
                            'bad_since = bad_since - ?', (sec, sec, sec))
            else:
                con.execute(f'UPDATE {table} SET seen_at = seen_at - ?', (sec,))

    def started(self, sec):
        """Every job stored first showed up `sec` earlier (it has run all along: scans kept last_seen fresh)."""
        with self.store.connect() as con:
            con.execute('UPDATE jobs_seen SET first_seen = first_seen - ?', (sec,))

    def baseline(self):
        self.m.tick(send=self.send)
        self.sent.clear()

    def keys(self):
        return [k for k, _ in self.sent]


class PhoneDown(Box):
    def test_a_dead_push_channel_shows_on_the_hubs_card(self):
        hub = machines.HUB_MACHINE
        self.push(hub, [])
        old = machines.PHONE
        machines.PHONE = lambda now: 'phone pings are off: the hub has no push key'
        try:
            card = next(m for m in self.m.view()['machines'] if m['machine'] == hub)
            self.assertIn('phone pings are off: the hub has no push key', card['problems'])
            self.assertEqual(card['state'], 'warn')
            machines.PHONE = lambda now: None
            card = next(m for m in self.m.view()['machines'] if m['machine'] == hub)
            self.assertEqual(card['problems'], [])
        finally:
            machines.PHONE = old


class StuckUpdate(Box):
    def problems(self, collector, lacks_since):
        machines._MISSING.clear()
        old = machines.missing_since
        machines.missing_since = lambda c, now: lacks_since if c == collector else None
        self.addCleanup(setattr, machines, 'missing_since', old)
        self.m.save('gamer', {'stats': {'disks': []}, 'versions': {'collector': collector}, 'jobs': [],
                                'jobs_at': time.time()})
        with self.store.connect() as con:
            con.execute('INSERT OR REPLACE INTO live(machine, seen_at, sessions) VALUES (?, ?, ?)',
                        ('gamer', time.time(), '[]'))
        return next(m for m in self.m.view()['machines'] if m['machine'] == 'gamer')['problems']

    def test_a_box_missing_hours_old_code_is_told(self):
        self.assertIn('its collector stopped updating 6 h ago', self.problems('2e4825e 2026-11-22', time.time() - 6 * 3600))

    def test_normal_lag_and_current_code_are_quiet(self):
        self.assertEqual(self.problems('2e4825e 2026-11-22', time.time() - 3600), [])
        self.assertEqual(self.problems('86847d9 2026-11-22', None), [])

    def test_the_real_git_answer(self):
        head = machines.subprocess.run(['git', '-C', machines._HERE, 'rev-parse', 'HEAD'], capture_output=True,
                                       text=True).stdout.strip()
        machines._MISSING.clear()
        self.assertIsNone(machines.missing_since(head[:7] + ' 2026-11-22', time.time()))
        self.assertIsNone(machines.missing_since('not-a-hash', time.time()))


class Alarms(Box):
    def test_first_pass_is_one_summary_of_what_is_already_broken(self):
        self.push('devbox', [job('khazix', 'failed', why='HTTP 503'), job('disk-watch')])
        self.m.tick(send=self.send)
        self.assertEqual(self.keys(), ['_baseline'])
        self.assertIn('khazix keeps failing', self.sent[0][1])
        self.sent.clear()
        self.m.tick(send=self.send)
        self.assertEqual(self.sent, [])  # already told

    def test_failed_job_waits_out_the_blip_grace(self):
        self.baseline()
        self.push('devbox', [job('sync', 'failed')])
        self.m.tick(send=self.send)
        self.assertEqual(self.sent, [])
        self.age('jobs_seen', machines.FAIL_GRACE_SEC + 5)
        self.push('devbox', [job('sync', 'failed', why='could not resolve host')])
        self.m.tick(send=self.send)
        self.assertEqual(self.keys(), ['job:devbox:systemd:sync'])
        self.assertTrue(self.sent[0][1].startswith('🔴 devbox: sync keeps failing'))

    def test_a_full_disk_is_told_once_and_fixed_when_it_has_room(self):
        self.baseline()
        full = {'mount': 'C:', 'size': 1000, 'free': 40}
        self.push('gamer', [job('sync')], disks=[full])
        self.m.tick(send=self.send)
        self.m.tick(send=self.send)
        self.assertEqual(self.sent, [('machine:gamer:disk', '🔴 gamer: disk C: 96% full\n👉 reply here: free space on gamer')])
        self.sent.clear()
        self.age('live', 3 * machines.SILENT_SEC)  # asleep: neither fixed nor told again
        self.m.tick(send=self.send)
        self.assertEqual(self.sent, [])
        for free in (105, 40, 105):  # hovering at the line: no fixed line, no second alarm
            self.push('gamer', [job('sync')], disks=[dict(full, free=free)])
            self.m.tick(send=self.send)
        self.push('gamer', [job('sync')], disks=[])  # a pass without numbers is not a fix
        self.m.tick(send=self.send)
        self.assertEqual(self.sent, [])
        self.push('gamer', [job('sync')], disks=[dict(full, free=130)])
        self.m.tick(send=self.send)
        self.assertEqual(self.sent, [('machine:gamer:disk:ok', '🟢 fixed: gamer: disk C: 96% full')])

    def test_the_full_disk_is_fixed_even_while_another_sits_near_the_line(self):
        self.baseline()
        c, d = {'mount': 'C:', 'size': 1000, 'free': 40}, {'mount': 'D:', 'size': 1000, 'free': 110}
        self.push('gamer', [job('sync')], disks=[c, d])
        self.m.tick(send=self.send)
        self.sent.clear()
        self.push('gamer', [job('sync')], disks=[dict(c, free=500), d])  # D: at 89%: not full, not roomy
        self.m.tick(send=self.send)
        self.assertEqual(self.sent, [('machine:gamer:disk:ok', '🟢 fixed: gamer: disk C: 96% full')])

    def test_a_full_usb_disk_shows_but_never_alarms(self):
        self.baseline()
        usb = {'mount': '/mnt/red', 'size': 1000, 'free': 5, 'external': True, 'ro': True}
        self.push('devbox', [job('sync')], disks=[{'mount': '/', 'size': 1000, 'free': 500}, usb])
        self.m.tick(send=self.send)
        self.assertEqual(self.sent, [])
        box = next(m for m in self.m.view()['machines'] if m['machine'] == 'devbox')
        self.assertEqual(box['problems'], [])
        self.assertEqual([(d['label'], d.get('external'), d.get('ro')) for d in box['stats']['disks']],
                         [('Main disk', None, None), ('Disk red', True, True)])

    def test_a_disk_watch_that_moved_away_watches_nothing_here(self):
        self.baseline()
        self.push('devbox', [job('disk-watch', 'moved')], disks=[{'mount': '/', 'size': 1000, 'free': 40}])
        self.m.tick(send=self.send)
        self.assertEqual([k for k, _ in self.sent], ['machine:devbox:disk'])

    def test_a_machine_with_its_own_disk_watch_is_not_told_twice(self):
        self.baseline()
        self.push('devbox', [job('disk-watch')], disks=[{'mount': '/', 'size': 1000, 'free': 40}])
        self.m.tick(send=self.send)
        self.assertEqual(self.sent, [])
        problems = next(m for m in self.m.view()['machines'] if m['machine'] == 'devbox')['problems']
        self.assertIn('main disk 96% full', problems)  # still shown on the page
        self.push('devbox', [job('disk-watch', 'failed')], disks=[{'mount': '/', 'size': 1000, 'free': 40}])
        self.m.tick(send=self.send)  # its own watch is broken: the hub tells
        self.assertEqual([k for k, _ in self.sent], ['machine:devbox:disk'])

    def test_a_package_job_is_shown_never_alarmed(self):
        self.baseline()
        self.push('devbox', [job('openipmi', 'failed', own=False)])
        self.age('jobs_seen', 3600)
        self.push('devbox', [job('openipmi', 'failed', own=False)])
        self.m.tick(send=self.send)
        self.assertEqual(self.sent, [])

    def failing_then(self, *later):
        """A job told as failing, then the scans in `later`; returns what was sent after the 🔴."""
        self.baseline()
        self.push('devbox', [job('sync', 'failed')], at=time.time() - 3600)
        self.age('jobs_seen', 3600)
        self.push('devbox', [job('sync', 'failed')])
        self.m.tick(send=self.send)
        self.assertEqual(self.keys(), ['job:devbox:systemd:sync'])
        self.sent.clear()
        for j in later:
            self.push('devbox', [j], at=time.time() + len(self.sent) + 1)
            self.m.tick(send=self.send)
        return self.keys()

    def test_a_scan_that_catches_the_next_run_is_not_fixed(self):
        self.assertEqual(self.failing_then(job('sync', 'running'), job('sync', 'failed')), [])

    def test_a_reboot_forgetting_the_failure_is_not_fixed(self):
        self.assertEqual(self.failing_then(job('sync', 'ok', last_run=time.time() - 7200)), [])

    def test_a_good_run_after_it_broke_is_fixed(self):
        self.assertEqual(self.failing_then(job('sync', 'ok', last_run=time.time() + 5)),
                         ['job:devbox:systemd:sync:ok'])

    def test_hung_timer_run(self):
        self.baseline()
        now = time.time()
        self.push('devbox', [job('backup', 'running', started=now - 7 * 3600)], at=now)
        self.m.tick(send=self.send)
        self.assertEqual(self.keys(), ['job:devbox:systemd:backup'])
        self.assertIn('hung', self.sent[0][1])

    def test_a_failure_is_sent_whatever_its_own_alarm_did(self):
        """2026-11-21: alarm@ failed on DNS at boot, so the failure never reached him; and unit-alarm
        exits 0 when it skips a send, so even a 'working' hook is no proof he heard."""
        self.baseline()
        self.push('devbox', [job('tasks-sweep', 'failed', alarm=True, alarm_failed=True)])
        self.age('jobs_seen', 3600)
        self.push('devbox', [job('tasks-sweep', 'failed', alarm=True, alarm_failed=True)])
        self.m.tick(send=self.send)
        self.assertEqual(self.keys(), ['job:devbox:systemd:tasks-sweep'])

    def test_overdue_job(self):
        self.baseline()
        now = time.time()
        self.push('devbox', [job('backup', next_run=now - 3600)], at=now)
        self.m.tick(send=self.send)
        self.assertEqual(self.keys(), ['job:devbox:systemd:backup'])
        self.assertIn('did not run', self.sent[0][1])

    def test_a_vanished_app_task_is_not_news(self):
        self.baseline()
        self.push('gamer', [job('NVIDIA SelfUpdate_{B2FE}', own=False), job('x')])
        self.age('jobs_seen', 300)
        self.push('gamer', [job('x')])
        self.m.tick(send=self.send)
        self.assertEqual(self.sent, [])

    def test_a_job_that_vanishes_is_told_once(self):
        self.baseline()
        self.push('devbox', [job('backup'), job('sync')])
        self.age('jobs_seen', 300)
        self.push('devbox', [job('sync')])
        self.m.tick(send=self.send)
        self.assertEqual(self.sent, [], 'inside the grace a move may still show up elsewhere')
        self.age('jobs_seen', machines.GONE_GRACE_SEC)
        self.push('devbox', [job('sync')])
        self.m.tick(send=self.send)
        self.assertEqual(self.keys(), ['job:devbox:systemd:backup:gone'])
        self.sent.clear()
        with self.store.connect() as con:  # a day later: still gone, not told again
            con.execute('UPDATE alarms SET sent_at = sent_at - 90000')
        self.m.tick(send=self.send)
        self.assertEqual(self.sent, [])

    def test_a_job_moved_to_another_machine_is_moved_not_gone(self):
        """2026-12-01: three apps moved from the home server to the cloud box and each buzzed 'gone'."""
        self.baseline()
        self.push('devbox', [job('ci-watch'), job('sync')])
        self.age('jobs_seen', 300)
        self.push('devbox', [job('sync')])
        self.push('cloud', [job('ci-watch')])
        self.age('jobs_seen', machines.GONE_GRACE_SEC)
        self.push('devbox', [job('sync')])
        self.push('cloud', [job('ci-watch')])
        self.m.tick(send=self.send)
        self.assertEqual(self.sent, [])
        dev = next(m for m in self.m.view()['machines'] if m['machine'] == 'devbox')
        moved = next(j for j in dev['jobs'] if j['name'] == 'ci-watch')
        self.assertEqual((moved['status'], moved['moved_to']), ('moved', 'cloud'))
        self.assertNotIn('ci-watch', ' '.join(dev['problems']))

    def test_a_job_that_runs_on_both_boxes_all_along_is_gone_not_moved(self):
        """Review of #56: a collector timer runs on every box; one box losing it is a breakage, not a move."""
        self.push('devbox', [job('collect'), job('sync')])
        self.push('cloud', [job('collect')])
        self.started(3 * 86400)  # both copies first showed up days ago
        self.baseline()
        self.age('jobs_seen', 300)
        self.push('devbox', [job('sync')])
        self.push('cloud', [job('collect')])
        self.age('jobs_seen', machines.GONE_GRACE_SEC)
        self.push('devbox', [job('sync')])
        self.push('cloud', [job('collect')])
        self.m.tick(send=self.send)
        self.assertEqual(self.keys(), ['job:devbox:systemd:collect:gone'])

    def test_a_job_moved_back_to_a_box_that_ran_it_before_is_a_move(self):
        """Re-review of #56: first_seen restarts when a job comes back after a gap, so moving back is a move too."""
        self.push('devbox', [job('power'), job('sync')])
        self.age('jobs_seen', 3 * 86400)  # devbox ran it until three days ago
        self.push('devbox', [job('sync')])
        self.push('cloud', [job('power'), job('backup')])
        self.started(2 * 86400)  # then cloud ran it for two days
        self.baseline()
        self.age('jobs_seen', 300)
        self.push('cloud', [job('backup')])
        self.push('devbox', [job('power'), job('sync')])  # back on devbox
        self.age('jobs_seen', machines.GONE_GRACE_SEC)
        self.push('cloud', [job('backup')])
        self.push('devbox', [job('power'), job('sync')])
        self.m.tick(send=self.send)
        self.assertNotIn('job:cloud:systemd:power:gone', self.keys())
        cloud = next(m for m in self.m.view()['machines'] if m['machine'] == 'cloud')
        self.assertEqual(next(j for j in cloud['jobs'] if j['name'] == 'power')['moved_to'], 'devbox')

    def test_a_moved_job_stays_moved_while_its_new_box_is_quiet(self):
        """Review of #56: the new box rebooting must not turn every job moved there into a fresh gone alarm."""
        self.baseline()
        self.push('devbox', [job('ci-watch'), job('sync')])
        self.age('jobs_seen', 300)
        self.push('devbox', [job('sync')])
        self.push('cloud', [job('ci-watch')])
        self.age('jobs_seen', machines.GONE_GRACE_SEC)
        self.age('hosts', machines.SILENT_SEC * 3)
        self.push('devbox', [job('sync')])
        self.m.tick(send=self.send)
        self.assertNotIn('job:devbox:systemd:ci-watch:gone', self.keys())
        dev = next(m for m in self.m.view()['machines'] if m['machine'] == 'devbox')
        self.assertEqual(next(j for j in dev['jobs'] if j['name'] == 'ci-watch')['status'], 'moved')

    def test_a_gone_alarm_already_sent_goes_quietly_once_the_job_shows_up_elsewhere(self):
        self.baseline()
        self.push('devbox', [job('ci-watch'), job('sync')])
        self.age('jobs_seen', 300 + machines.GONE_GRACE_SEC)
        self.push('devbox', [job('sync')])
        self.m.tick(send=self.send)
        self.assertEqual(self.keys(), ['job:devbox:systemd:ci-watch:gone'])
        self.sent.clear()
        self.push('cloud', [job('ci-watch')])
        self.m.tick(send=self.send)
        self.assertEqual(self.sent, [])
        with self.store.connect() as con:
            self.assertIsNone(con.execute("SELECT 1 FROM alarms WHERE key LIKE '%ci-watch:gone'").fetchone())

    def test_each_machine_lists_the_hub_pages_it_serves(self):
        self.push('devbox', [job('sync')])
        self.m.save('devbox', {'jobs': [job('sync')], 'jobs_at': time.time(),
                               'listen': [{'unit': 'budget.service', 'ports': [3080], 'tailnet': [3080]}]})
        view = self.m.view()
        dev = next(m for m in view['machines'] if m['machine'] == 'devbox')
        self.assertEqual(dev['pages'], ['budget'])
        page = next(p for p in view['pages'] if p['app'] == 'budget')
        self.assertEqual((page['machine'], page['path'], page['via']), ('devbox', '/budget', 'report'))

    def test_a_failed_one_off_task_is_told_once_out_loud(self):
        """2026-11-24: a training run (a one-shot scheduled task) crashed overnight and nobody heard."""
        quiet = []
        send = lambda text, key, quiet_=False, **kw: quiet.append(kw.get('quiet', quiet_)) or self.send(text, key)
        self.baseline()
        train = job('Ozpin voice train', 'failed', kind='schtask', id='schtask:\\Ozpin voice train')
        self.push('gamer', [train])
        self.age('jobs_seen', 3600)
        self.push('gamer', [train])
        self.m.tick(send=send)
        self.assertEqual(self.keys(), ['job:gamer:schtask:\\Ozpin voice train:once'])
        self.assertIn('Ozpin voice train failed', self.sent[0][1])
        self.assertEqual(quiet, [False])
        self.sent.clear()
        with self.store.connect() as con:  # a day later: still failed, not told again
            con.execute('UPDATE alarms SET sent_at = sent_at - 90000')
        self.m.tick(send=send)
        self.assertEqual(self.sent, [])

    def test_always_on_machine_that_stops_reporting(self):
        self.push('devbox', [job('sync')])
        self.baseline()
        self.age('live', machines.SILENT_SEC + 60)
        self.age('hosts', machines.SILENT_SEC + 60)
        self.m.tick(send=self.send)
        self.assertEqual(self.keys(), ['machine:devbox'])
        self.assertTrue(self.sent[0][1].startswith('🔴 devbox stopped reporting'))

    def test_sleeping_mac_is_asleep_not_an_alarm(self):
        self.push('laptop', [job('x', 'failed')])
        self.baseline()
        self.age('live', 7200)
        self.age('hosts', 7200)
        self.m.tick(send=self.send)
        self.assertEqual(self.sent, [])
        mac = next(x for x in self.m.view()['machines'] if x['machine'] == 'laptop')
        self.assertEqual(mac['state'], 'asleep')

    def test_fixed_gets_a_quiet_green_line(self):
        self.baseline()
        now = time.time()
        self.push('devbox', [job('backup', next_run=now - 3600)], at=now)
        self.m.tick(send=self.send)
        self.sent.clear()
        self.push('devbox', [job('backup', next_run=now + 3600, last_run=now + 1)])
        self.m.tick(send=self.send)
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(self.sent[0][1].startswith('🟢 fixed: devbox: backup'))

    def test_failed_send_is_retried(self):
        self.baseline()
        now = time.time()
        self.push('devbox', [job('backup', next_run=now - 3600)], at=now)
        self.m.tick(send=lambda *a, **k: False)  # DNS down
        self.m.tick(send=self.send)
        self.assertEqual(self.keys(), ['job:devbox:systemd:backup'])


    def test_a_frozen_job_scan_is_told(self):
        self.push('devbox', [job('sync')])
        self.baseline()
        self.age('jobs_seen', machines.STALE_SCAN_SEC + 60)
        with self.store.connect() as con:  # still pushing live, the job list just stopped changing
            con.execute('UPDATE live SET seen_at = ?', (time.time(),))
            con.execute('UPDATE hosts SET seen_at = ?', (time.time(),))
        self.m.tick(send=self.send)
        self.assertEqual(self.keys(), ['machine:devbox:scan'])

    def test_send_health_is_tracked(self):
        self.m.health['send_failing_since'] = None
        wrapped = self.m._tracked(lambda *a, **k: False)
        wrapped('x', 'k')
        self.assertIsNotNone(self.m.health['send_failing_since'])
        self.m._tracked(lambda *a, **k: True)('x', 'k')
        self.assertIsNone(self.m.health['send_failing_since'])


class View(Box):
    def test_failed_first_and_machine_state(self):
        self.push('devbox', [job('b'), job('a', 'failed')])
        devbox = next(x for x in self.m.view()['machines'] if x['machine'] == 'devbox')
        self.assertEqual([j['name'] for j in devbox['jobs']], ['a', 'b'])
        self.assertEqual(devbox['state'], 'bad')
        self.assertTrue(devbox['always_on'])

    def test_a_package_job_does_not_color_the_machine(self):
        self.push('devbox', [job('apport-autoreport', 'failed', own=False), job('a')])
        devbox = next(x for x in self.m.view()['machines'] if x['machine'] == 'devbox')
        self.assertEqual((devbox['state'], devbox['problems']), ('ok', []))

    def test_always_on_box_without_data_is_bad(self):
        pi = next(x for x in self.m.view()['machines'] if x['machine'] == 'pi')
        self.assertEqual((pi['state'], pi['problems']), ('bad', ['offline']))

    def test_a_silent_machines_jobs_are_not_called_fine(self):
        # a Pi 18 days gone still showed its jobs ok, with a next run in the past (2026-12-22)
        self.push('devbox', [job('sync', next_run=time.time() + 60), job('watch', 'running', kind='daemon'),
                             job('copy', 'failed')])
        self.age('hosts', 3 * 86400)
        self.age('live', 3 * 86400)
        box = next(x for x in self.m.view()['machines'] if x['machine'] == 'devbox')
        by = {j['name']: j for j in box['jobs']}
        self.assertEqual([(by[n]['status'], by[n]['next_run']) for n in ('sync', 'watch')], [('unknown', None)] * 2)
        self.assertEqual(by['sync']['why'], 'not known: the machine has not reported for 3 days')
        self.assertEqual(by['copy']['status'], 'failed', 'what was broken stays broken')

    def test_a_laptop_asleep_for_an_hour_keeps_its_last_states(self):
        self.push('laptop', [job('sync')])
        self.age('hosts', 3600)
        self.age('live', 3600)
        box = next(x for x in self.m.view()['machines'] if x['machine'] == 'laptop')
        self.assertEqual(box['jobs'][0]['status'], 'ok')

    def test_a_one_off_that_failed_weeks_ago_is_listed_not_a_problem(self):
        for days, state in ((20, 'ok'), (2, 'bad')):
            self.push('gamer', [job('train', 'failed', kind='schtask', last_run=time.time() - days * 86400)])
            box = next(x for x in self.m.view()['machines'] if x['machine'] == 'gamer')
            self.assertEqual((box['state'], box['jobs'][0]['status']), (state, 'failed'))
            self.assertEqual(len(box['problems']), 0 if state == 'ok' else 1)


class ClaudeLogs(Box):
    """Claude working while no model call is read from its logs: the log format changed under the collector.
    Usage goes in the way the collector makes it, from a Claude Code log line, so a name mismatch fails here."""
    def working(self, name, at, last, sid='abc'):
        self.push(name, [], at=at)
        self.store.ingest(name, [], live={'sessions': [{'agent': self.agent(), 'id': sid,
                                                        'state': 'working', 'last': last}]})
        with self.store.connect() as con:
            con.execute('UPDATE live SET seen_at = ? WHERE machine = ?', (at, name))

    @staticmethod
    def agent():
        return ClaudeLogs.call_events(time.time())[0]['agent']

    @staticmethod
    def call_events(ts):
        line = {'type': 'assistant', 'timestamp': datetime.datetime.fromtimestamp(ts, datetime.UTC).isoformat(),
                'requestId': f'req{ts}', 'message': {'id': f'msg{ts}', 'model': 'claude-sonnet-5-5', 'role': 'assistant',
                'content': [{'type': 'text', 'text': 'ok'}], 'usage': {'input_tokens': 10, 'output_tokens': 5}}}
        return collect.ClaudeLog('devbox', 's1', False, {}, {}).read([line])

    def read_usage(self, name, ts):
        events = self.call_events(ts)
        self.assertEqual([e['kind'] for e in events], ['call'])
        self.store.ingest(name, events)

    def drift(self, now):
        devbox = next(x for x in self.m.view(now=now)['machines'] if x['machine'] == 'devbox')
        return [d['key'] for d in devbox['drift']]

    def test_unread_logs_alarm_after_half_an_hour(self):
        t = time.time() - 3600
        self.working('devbox', t, t - 60)
        self.assertEqual(self.drift(t), [])  # a blip: maybe the reader is just behind
        self.working('devbox', t + 1800, t + 1790)
        self.assertEqual(self.drift(t + 1800), ['drift:devbox:claude-logs'])

    def test_calls_read_means_no_alarm(self):
        t = time.time() - 3600
        self.read_usage('devbox', t - 300)
        self.working('devbox', t, t - 60)
        self.drift(t)
        self.working('devbox', t + 1800, t + 1790)
        self.read_usage('devbox', t + 1700)
        self.assertEqual(self.drift(t + 1800), [])

    def test_idle_session_is_not_working(self):
        t = time.time() - 3600
        self.working('devbox', t, t - 3600)
        self.drift(t)
        self.working('devbox', t + 1800, t - 3600)
        self.assertEqual(self.drift(t + 1800), [])

    def test_a_bare_process_is_not_a_working_log(self):
        t = time.time() - 3600
        self.working('devbox', t, t - 60, sid='pid-123')
        self.drift(t)
        self.working('devbox', t + 1800, t + 1790, sid='pid-123')
        self.assertEqual(self.drift(t + 1800), [])

    def test_going_quiet_is_not_fixed_calls_are(self):
        t = time.time() - 7200
        self.working('devbox', t, t - 60)
        self.m.tick(now=t, send=self.send)
        self.working('devbox', t + 1800, t + 1790)
        self.m.tick(now=t + 1800, send=self.send)
        self.assertEqual(self.keys(), ['drift:devbox:claude-logs'])
        self.working('devbox', t + 2400, t)  # lunch: Claude stopped, nothing read
        self.m.tick(now=t + 2400, send=self.send)
        self.assertEqual(self.keys(), ['drift:devbox:claude-logs'])  # no false 🟢
        self.read_usage('devbox', t + 2900)
        self.working('devbox', t + 3000, t + 2990)
        self.m.tick(now=t + 3000, send=self.send)
        self.assertEqual(self.keys(), ['drift:devbox:claude-logs', 'drift:devbox:claude-logs:ok'])


class Collector(unittest.TestCase):
    def test_report_has_stats_and_caches_jobs(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'c.json')
            calls = []
            real = host.scan_jobs
            host.scan_jobs = lambda cache: calls.append(1) or [job('x')]
            try:
                r = host.report(path, now=1000)
                host.report(path, now=1010)
            finally:
                host.scan_jobs = real
            self.assertEqual(len(calls), 1)
            self.assertEqual(r['jobs'][0]['name'], 'x')
            self.assertIn('disks', r['stats'])

    def test_a_failed_one_off_windows_task_alarms_an_ended_one_does_not(self):
        rows = [{'name': '\\Train', 'state': 'Ready', 'code': 1, 'next': None, 'run': 'conhost.exe --headless powershell x'},
                {'name': '\\Killed', 'state': 'Ready', 'code': 0xC000013A, 'next': None, 'run': 'conhost.exe --headless y'},
                {'name': '\\Cut', 'state': 'Ready', 'code': 0x41306, 'next': None, 'last': time.time() - 3600,
                 'run': 'wscript.exe //B C:\\Users\\u\\.local\\bin\\run-hidden.vbs python train.py'},
                {'name': '\\Updater', 'state': 'Ready', 'code': 1, 'next': None, 'run': 'C:\\Program Files\\x.exe'}]
        real = host.run
        host.run = lambda *a, **k: json.dumps(rows)
        try:
            got = {j['name']: j['state'] for j in host.windows_jobs()}
        finally:
            host.run = real
        self.assertEqual(got, {'Train': 'failed', 'Killed': 'unknown', 'Cut': 'failed', 'Updater': 'unknown'})

    def test_a_cron_line_calling_notify_is_alarmed(self):
        tab = ('MAILTO=x\n'
               '0 3 * * * backup.sh || notify --from Backup "failed"\n'
               '5 3 * * * sync.sh || /usr/local/bin/telegram-alarm "sync failed"\n'
               '9 3 * * * run.sh || systemctl start alarm@run.service\n'
               '0 4 * * * notify-send hi\n'
               '0 5 * * * fetch.sh --notify\n'
               '1 5 * * * run.sh || $HOME/bin/telegram-alarm.sh "run failed"\n'
               '2 5 * * * cp a.txt /srv/notify/ && ls notify\n')
        real = host.run
        host.run = lambda cmd, *a, **k: tab if cmd == ['crontab', '-l'] else ''
        try:
            got = [j['alarm'] for j in host.cron_jobs()]
        finally:
            host.run = real
        self.assertEqual(got, [True, True, True, False, False, True, False])

    def test_the_hub_alarm_falls_back_to_the_notify_command(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ('notify', 'telegram-alarm'):
                with open(os.path.join(d, name), 'w') as f:
                    f.write('#!/bin/sh\n')
                os.chmod(os.path.join(d, name), 0o700)
            path, dirs = os.environ.get('PATH', ''), machines.ALARM_DIRS
            os.environ['PATH'], machines.ALARM_DIRS = d, ()  # this box's own notify must not answer
            try:
                self.assertEqual(machines.alarm_bin(), os.path.join(d, 'notify'))
                os.remove(os.path.join(d, 'notify'))
                self.assertEqual(machines.alarm_bin(), os.path.join(d, 'telegram-alarm'))  # the old name still works
                os.remove(os.path.join(d, 'telegram-alarm'))
                self.assertIsNone(machines.alarm_bin())
                machines.ALARM_DIRS = (d,)  # off PATH, found in a known folder
                os.environ['PATH'] = ''
                with open(os.path.join(d, 'notify'), 'w') as f:
                    f.write('#!/bin/sh\n')
                os.chmod(os.path.join(d, 'notify'), 0o700)
                self.assertEqual(machines.alarm_bin(), os.path.join(d, 'notify'))
            finally:
                os.environ['PATH'], machines.ALARM_DIRS = path, dirs
        self.assertFalse(hasattr(machines, 'telegram'))

    def test_a_timer_systemd_skipped_by_its_own_condition_is_not_broken(self):
        # a package's timer for hardware this box has not (2026-12-22: ten of them read "failed: its timer is stopped")
        def scan(condition):
            info = {'x.service': {'Id': 'x.service', 'ActiveState': 'inactive', 'Result': 'success'},
                    'x.timer': {'Id': 'x.timer', 'ActiveState': 'inactive', 'UnitFileState': 'enabled',
                                'ConditionResult': condition}}
            timers = json.dumps([{'unit': 'x.timer', 'activates': 'x.service', 'next': None, 'last': None}])
            with mock.patch.object(host, 'run', lambda cmd, **k: timers if 'list-timers' in cmd else ''), \
                    mock.patch.object(host, 'show', lambda units: {u: info[u] for u in units}):
                return host.linux_jobs()[0]
        self.assertEqual((scan('no')['state'], scan('no')['why']), ('never', 'not needed on this machine'))
        self.assertEqual(scan('yes')['state'], 'failed', 'a timer someone stopped still is')

    def test_a_compose_app_whose_container_restarts_forever_is_broken(self):
        # `docker compose up` stays active over a crash loop: a photo app read "ok" through 7,500 restarts (2026-12-22)
        self.assertEqual(host.crash_loop([('db', 0, 9e5, 'healthy'), ('web', 7511, 40, '')]),
                         'its web container keeps restarting (7511 times)')
        self.assertIn('web', host.crash_loop([('web', 5, None, '')]), 'caught between two starts')
        self.assertIsNone(host.crash_loop([('web', 7511, 7200, '')]), 'up for two hours: it recovered')
        self.assertIsNone(host.crash_loop([('web', 1, 40, 'starting')]))
        self.assertIn('health check', host.crash_loop([('web', 0, 7200, 'unhealthy')]))

    def test_a_launchd_job_ran_when_its_counter_moved(self):
        # a job that writes no log read "last run 44 days ago" while it ran every minute (2026-12-22)
        count, cache = [5], {}
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'x.plist')
            label = host.settings.OWNER['launchd_prefix'] + 'x'
            with open(path, 'wb') as f:
                host.plistlib.dump({'Label': label, 'ProgramArguments': ['true'], 'StartInterval': 60}, f)

            def run(cmd, **k):
                return (f'PID\tStatus\tLabel\n-\t0\t{label}\n' if cmd[:2] == ['launchctl', 'list']
                        else f'\truns = {count[0]}\n' if cmd[0] == 'launchctl' else '')
            with mock.patch.object(host, 'run', run), mock.patch.object(host.glob, 'glob', lambda p: [path]), \
                    mock.patch.object(host.os, 'getuid', lambda: 501, create=True):
                self.assertIsNone(host.mac_jobs(cache)[0]['last_run'], 'not known yet: said, not guessed')
                count[0] = 6
                first = host.mac_jobs(cache)[0]['last_run']
                self.assertAlmostEqual(first, time.time(), delta=5)
                self.assertEqual(host.mac_jobs(cache)[0]['last_run'], first, 'and it stays until the next run')
        self.assertEqual([r['ok'] for r in cache['runs_out'][label]], [True])

    def test_service_state(self):
        self.assertEqual(host.service_state({'ActiveState': 'failed', 'Result': 'exit-code'}), 'failed')
        self.assertEqual(host.service_state({'ActiveState': 'activating', 'SubState': 'auto-restart'}), 'failed')
        self.assertEqual(host.service_state({'ActiveState': 'activating', 'SubState': 'start'}), 'running')
        self.assertEqual(host.service_state({'ActiveState': 'inactive', 'Result': 'success',
                                             'ExecMainStartTimestamp': '@1795348326'}), 'ok')
        self.assertEqual(host.service_state({'ActiveState': 'inactive', 'Result': 'success'}), 'never')

    def test_node_exporter_parse(self):
        text = ('node_memory_MemTotal_bytes 1e9\nnode_memory_MemAvailable_bytes 4e8\nnode_load1 0.5\n'
                'node_filesystem_size_bytes{device="/dev/root",fstype="ext4",mountpoint="/"} 3.2e10\n'
                'node_filesystem_avail_bytes{device="/dev/root",fstype="ext4",mountpoint="/"} 1.6e10\n'
                'node_thermal_zone_temp{type="cpu-thermal",zone="0"} 47.2\n')
        r = machines.parse_node(text)
        self.assertEqual((r['mem_total'], r['temp_c'], r['disks'][0]['free']), (1e9, 47, 1.6e10))



GB = 10 ** 9


class Disks(unittest.TestCase):
    """One fact per disk, worked out once in the hub: its label, its % and whether it is a problem (2026-12-01: a
    ZFS snapshot and five datasets of one pool were six meters at 1 %, and a disk drawn at 90 % was not flagged)."""

    def test_a_pool_is_one_disk_and_a_snapshot_none(self):
        free = 375 * GB
        disks = machines.plain_disks([
            {'mount': '/', 'size': 121 * GB, 'free': 34 * GB},
            {'mount': '/srv/data', 'size': free + 3 * GB, 'free': free, 'pool': 'tank'},
            {'mount': '/srv/media', 'size': free + 31 * GB, 'free': free, 'pool': 'tank'},
            {'mount': '/srv/data/archive', 'size': free + 198 * GB, 'free': free + 12345, 'pool': 'tank'},  # read a moment later
            {'mount': '/srv/data/models', 'size': free + 1302 * GB, 'free': free, 'pool': 'tank'},
            {'mount': '/srv/data/github/.zfs/snapshot/gh-2026-12-01', 'size': free + 5 * GB, 'free': free + 393216,
             'pool': 'tank'}])
        self.assertEqual([(d['label'], d['pct'], d['state']) for d in disks],
                         [('Main disk', 72, 'ok'), ('Disk data', 80, 'warn')])
        self.assertEqual(disks[1]['size'], free + (3 + 31 + 198 + 1302) * GB - 12345)  # each dataset's used space, the free once

    def test_the_collector_names_a_datasets_pool(self):
        """collector/host.py disks(): a ZFS dataset (and a snapshot) names its pool, so the hub groups by it; any
        other disk names none."""
        mounts = ('/dev/nvme0n1p2 / ext4 rw 0 0\n'
                  'tank /srv/data zfs rw 0 0\n'
                  'tank/data/models /srv/data/models zfs rw 0 0\n'
                  'tank/data@snap /srv/data/.zfs/snapshot/snap zfs ro 0 0\n'
                  'rpool/ROOT/ubuntu /mnt/root zfs rw 0 0\n')
        usage = __import__('collections').namedtuple('usage', 'total used free')
        old = host.WIN, host.MAC, host.shutil.disk_usage
        host.WIN = host.MAC = False
        host.shutil.disk_usage = lambda mnt: usage(100 * GB, 40 * GB, 60 * GB)
        host.open = lambda path, *a, **k: __import__('io').StringIO(mounts)  # /proc/mounts, as the module opens it
        try:
            rows = host.disks()
        finally:
            host.WIN, host.MAC, host.shutil.disk_usage = old
            del host.open
        self.assertEqual([(d['mount'], d.get('pool')) for d in rows],
                         [('/', None), ('/srv/data', 'tank'), ('/srv/data/models', 'tank'),
                          ('/srv/data/.zfs/snapshot/snap', 'tank'), ('/mnt/root', 'rpool')])
        self.assertNotIn('pool', rows[0])

    def test_the_collector_reports_usb_disks_marked_external(self):
        """An exFAT or NTFS USB disk is reported, marked external, and read-only when mounted so; vfat (/boot/efi) is not."""
        mounts = ('/dev/sda5 / ext4 rw,relatime 0 0\n'
                  '/dev/sda1 /boot/efi vfat rw 0 0\n'
                  '/dev/sdj1 /mnt/red exfat ro,relatime,fmask=0022 0 0\n'
                  '/dev/sdk1 /mnt/t7 exfat rw,relatime 0 0\n'
                  '/dev/sdm1 /mnt/win fuseblk rw,user_id=0 0 0\n')
        usage = __import__('collections').namedtuple('usage', 'total used free')
        old = host.WIN, host.MAC, host.shutil.disk_usage
        host.WIN = host.MAC = False
        host.shutil.disk_usage = lambda mnt: usage(100 * GB, 40 * GB, 60 * GB)
        host.open = lambda path, *a, **k: __import__('io').StringIO(mounts)
        try:
            rows = host.disks()
        finally:
            host.WIN, host.MAC, host.shutil.disk_usage = old
            del host.open
        self.assertEqual([(d['mount'], d.get('external'), d.get('ro')) for d in rows],
                         [('/', None, None), ('/mnt/red', True, True), ('/mnt/t7', True, None), ('/mnt/win', True, None)])

    def test_two_full_disks_stay_two(self):
        """Two nearly full drives free about the same few MB: each keeps its own meter, its own size (a free-space
        match within 64 MB merged them into one made-up disk)."""
        disks = machines.plain_disks([{'mount': 'D:\\', 'size': 2000 * GB, 'free': 20 * 10 ** 6},
                                      {'mount': 'E:\\', 'size': 1000 * GB, 'free': 50 * 10 ** 6},
                                      {'mount': '/srv/a', 'size': 500 * GB, 'free': 9 * GB, 'pool': 'one'},
                                      {'mount': '/srv/b', 'size': 500 * GB, 'free': 9 * GB, 'pool': 'two'}])
        self.assertEqual([(d['label'], d['size']) for d in disks],
                         [('Disk a', 500 * GB), ('Disk b', 500 * GB), ('Disk D:', 2000 * GB), ('Disk E:', 1000 * GB)])

    def test_full_disks_and_usb_disks_are_never_one_by_chance(self):
        disks = machines.plain_disks([{'mount': '/srv/a', 'size': 100 * GB, 'free': 0},
                                      {'mount': '/srv/b', 'size': 50 * GB, 'free': 0},
                                      {'mount': '/srv/c', 'size': 80 * GB, 'free': 9 * GB},
                                      {'mount': '/media/usb', 'size': 70 * GB, 'free': 9 * GB, 'external': True}])
        self.assertEqual(sorted(d['size'] // GB for d in disks), [50, 70, 80, 100])

    def test_an_old_collector_merges_only_the_same_free_space(self):
        """A collector from before pools were named: bind mounts of one disk report its free bytes exactly."""
        disks = machines.plain_disks([{'mount': '/srv/data', 'size': 100 * GB, 'free': 40 * GB},
                                      {'mount': '/srv/data/x', 'size': 100 * GB, 'free': 40 * GB},
                                      {'mount': '/srv/other', 'size': 100 * GB, 'free': 40 * GB + 1}])
        self.assertEqual([d['label'] for d in disks], ['Disk data', 'Disk other'])

    def test_labels_are_words_not_paths(self):
        labels = [d['label'] for d in machines.plain_disks([
            {'mount': '/System/Volumes/Data', 'size': 245 * GB, 'free': 13 * GB},
            {'mount': 'C:\\', 'size': 2000 * GB, 'free': 198 * GB}, {'mount': 'D:\\', 'size': 15 * GB, 'free': 14 * GB},
            {'mount': '/srv/buildlog-sftp/archive', 'size': 9 * GB, 'free': 2 * GB}])]
        self.assertEqual(labels, ['Main disk', 'Disk archive', 'Disk C:', 'Disk D:'])  # the system disk first

    def test_the_shown_percent_is_the_one_that_alarms(self):
        """89.91 % used reads 90 % on its meter: it is a problem, like any other disk drawn at 90 %."""
        for free, flagged in ((4031311872, True), (4031311872 + 400 * 10 ** 6, False)):
            stats = {'disks': machines.plain_disks([{'mount': '/', 'size': 39964635136, 'free': free}])}
            d = stats['disks'][0]
            self.assertEqual(bool(machines.disk_problems(stats)), flagged, d)
            self.assertEqual(d['pct'] >= machines.DISK_FULL_PCT, flagged)
            self.assertEqual(d['state'] == 'bad', flagged)
        self.assertEqual(machines.disk_problems(stats | {'disks': machines.plain_disks(
            [{'mount': '/System/Volumes/Data', 'size': 100 * GB, 'free': 6 * GB}])}), ['main disk 94% full'])

    def test_the_card_reads_the_hubs_disk(self):
        """web/machines-panel.js draws a disk's %, colour and name from the hub's own fields, never a mount path."""
        page = (ROOT_WEB / 'machines-panel.js').read_text()
        self.assertIn('d.pct ?? pct(d.size - d.free, d.size)', page)
        self.assertIn("tile('Disk', 'disk', d ? diskP(d) : null, ", page)
        self.assertIn("'.14s', d?.state)", page)
        self.assertIn("h('b', {}, d.label)", page)
        self.assertNotIn('d.mount', page)


ROOT_WEB = __import__('pathlib').Path(ROOT) / 'web'
HEXISH = __import__('re').compile(r'\b[0-9a-f]{7,}\b|\{"|\b[0-9a-f]{8}-[0-9a-f]{4}-', __import__('re').I)


class PlainWords(unittest.TestCase):
    """Cards say things in words: no hashes, raw JSON, session ids or kernel builds (his notes: plain words, no ids)."""

    def test_why_a_job_failed(self):
        cases = {
            '{"at": 1796096161.38, "commit": "ff42746", "steps": {"check": "ok", "supply-chain": "ok", "canaries": "red"}}':
                'canaries red',
            '  devbox   some-task-12             Claude Code:53d7052a-2c39-4368-8c17-1f24  ⚠️ Not written. The Write tool '
            'returned an error': '⚠️ Not written. The Write tool returned an error',
            'last result 0x1': 'ended with error 1',
            'rsync: the archive disk refused the connection': 'rsync: the archive disk refused the connection',
            '{"ok": true}': None, '': None, None: None,
            # a report with no failed step still says why: its error, else its words (never its hashes)
            '{"error": "timeout talking to api", "step": "upload"}': 'timeout talking to api',
            '{"commit": "ff42746", "step": "upload"}': 'step upload',
            # an id inside a sentence goes, the sentence stays; a date is no id; a Windows GUID in capitals is one
            'Write failed for 53d7052a-2c39-4368-8c17-1f24': 'Write failed for',
            'backup 20261201-0930 snapshot failed: disk full': 'backup 20261201-0930 snapshot failed: disk full',
            'task {6F9619FF-8B86-D011-B42D-00C04FC964FF} failed': 'task failed',
        }
        for raw, said in cases.items():
            self.assertEqual(machines.plain_why(raw), said, raw)
        long = machines.plain_why('tasks: refused: title: "(". Title = the outcome with a result anyone can check, '
                                  'readable on any day: "Snow Game: 5 players from 3 clips". No (…)')
        self.assertLessEqual(len(long), machines.jobruns.WHY_MAX + 1)
        self.assertTrue(long.endswith('…'))

    def test_versions_in_words(self):
        raw = {'os': 'Ubuntu 26.04.1 LTS · 7.0.0-44-generic', 'collector': 'c3893ed 2026-12-01',
               'claude': '2.1.332 (Claude Code)'}
        self.assertEqual(machines.plain_versions(raw),
                         {'os': 'Ubuntu 26.04.1 LTS', 'collector': '2026-12-01', 'claude': '2.1.332 (Claude Code)'})
        self.assertEqual(machines.plain_versions({'collector': '0000000'}), {})
        self.assertEqual(machines.plain_versions({'os': 'Windows 11 (10.0.26300)'}), {'os': 'Windows 11'})

    def test_relays_by_city(self):
        self.assertEqual([machines.relay_city(c) for c in ('fra', 'hel', 'xyz', None)], ['Frankfurt', 'Helsinki', 'xyz', None])


class Api(Box):
    """GET /api/machines: what the page reads, and only that (it was 127 KB, three quarters of it job fields the page
    never reads; the page keeps a copy in the browser every 30 s)."""

    def view(self):
        rows = [job(f'job-{i}', 'failed' if i % 7 == 0 else 'ok', desc=f'Copy batch {i} to the archive',
                    why='{"at": 1, "steps": {"sync": "red"}}', last_run=time.time() - 60.123456, next_run=time.time() + 3000.5,
                    code=1, restarts=3, started=time.time(), last_start=time.time(), own=i % 3 > 0,
                    ai={'tools': ['Claude Code'], 'models': ['claude-haiku-4-5'], 'prompts': ['batch turns per'] * 4}
                    if i % 4 == 0 else None) for i in range(110)]
        self.m.save('devbox', {'stats': {'disks': [{'mount': '/', 'size': 100 * GB, 'free': 50 * GB}]},
                               'versions': {'os': 'Ubuntu 26.04 LTS · 7.0.0-15-generic', 'collector': 'abcdef1 2026-12-01'},
                               'jobs': rows, 'jobs_at': time.time()})
        with self.store.connect() as con:
            con.execute('INSERT OR REPLACE INTO live(machine, seen_at, sessions) VALUES (?, ?, ?)', ('devbox', time.time(), '[]'))
        return self.m.api()

    def test_jobs_carry_only_what_the_page_reads(self):
        api = self.view()
        devbox = next(m for m in api['machines'] if m['machine'] == 'devbox')
        keys = {k for j in devbox['jobs'] for k in j}
        self.assertLessEqual(keys, set(machines.PAGE_JOB_KEYS) | {'ai'})
        self.assertEqual(sum(1 for j in devbox['jobs'] if j.get('ai')), 28)
        self.assertNotIn('drift', devbox)
        self.assertEqual(devbox['versions'], {'os': 'Ubuntu 26.04 LTS', 'collector': '2026-12-01'})
        for said in [*devbox['versions'].values(), *devbox['problems'], *(j.get('why') or '' for j in devbox['jobs'])]:
            self.assertIsNone(HEXISH.search(said), said)
        self.assertEqual({j.get('why') for j in devbox['jobs']}, {'sync red'})
        # the view the alarms, moves and Labs read keeps everything, the job's reason as the job said it
        full = next(m for m in self.m.view()['machines'] if m['machine'] == 'devbox')['jobs'][0]
        self.assertIn('code', full)
        self.assertEqual(full['why'], '{"at": 1, "steps": {"sync": "red"}}')

    def test_a_scheduler_that_does_not_answer_keeps_the_last_list(self):
        """An empty answer read as 'no jobs' marked every one of them gone."""
        for flags in ({'MAC': True, 'WIN': False}, {'MAC': False, 'WIN': True}):
            for said in ('', OSError('timed out')):
                with mock.patch.multiple(host, **flags), mock.patch.object(host, 'run', side_effect=[said]), \
                        mock.patch.object(host.log, 'warning'):
                    self.assertIsNone(host.scan_jobs({}))

    def test_one_silent_tailscale_call_keeps_the_last_list_for_a_while(self):
        self.m._ts = (0, {'devbox': {'online': True}})
        self.m._ts_said = time.time() - 60
        with mock.patch.object(machines.shutil, 'which', return_value='/bin/tailscale'), \
                mock.patch.object(machines.subprocess, 'run', side_effect=OSError('no answer')):
            self.assertEqual(self.m.tailscale(), {'devbox': {'online': True}})
            self.m._ts, self.m._ts_said = (0, self.m._ts[1]), time.time() - machines.TS_KEEP_SEC - 1
            self.assertEqual(self.m.tailscale(), {})

    def test_the_jobs_view_groups_what_the_hub_sends(self):
        """The page's own grouping (web/machines-words.js purpose) on the hub's job shape: a job that calls a model is in
        'AI agents at work' (the hub sent ai: true, the page read ai.tools, and the group was always empty)."""
        jobs = next(m for m in self.view()['machines'] if m['machine'] == 'devbox')['jobs']
        js = ("const [words, input] = process.argv.slice(1); const w = await import('file://' + words);"
              "console.log(JSON.stringify(JSON.parse(input).map(w.purpose)));")
        out = machines.subprocess.run(['node', '--no-warnings', '--input-type=module', '-e', js,
                                       str(ROOT_WEB / 'machines-words.js'), json.dumps(jobs)],
                                      capture_output=True, text=True, check=True).stdout
        groups = json.loads(out)
        self.assertEqual([g == 'ai' for g in groups], [bool(j.get('ai')) for j in jobs])
        self.assertEqual(groups.count('ai'), 28)

    def test_a_job_carries_its_workflow(self):
        """`flow` is what /api/job-runs answers by; `flow_title` only where the workflow has more jobs than one."""
        self.m.owners = lambda ms: {('devbox', 'job-1'): {'name': 'copy', 'title': 'The copy', 'jobs': 2},
                                    ('devbox', 'job-2'): {'name': 'alone', 'title': 'Alone', 'jobs': 1}}
        jobs = {j['name']: j for m in self.view()['machines'] if m['machine'] == 'devbox' for j in m['jobs']}
        self.assertEqual([jobs['job-1'].get(k) for k in ('flow', 'flow_title')], ['copy', 'The copy'])
        self.assertEqual([jobs['job-2'].get(k) for k in ('flow', 'flow_title')], ['alone', None])
        self.assertNotIn('flow', jobs['job-3'])

    def test_a_failing_workflow_counts_once(self):
        """Machines said 21 failing and Workflows 17 on one evening: two jobs of one workflow were two failures here."""
        photos = {'flow': 'photos', 'flow_title': 'Photos'}
        pairs = [{'m': 'devbox', 'j': {'name': 'pause', 'bad_since': 1, 'why': 'disk full', **photos}},
                 {'m': 'cloud', 'j': {'name': 'resume', 'bad_since': 2, 'why': 'HTTP 401', **photos}},
                 {'m': 'devbox', 'j': {'name': 'x', 'flow': 'x', 'why': 'disk full'}},
                 {'m': 'cloud', 'j': {'name': 'x', 'why': 'disk full'}}]
        js = ("const [words, input] = process.argv.slice(1); const w = await import('file://' + words);"
              "console.log(JSON.stringify(w.byWorkflow(JSON.parse(input)).map((x) => [x.j.name, x.all.length, w.reasons(x)])));")
        out = machines.subprocess.run(['node', '--no-warnings', '--input-type=module', '-e', js,
                                       str(ROOT_WEB / 'machines-words.js'), json.dumps(pairs)],
                                      capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), [['resume', 2, 'Resume: Sign-in refused · Pause: Disk full'],
                                           ['x', 1, 'Disk full'], ['x', 1, 'Disk full']])

    def test_a_box_with_110_jobs_stays_small(self):
        self.assertLess(len(json.dumps(self.view())), 30_000)


    def test_flows_ride_along_joined_with_the_jobs(self):
        """/api/machines carries every pipeline from the registry file, each step with the job state shown here."""
        with tempfile.NamedTemporaryFile('w', suffix='.toml', delete=False) as f:
            f.write('[[workflow]]\nname = "copy"\nmachine = "devbox"\ncheck = { type = "systemd", unit = "job-1.service" }\n'
                    '[[pipeline]]\nname = "p"\ntitle = "P"\nwhy = "w"\n'
                    '[[pipeline.step]]\nid = "a"\nlabel = "A"\nkind = "job"\nworkflow = "copy"\n')
        self.addCleanup(os.unlink, f.name)
        self.m.flows = machines.Flows(f.name)
        api = self.view()
        json.dumps(api)
        step = api['flows']['pipelines'][0]['steps'][0]
        self.assertEqual((step['machine'], step['job'], step['state']), ('devbox', 'job-1', 'ok'))
        # flows reads `online` from the page's machine entries to spot a silent always-on box: it must stay there
        self.assertTrue(all('online' in m for m in api['machines']))


class MapWords(unittest.TestCase):
    """What the map writes under a box's name (web/machines-words.js detail), on a made-up view."""

    def test_the_map_says_a_word_or_a_number_under_a_name(self):
        """'nightly-check keeps fail…' under a box was a problem sentence cut short; the sheet has it whole."""
        now = 1_800_000_000
        ts = {'online': True, 'last_seen': None, 'os': 'linux', 'ip': '100.64.0.1', 'relay': 'Frankfurt',
              'direct': False, 'key_expiry': None}
        view = [
            {'machine': 'cloud', 'online': True, 'state': 'ok', 'problems': [], 'tailscale': dict(ts, direct=True)},
            {'machine': 'devbox', 'online': True, 'state': 'bad', 'problems': ['a', 'b'], 'tailscale': ts},
            {'machine': 'gamer', 'online': True, 'state': 'warn', 'problems': ['a'], 'tailscale': dict(ts, relay=None)},
            {'machine': 'laptop', 'online': False, 'state': 'asleep', 'problems': [], 'seen_at': now - 5 * 3600,
             'tailscale': dict(ts, online=False, last_seen=now - 5 * 3600)},
            {'machine': 'pi', 'online': False, 'state': 'offline', 'problems': [], 'tailscale': None},
        ]
        js = ("const [words, input, now] = process.argv.slice(1); const w = await import('file://' + words);"
              "console.log(JSON.stringify(JSON.parse(input).map((m) => w.detail(m, Number(now)))));")
        out = machines.subprocess.run(['node', '--no-warnings', '--input-type=module', '-e', js,
                                       str(ROOT_WEB / 'machines-words.js'), json.dumps(view), str(now)],
                                      capture_output=True, text=True, check=True).stdout
        details = json.loads(out)
        self.assertIn('2 problems', details)
        self.assertIn('asleep · 5 h', details)
        for d in details:
            self.assertLessEqual(len(d), 16, d)

    @staticmethod
    def words(call, value):
        """What web/machines-words.js answers for each item of `value`: `call` is JS over (w, x)."""
        js = ("const [words, input] = process.argv.slice(1); const w = await import('file://' + words);"
              f"console.log(JSON.stringify(JSON.parse(input).map((x) => {call})));")
        return json.loads(machines.subprocess.run(['node', '--no-warnings', '--input-type=module', '-e', js,
                                                   str(ROOT_WEB / 'machines-words.js'), json.dumps(value)],
                                                  capture_output=True, text=True, check=True).stdout)

    def test_a_job_is_a_name_and_a_reason_in_a_few_words(self):
        """The panel's rows were four lines of unit names and raw log text; now a name and what broke, in words."""
        self.assertEqual(self.words('w.jobName(x)', [
            {'name': 'nightly-check'}, {'name': 'quiet@pause'}, {'name': 'com.example.mac-backup'}, {'name': 'ai_feed'},
            {'name': 'x', 'title': 'Morning mail'}]), ['Nightly check', 'Quiet · pause', 'Mac backup', 'AI feed', 'Morning mail'])
        logs = {"cannot open 'tank/mac': dataset does not exist": 'Its disk is missing',
                'write failed: No space left on device': 'Disk full',
                'HTTP 401 from the api': 'Sign-in refused',
                'took 401 s, then the socket timed out': 'Took too long',
                'last exit code 1': 'Stopped with an error',
                'ended with error 2': 'Stopped with an error',
                'mail check failed: 1 of 14 mails are not in the archive': '1 of 14 mails missing',
                'Its push to the git server did not go through.': 'Its push to the git server did not go through',
                'quiet: pause copy failed': 'One step failed', '': 'No reason given',
                'The disk it writes to is not connected.': 'The disk it writes to is not connected',
                'Its timer is stopped, so it will not run again.': 'Its timer is stopped',
                'What it asks for is not published yet.': 'What it asks for is not published yet',
                '[12:34:0101/1.2:INFO:a/b.cc:212] Garbage collection for': 'No clear reason'}
        said = self.words('w.reason(x)', [{'why': w} for w in logs])
        self.assertEqual(said, list(logs.values()))
        said = self.words('w.reason(x)', [{'why': 'exit code 1', 'plain': 'The disk is unplugged'}])
        self.assertEqual(said, ['The disk is unplugged'])

    def test_how_often_a_job_runs_in_a_word(self):
        self.assertEqual(self.words('w.cadence(x)', [
            {'kind': 'daemon'}, {'desc': 'every 900 s'}, {'desc': 'every 3590 s'},
            {'last_run': 1000, 'next_run': 1000 + 86400 + 40}, {}]),
            ['always on', 'every 15 min', 'hourly', 'daily', ''])
        # a daily job he ran by hand 7 h before its time is no "every 7 h"
        gaps = [{'last_run': 1000, 'next_run': 1000 + s} for s in (7 * 3600 + 900, 6 * 3600 + 20, 7 * 86400 - 60)]
        self.assertEqual(self.words('w.cadence(x)', gaps), ['', 'every 6 h', 'weekly'])

    def test_a_reason_the_hub_words_itself_stays_specific(self):
        self.assertEqual(self.words('w.reason(x)', [{'why': w} for w in (
            'one run has been going 9 h', 'its container keeps restarting', 'fails its own health check')]),
            ['Hung', 'Keeps restarting', 'Fails its health check'])

    def test_a_machine_shop_is_no_mac(self):
        self.assertEqual(self.words('w.osOf(x)', [{'role': r} for r in ('build machine', 'Mac laptop: iOS builds', 'Mac mini')]),
                         ['ubuntu', 'apple', 'apple'])

    def test_a_failing_job_is_not_a_problem_line_too(self):
        """A failing job stood in the panel twice: as its own row and as a line of the machine's problems."""
        box = {'jobs': [{'name': 'nightly-check'}], 'problems': [
            'nightly-check keeps failing', 'main disk 97% full', 'offline',
            'pager is an old copy (missing changes from 50 h ago)', 'fan stuck']}
        said = [(p['what'], p['why']) for p in self.words('w.otherProblems(x)', [box])[0]]
        self.assertEqual(said, [('pager', '2 d behind'), ('fan stuck', '')])

    def test_the_network_card_gets_a_logo_and_a_short_role(self):
        """The Network map's card: an OS logo per box and its role in a few words (web/machines-words.js)."""
        view = [
            {'machine': 'devbox', 'role': 'home server: dev, previews, agents', 'versions': {'os': 'Ubuntu 24.04'}},
            {'machine': 'cloud', 'role': 'VPS: the hub', 'versions': {}},
            {'machine': 'pi', 'role': 'Pi: wall TV (beacon-tv)'},
            {'machine': 'laptop', 'role': 'laptop: iOS builds, the browser'},
            {'machine': 'gamer', 'role': 'Windows PC: heavy compute'},
            {'machine': 'phone', 'role': None, 'tailscale': {'os': 'iOS'}},
            {'machine': 'tab', 'role': None, 'tailscale': {'os': 'android'}},
            {'machine': 'builder', 'role': 'iOS builds'},
        ]
        js = ("const [words, input] = process.argv.slice(1); const w = await import('file://' + words);"
              "console.log(JSON.stringify(JSON.parse(input).map((m) => [w.osOf(m), w.shortRole(m)])));")
        out = machines.subprocess.run(['node', '--no-warnings', '--input-type=module', '-e', js,
                                       str(ROOT_WEB / 'machines-words.js'), json.dumps(view)],
                                      capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), [['ubuntu', 'Home server'], ['ubuntu', 'The hub'], ['raspberrypi', 'Wall TV'],
                                           ['apple', 'Laptop'], ['windows', 'Windows PC'], ['apple', ''], ['android', ''],
                                           ['ubuntu', 'iOS builds']])


class Links(unittest.TestCase):
    """What flows between two machines, read from the workflow registry (hub/flows.py links): the Network map's labels."""
    REG = '''
[[workflow]]
name = "corpus-push"
title = "Chats to corpus"
machine = "mac"
purpose = "Copies chats from the Mac to the corpus on cloud."
[[workflow]]
name = "corpus-sessions"
title = "Sessions to corpus"
machine = "devbox"
outputs = "corpus intake on cloud"
[[workflow]]
name = "files"
title = "Files: Mac to devbox"
machine = "mac"
parts = ["rsync to devbox"]
[[workflow]]
name = "alone"
title = "Alone"
machine = "cloud"
purpose = "Talks to nobody."
'''

    def test_pairs_and_their_word(self):
        import tomllib

        import flows
        got = flows.links(tomllib.loads(self.REG), {'mac': 'laptop'})
        self.assertEqual([(x['a'], x['b'], x['label']) for x in got],
                         [('cloud', 'devbox', 'Sessions'), ('cloud', 'laptop', 'Chats'), ('devbox', 'laptop', 'Files')])
        self.assertEqual(got[1]['workflows'], ['Chats to corpus'])


if __name__ == '__main__':
    unittest.main()
