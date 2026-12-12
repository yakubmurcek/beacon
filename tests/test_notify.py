"""Notices (hub/notify.py): every notice reaches the inbox, only urgent ones and a handful of quiet ones a day reach the phone."""
import os
import random
import sys
import tempfile
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_tasks import ROOT

sys.path.insert(0, os.path.join(ROOT, 'hub'))
import notify
from notify import Notify, from_alarm
from store import Store

TZ = 'Europe/Prague'


def at(day, hour, minute=0):
    return datetime(2026, 11, day, hour, minute, tzinfo=ZoneInfo(TZ)).timestamp()


class NotifyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sent = []
        self.ok = True
        self.n = Notify(Store(os.path.join(self.tmp.name, 'u.db')), self.send, TZ, 'http://hub')
        self.n.inline = True

    def tearDown(self):
        self.tmp.cleanup()

    def send(self, kind, title, body, link):
        self.sent.append((kind, title, body, link))
        return self.ok, 'test', None if self.ok else 'down'

    def test_urgent_goes_at_once_and_opens_its_link(self):
        x = self.n.post({'level': 'urgent', 'title': '🔴 devbox down', 'link': '/machines'}, now=at(20, 3))
        self.assertEqual(x['state'], 'pushed')
        self.assertEqual(self.sent, [('urgent', '🔴 devbox down', '', 'http://hub/machines')])

    def test_urgent_breaks_through_at_night_normal_waits(self):
        self.n.post({'level': 'urgent', 'title': '🔴 box down'}, now=at(20, 3))
        self.n.post({'title': 'news'}, now=at(20, 3))
        self.n.flush(at(20, 4))
        self.assertEqual([(k, t) for k, t, *_ in self.sent], [('urgent', '🔴 box down')])

    def test_normal_waits_for_a_digest_in_waking_hours(self):
        self.n.post({'title': '✍️ Draft written: Acme', 'link': '/outreach#leads?l=acme'}, now=at(20, 9))
        self.assertIsNone(self.n.flush(at(20, 9, 5)))  # a burst gets time to gather
        got = self.n.flush(at(20, 9, 11))
        self.assertEqual(got['count'], 1)
        self.assertEqual(self.sent[0][1:], ('✍️ Draft written: Acme', '', 'http://hub/outreach#leads?l=acme'))
        self.sent.clear()
        self.n.post({'title': 'late news'}, now=at(20, 23))
        self.assertIsNone(self.n.flush(at(20, 23, 30)))  # night: held for the morning
        self.n.flush(at(21, 8, 1))
        self.assertEqual(len(self.sent), 1)

    def test_a_burst_is_one_digest(self):
        for i in range(7):
            self.n.post({'title': f'job {i} failed'}, now=at(20, 10, i))
        self.n.flush(at(20, 10, 20))
        self.assertEqual(len(self.sent), 1)
        kind, title, body, link = self.sent[0]
        self.assertEqual((kind, title, link), ('digest', '📬 7 updates', 'http://hub/inbox'))
        self.assertIn('and 2 more', body)

    def test_repeats_and_keys_count_once(self):
        a = self.n.post({'title': 'disk full', 'key': 'disk', 'every': 86400}, now=at(20, 10))
        b = self.n.post({'title': 'disk still full', 'key': 'disk', 'every': 86400}, now=at(20, 12))
        c = self.n.post({'title': 'same words'}, now=at(20, 10))
        d = self.n.post({'title': 'same words'}, now=at(20, 11))
        self.assertEqual((b['id'], b['repeats']), (a['id'], 1))
        self.assertEqual(d['id'], c['id'])

    def test_fixed_withdraws_the_alarm_and_never_pings(self):
        self.n.post({'title': 'job x failed', 'key': 'job:x'}, now=at(20, 10))
        fixed = self.n.post({'title': '🟢 fixed: job x', 'key': 'job:x:ok', 'level': 'urgent'}, now=at(20, 10, 5))
        self.assertEqual((fixed['level'], fixed['state']), ('inbox', 'kept'))
        self.assertIsNone(self.n.flush(at(20, 12)))
        self.assertEqual(self.sent, [])

    def test_caps_hold_the_rest_in_the_inbox(self):
        for h in range(0, 24):
            self.n.post({'level': 'urgent', 'title': f'🔴 thing {h}'}, now=at(20, h))
            self.n.post({'title': f'news {h}'}, now=at(20, h, 30))
            for m in range(0, 60, 5):
                self.n.flush(at(20, h, m))
        self.assertLessEqual(sum(k != 'urgent' for k, *_ in self.sent), notify.DAY_CAP)
        self.assertLessEqual(sum(k == 'urgent' for k, *_ in self.sent), notify.URGENT_GUARD)
        v = self.n.view(now=at(20, 23, 59))
        self.assertEqual(v['unread'], 48)
        self.assertEqual(v['days'][-1]['notices'], 48)
        self.assertEqual(v['days'][-1]['pushes'], len(self.sent))

    def test_a_noisy_week_stays_a_handful_a_day(self):
        """About the old alarm volume (130 lines on the worst day, most of them buzzing) replayed through the rules."""
        rnd = random.Random(7)
        for day in range(16, 23):
            for _ in range(130):
                h, m = rnd.randrange(24), rnd.randrange(60)
                text = rnd.choice(['🔴 job failed', '❄️ 89 new players', '🟢 fixed: job', '🔴 box down', 'news'])
                self.n.post(from_alarm(f'{text} {rnd.randrange(40)}', quiet=rnd.random() < .4), now=at(day, h, m))
            for h in range(24):
                for m in range(0, 60, 2):
                    self.n.flush(at(day, h, m))
        for d in self.n.view(now=at(22, 23, 59))['days']:
            self.assertLessEqual(d['pushes'] - d['urgent'], notify.DAY_CAP, d)
            self.assertLessEqual(d['urgent'], notify.URGENT_GUARD, d)

    def test_urgent_has_no_daily_limit_he_meets(self):
        """2026-12-11: four urgent pushes by evening held back 'a box not answering' and the disk result he waited for."""
        for i, h in enumerate((9, 12, 15, 18)):
            self.n.post({'level': 'urgent', 'title': f'🔴 trouble number {i} today'}, now=at(20, h))
        for h in range(8, 20):
            self.n.post({'title': f'news {h}'}, now=at(20, h, 30))
            for m in range(0, 60, 5):
                self.n.flush(at(20, h, m))
        down = self.n.post({'level': 'urgent', 'title': '🔴 devbox not answering for 10 min.'}, now=at(20, 20, 36))
        self.assertEqual(down['state'], 'pushed')
        done = self.n.post({'level': 'urgent', 'title': '✅ devbox disk grown'}, now=at(20, 20, 45))
        self.assertEqual(done['state'], 'held')  # 15 min apart: it waits, it is not dropped
        self.n.flush(at(20, 20, 51))
        self.assertEqual(self.sent[-1][:2], ('urgent', '✅ devbox disk grown'))
        self.assertEqual(sum(k == 'urgent' for k, *_ in self.sent), 6)

    def test_urgent_goes_past_a_spent_quiet_budget(self):
        with self.n.store.connect() as con:
            for i in range(notify.DAY_CAP):
                con.execute("INSERT INTO pushes (at, level, title, body, link, count, channel, ok, error) "
                            "VALUES (?, 'digest', 'x', '', '', 1, 'test', 1, NULL)", (at(20, 8, i),))
        self.n.post({'title': 'news'}, now=at(20, 9))
        self.assertIsNone(self.n.flush(at(20, 13)))  # the quiet budget is spent
        x = self.n.post({'level': 'urgent', 'title': '🔴 login dead'}, now=at(20, 13, 1))
        self.assertEqual(x['state'], 'pushed')

    def test_a_failed_push_is_tried_again(self):
        self.ok = False
        self.n.post({'level': 'urgent', 'title': '🔴 login dead'}, now=at(20, 10))
        self.ok = True
        self.n.flush(at(20, 10, 16))
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.n.view(now=at(20, 11))['notices'][0]['state'], 'pushed')

    def test_the_same_trouble_buzzes_once_a_day(self):
        self.n.post({'level': 'urgent', 'title': '🔴 Claude login needs a refresh on devbox'}, now=at(20, 9))
        again = self.n.post({'level': 'urgent', 'title': '🔴 Claude login needs a refresh on cloud, devbox'},
                            now=at(20, 16))
        self.assertEqual(again['level'], 'normal')  # its urgent slot stays free for a new problem
        new = self.n.post({'level': 'urgent', 'title': '🔴 cloud is down'}, now=at(20, 16, 1))
        self.assertEqual(new['state'], 'pushed')

    def test_his_own_tap_comes_back_alone_and_soon(self):
        self.n.post({'title': 'news 1'}, now=at(20, 9))
        self.n.flush(at(20, 9, 15))  # a digest just went
        self.sent.clear()
        x = self.n.post({'title': '✅ Write the draft: Acme', 'link': '/outreach#leads?l=acme', 'alone': True},
                        now=at(20, 9, 30))
        self.assertEqual(x['state'], 'pushed')
        self.assertEqual(self.sent, [('alone', '✅ Write the draft: Acme', '', 'http://hub/outreach#leads?l=acme')])

    def test_a_slow_push_never_holds_up_a_sender(self):
        import threading
        import time as clock
        gate = threading.Event()
        self.n.inline = False
        self.n.send = lambda *a: (gate.wait(5), (True, 'test', None))[1]
        self.n.post({'level': 'urgent', 'title': '🔴 box down'})
        start = clock.monotonic()
        self.n.post({'title': 'news while it sends'})
        self.assertLess(clock.monotonic() - start, 1)
        gate.set()
        clock.sleep(.05)
        with self.n.sending:  # the push thread is done before the database goes
            pass

    def test_an_agents_job_never_wakes_him(self):
        """Failing jobs, red CI and a full disk are agent work: normal, never urgent (Beacon's own drift: below)."""
        for key, title in [('job:devbox:systemd:sweep', '🔴 devbox: sweep keeps failing'),
                           ('failed-task-agent-5.service', '🔴 task-agent-5 keeps failing (no good run in 20 min)'),
                           ('disk-watch_', '🔴 cloud disk 86% full after cleanup'),
                           ('machine:gamer:disk', '🔴 gamer: disk C: 96% full'),
                           ('', '🔴 Beacon: a change on main fails its checks')]:
            x = self.n.post({'level': 'urgent', 'title': title, 'key': key}, now=at(20, 2))
            self.assertEqual((x['level'], x['state']), ('normal', 'held'), title)
        self.assertEqual(self.sent, [])

    def test_beacons_own_nags_go_to_an_agents_task_not_his_inbox(self):
        """Task 2436: Beacon reporting on its own tooling never reaches the inbox or the phone; one agent task takes it."""
        filed = []
        self.n.file_task = lambda why, x: filed.append((why, x['title']))
        for key, title in [('drift:cloud:collector', '🔴 cloud: its collector stopped updating 6 h ago'),
                           ('drift:laptop:codex', '🔴 laptop: codex 0.151.0 is outdated (newest here 0.172.0)'),
                           ('failed-beacon-layout.service', '🔴 beacon-layout keeps failing'),
                           ('job:cloud:systemd:beacon-quality-nightly', '🔴 cloud: beacon-quality-nightly keeps failing'),
                           ('', '🔑 9 keys on devbox not in the vault yet')]:
            for level in ('urgent', 'normal', 'inbox'):
                x = self.n.post({'level': level, 'title': title, 'key': key}, now=at(20, 2))
                if not x.get('repeat'):
                    self.assertEqual((x['level'], x['state']), ('agent', 'agent'), title)
        self.n.flush(at(20, 12))
        self.assertEqual(self.sent, [])
        self.assertEqual([w for w, _ in filed], ['self'] * 5)
        view = self.n.view(now=at(20, 12))
        self.assertEqual((view['notices'], view['unread'], view['to_agent']), ([], 0, 5))
        self.assertEqual(sum(d['notices'] for d in view['days']), 0)

    def test_his_hands_stay_his_when_beacon_nags(self):
        """A dead GitHub login (drift:…:sources), keys he must enter and other units' failures still reach him."""
        self.n.file_task = lambda *a: self.fail('handed to an agent')
        for key, title in [('drift:hub:sources', "🔴 hub: GitHub login: can't read the source of beacon"),
                           ('', '🔑 Keys on devbox need you: enter the vault password'),
                           ('failed-task-agent-5.service', '🔴 task-agent-5 keeps failing'),
                           ('job:cloud:systemd:event-scout', '🔴 cloud: event-scout keeps failing'),
                           ('vault-health', '🔴 Vault disks: only 1 of 2 left, no second copy')]:
            x = self.n.post({'level': 'normal', 'title': title, 'key': key}, now=at(20, 9))
            self.assertNotEqual(x['state'], 'agent', title)
        self.assertEqual(len(self.n.view(now=at(20, 12))['notices']), 5)

    def test_an_alarm_back_three_days_unfixed_becomes_one_task_and_goes_quiet(self):
        """kiosk buzzed 'stopped reporting' 7 days in a row: on its third day it is an agent's task, not a buzz."""
        filed = []
        self.n.file_task = lambda why, x: filed.append(why)
        first = self.n.post({'level': 'urgent', 'title': '🔴 kiosk stopped reporting (24 h)', 'key': 'machine:kiosk'},
                            now=at(20, 9))
        second = self.n.post({'level': 'urgent', 'title': '🔴 kiosk stopped reporting (48 h)', 'key': 'machine:kiosk'},
                             now=at(21, 9))
        third = self.n.post({'level': 'urgent', 'title': '🔴 kiosk stopped reporting (72 h)', 'key': 'machine:kiosk'},
                            now=at(22, 9))
        self.assertEqual([first['state'], third['state']], ['pushed', 'agent'])
        self.assertNotEqual(second['state'], 'agent')
        self.assertEqual(filed, ['repeat'])
        self.assertEqual(len(self.sent), 2)  # days one and two buzzed; day three is the agent's

    def test_a_login_running_out_keeps_reaching_him_every_day(self):
        """A sign-in warned on day 1 and 2 expires on day 3: that day it must still reach him, never an agent."""
        self.n.file_task = lambda *a: self.fail('handed to an agent')
        for day, title in [(20, 'signs out Fri'), (21, 'signs out Fri'), (22, 'is signed out'), (23, 'is signed out')]:
            x = self.n.post({'title': f'🔑 Claude on devbox {title}', 'key': 'claude-login:devbox', 'every': 86400},
                            now=at(day, 9))
            self.assertNotEqual(x['state'], 'agent', day)
        for day in (20, 21, 22):
            x = self.n.post({'title': '🔑 Keys on devbox need you: enter the vault password'}, now=at(day, 10))
            self.assertNotEqual(x['state'], 'agent', day)

    def test_a_task_agents_result_line_never_becomes_a_second_task(self):
        self.n.file_task = lambda *a: self.fail('handed to an agent')
        for day in (20, 21, 22):
            x = self.n.post({'title': '🤖 Shop waitlist: two signups at once keep both (#2050)'}, now=at(day, 9))
            self.assertNotEqual(x['state'], 'agent', day)
        for day in (20, 21, 22):
            x = self.n.post({'title': '🔴 Claude login needs a refresh on devbox'}, now=at(day, 11))
            self.assertNotEqual(x['state'], 'agent', day)

    def test_a_fix_in_between_resets_the_three_days(self):
        self.n.file_task = lambda *a: self.fail('handed to an agent')
        self.n.post({'title': '🔴 pi offline', 'key': 'machine:pi'}, now=at(20, 9))
        self.n.post({'title': '🟢 pi back online', 'key': 'machine:pi:ok'}, now=at(20, 15))
        self.n.post({'title': '🔴 pi offline', 'key': 'machine:pi'}, now=at(21, 9))
        x = self.n.post({'title': '🔴 pi offline', 'key': 'machine:pi'}, now=at(22, 9))
        self.assertEqual(x['state'], 'held')

    def test_the_fix_task_is_one_task_noted_once_a_day_per_alarm(self):
        sys.path.insert(0, os.path.join(ROOT, 'hub'))
        from tasks import Tasks
        tasks = Tasks(self.n.store)
        self.n.file_task = notify.task_filer(tasks)
        self.n.post({'title': '🔴 cloud: codex is outdated', 'key': 'drift:cloud:codex'}, now=at(20, 9))
        self.n.post({'title': '🔴 cloud: codex is outdated', 'key': 'drift:cloud:codex'}, now=at(20, 16))
        self.n.post({'title': '🔑 2 keys on cloud not in the vault yet', 'body': 'add them'}, now=at(20, 10))
        open_ = tasks.list('open')
        self.assertEqual(len(open_), 1, [t['title'] for t in open_])
        t = tasks.get(open_[0]['id'])
        self.assertIn('claude', t['tags'])
        self.assertIn('## Done-test', t['body'])
        self.assertEqual(len(t['comments']), 2)  # the second codex notice within a day adds nothing
        tasks.update(t['id'], {'status': 'done'})
        self.n.post({'title': '🔴 cloud: codex is outdated', 'key': 'drift:cloud:codex'}, now=at(21, 12))
        self.assertEqual(tasks.get(t['id'])['status'], 'todo')  # a new self-alarm reopens it
        self.assertEqual(len(tasks.get(t['id'])['comments']), 3)

    def test_his_hands_still_break_through(self):
        for key, title in [('machine:devbox', '🔴 devbox is offline (25 h)'),
                           ('fab-signin', '🔴 Signed out of the store: free assets won\'t claim'),
                           ('drift:hub:sources', "🔴 hub: GitHub login: can't read the source of beacon"),
                           ('machine:pi-1', '🔴 pi-1 is offline (2 h)'),
                           ('machine:pi-2', '🔴 pi-2 is offline (2 h)'),
                           ('', '🔑 Claude on devbox is signed out')]:
            x = self.n.post({'level': 'urgent', 'title': title, 'key': key}, now=at(20 + len(self.sent) // 3, 2 + len(self.sent)))
            self.assertEqual(x['state'], 'pushed', title)  # an hour apart, three a day: inside the urgent caps

    def test_a_failure_that_fixes_itself_never_pings(self):
        self.n.post({'level': 'urgent', 'title': '🔴 cloud: Beacon is outdated', 'key': 'drift:cloud:Beacon'},
                    now=at(20, 9))
        for m in range(0, 40, 5):
            self.assertIsNone(self.n.flush(at(20, 9, 11 + m)), m)  # past the batch window, still settling
        self.n.post({'title': '🟢 fixed: cloud: Beacon is outdated', 'key': 'drift:cloud:Beacon:ok'}, now=at(20, 9, 50))
        self.assertIsNone(self.n.flush(at(20, 11)))
        self.assertEqual(self.sent, [])

    def test_a_failure_that_stays_rides_the_digest(self):
        self.n.post({'title': 'news'}, now=at(20, 9))
        self.n.post({'level': 'urgent', 'title': '🔴 devbox: sweep keeps failing', 'key': 'job:devbox:sweep'},
                    now=at(20, 9))
        got = self.n.flush(at(20, 9, 15))
        self.assertEqual((got['count'], self.sent[0][1]), (1, 'news'))  # the failure is still settling
        self.n.post({'title': 'more news'}, now=at(20, 12, 10))
        got = self.n.flush(at(20, 12, 30))
        self.assertEqual(got['count'], 2)
        self.assertIn('🔴 devbox: sweep keeps failing', self.sent[1][2])

    def test_numbered_copies_are_one_trouble(self):
        a = self.n.post({'title': '🔴 task-agent-5 keeps failing', 'key': 'failed-task-agent-5.service'}, now=at(20, 9))
        b = self.n.post({'title': '🔴 task-agent-9 keeps failing', 'key': 'failed-task-agent-9.service'}, now=at(20, 10))
        self.assertEqual(b['id'], a['id'])
        self.assertEqual(notify.topic('🔴 Haiku 4.5 is slow'), '🔴 haiku 4.5 is slow')

    def test_read(self):
        a = self.n.post({'title': 'a'}, now=at(20, 10))
        self.n.post({'title': 'b'}, now=at(20, 10))
        self.assertEqual(self.n.read([a['id']])['read'], 1)
        self.assertEqual(self.n.view(now=at(20, 11))['unread'], 1)
        self.n.read(everything=True)
        self.assertEqual(self.n.view(now=at(20, 11))['unread'], 0)

    def test_alarm_levels(self):
        self.assertEqual(from_alarm('🔴 devbox down')['level'], 'urgent')
        self.assertEqual(from_alarm('🔴 job failed', quiet=True)['level'], 'inbox')
        self.assertEqual(from_alarm('❄️ 89 new players')['level'], 'normal')
        with self.assertRaises(ValueError):
            self.n.post({'title': ' '})



class OutreachDoneTest(unittest.TestCase):
    """A tapped Outreach move's task, closed: one normal notice that opens the lead's card."""

    def test_done_move_notifies_with_the_lead_link(self):
        import server
        from tasks import Tasks
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = Store(os.path.join(tmp.name, 'u.db'))
        tasks, seen = Tasks(store), []
        n = Notify(store, None, TZ)
        tasks.on_close = server.outreach_done(tasks, n, seen.append)
        body = 'Write it.\n\nOutreach lead: coach / Urban Gym Brno\nBeacon move: draft\n'
        t = tasks.create({'title': 'Write the draft: Urban Gym Brno', 'body': body, 'project': 'coach'})
        other = tasks.create({'title': 'Unrelated', 'project': 'coach'})
        tasks.update(t['id'], {'status': 'done'})
        tasks.update(other['id'], {'status': 'done'})
        self.assertEqual(seen, [t['id'], other['id']])  # the slot's earlier owner still runs
        got = n.view()['notices']
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]['title'], got[0]['level'], got[0]['link']),
                         ('✅ Write the draft: Urban Gym Brno', 'normal', '/outreach#leads?l=coach-urban-gym-brno'))
        self.assertEqual(server.outreach_link('Outreach lead: coach / Café Ýes\n'), '/outreach#leads?l=coach-cafe-yes')


if __name__ == '__main__':
    unittest.main()
