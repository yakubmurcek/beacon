"""Notices (hub/notify.py): every notice reaches the inbox, only urgent ones and a handful of quiet ones a day reach the phone."""
import os
import random
import sys
import tempfile
import unittest
from collections import Counter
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
        x = self.n.post({'level': 'urgent', 'title': '🔴 devbox down', 'link': '/machines'}, now=at(20, 9))
        self.assertEqual(x['state'], 'pushed')
        self.assertEqual(self.sent, [('urgent', '🔴 devbox down', '', 'http://hub/machines')])

    def test_a_message_of_one_text_is_its_first_line_and_the_rest(self):
        x = self.n.post({'text': 'Backup done\n12 GB\nto the NAS'}, now=at(20, 9))
        self.assertEqual((x['title'], x['body']), ('Backup done', '12 GB\nto the NAS'))

    def test_the_same_words_within_six_hours_are_one_notice_counted_again(self):
        first = self.n.post({'title': 'Backup done'}, now=at(20, 9))
        again = self.n.post({'title': 'Backup done'}, now=at(20, 14))
        self.assertEqual((again['id'], again['repeats'], again['repeat']), (first['id'], 1, True))
        later = self.n.post({'title': 'Backup done'}, now=at(20, 16))
        self.assertNotEqual(later['id'], first['id'])
        self.assertNotIn('repeat', later)

    def test_news_of_the_same_thing_is_told_again_a_trouble_is_not(self):
        for title, key, state in (('Backup done', 'backup', 'held'), ('🔴 Sync keeps failing', 'job:pi:systemd:sync', 'kept')):
            self.n.post({'title': title, 'key': key}, now=at(20, 9))
            self.n.flush(at(20, 9, 40))
            again = self.n.post({'title': f'{title}: 14 files', 'key': key}, now=at(20, 11))
            self.assertEqual(again['state'], state, title)

    def test_nothing_rings_at_night_but_what_is_being_lost(self):
        """2026-12-01: 16 of 58 pushes rang between 23:00 and 7:00, all machine noise he could not act on in bed."""
        self.n.post({'level': 'urgent', 'title': '🔴 devbox stopped reporting (11 min)', 'key': 'machine:devbox'}, now=at(20, 3))
        self.n.post({'level': 'urgent', 'title': '🔴 Signed out of the store', 'key': 'store'}, now=at(20, 3, 20))
        self.n.post({'title': 'news'}, now=at(20, 3))
        self.n.flush(at(20, 4))
        self.assertEqual(self.sent, [])
        self.assertIsNone(self.n.health(at(20, 7)))  # waiting for the morning is not a dead channel
        self.n.post({'level': 'urgent', 'title': '🔴 Money is being spent by a loop', 'key': 'wake:spend'}, now=at(20, 4, 30))
        self.assertEqual([t for _, t, *_ in self.sent], ['🔴 Money is being spent by a loop'])
        self.sent.clear()
        self.n.post({'title': '🟢 fixed: devbox stopped reporting (11 min)', 'key': 'machine:devbox:ok'}, now=at(20, 5))
        self.n.flush(at(20, 8, 1))
        self.assertEqual([t for _, t, *_ in self.sent], ['🔴 Signed out of the store'])  # the other fixed itself by then

    def loss(self, amount, when):
        title = f'🔴 A loop is spending money: ${amount} so far'
        return self.n.post({'level': 'urgent', 'title': title, 'key': 'wake:spend'}, now=when)

    def test_a_loss_that_grew_or_is_back_rings_again_by_day(self):
        """It was kept for the day as "the same trouble", and after its 🟢 it waited 4 h, while the money went."""
        self.loss(10, at(20, 9))
        self.loss(12, at(20, 9, 30))  # the same loss, a bit on
        self.assertEqual(len(self.sent), 1)
        self.loss(40, at(20, 10))
        self.assertEqual([t for _, t, *_ in self.sent][1:], ['🔴 A loop is spending money: $40 so far'])
        self.loss(41, at(20, 10, 30))
        self.assertEqual(len(self.sent), 2)
        self.n.post({'title': '🟢 the loop stopped', 'key': 'wake:spend:ok'}, now=at(20, 11))
        self.loss(5, at(20, 11, 20))
        self.assertEqual(len(self.sent), 3)

    def test_a_loss_rings_at_night_no_more_than_before(self):
        self.loss(10, at(20, 23))
        self.loss(400, at(21, 1))  # he heard of it: the bigger sum waits for the morning
        self.n.flush(at(21, 7, 59))
        self.assertEqual(len(self.sent), 1)
        self.n.flush(at(21, 8, 1))
        self.assertEqual(len(self.sent), 2)
        self.sent.clear()
        self.loss(10, at(22, 23))
        self.n.post({'title': '🟢 the loop stopped', 'key': 'wake:spend:ok'}, now=at(22, 23, 30))
        self.loss(10, at(23, 0, 30))  # back within REPING
        self.assertEqual(len(self.sent), 1)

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
        self.assertEqual((kind, title, link), ('digest', '📬 7 news', 'http://hub/inbox'))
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
        self.assertEqual(Counter(k for k, *_ in self.sent), {'urgent': 14, 'digest': 5})  # what the gaps let out in a day
        v = self.n.view(now=at(20, 23, 59))
        self.assertEqual(v['unread'], 48)
        self.assertEqual(v['days'][-1]['notices'], 48)
        self.assertEqual(v['days'][-1]['pushes'], len(self.sent))

    def test_a_looping_sender_and_a_day_of_taps_stop_at_their_caps(self):
        """Far more than either cap, spaced so no gap rule holds them back: only the caps can."""
        for i in range(notify.URGENT_GUARD + 10):
            self.n.post({'level': 'urgent', 'title': f'🔴 {chr(97 + i % 26) * 4}{i} off'}, now=at(20, 8) + i * notify.URGENT_GAP)
        self.assertEqual(Counter(k for k, *_ in self.sent), {'urgent': notify.URGENT_GUARD, 'digest': 1})  # the rest rides along
        self.sent.clear()
        for i in range(notify.DAY_CAP + 10):
            self.n.post({'title': f'✅ {chr(97 + i) * 4} done', 'alone': True}, now=at(21, 9, i))
        self.assertEqual(Counter(k for k, *_ in self.sent)['alone'], notify.DAY_CAP)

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
            self.assertIn(d['pushes'] - d['urgent'], range(1, notify.DAY_CAP + 1), d)  # some, never none
            self.assertIn(d['urgent'], range(1, notify.URGENT_GUARD + 1), d)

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

    def test_a_failed_web_push_stays_in_the_inbox_and_never_goes_to_telegram(self):
        import subprocess

        import server
        import webpush
        from tasks import Tasks
        self.assertFalse(any(hasattr(notify, f) for f in ('telegram', 'legacy_bin', 'first_of')))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        saved = {k: getattr(server.Handler, k, None) for k in ('store', 'tasks', 'webpush', 'notify', 'talk')}
        real_run, real_env = subprocess.run, os.environ.pop('VAPID_PRIVATE_KEY', None)
        import machines
        hooks = machines.NOTIFY, machines.PHONE  # start_notify sets both: other tests must not inherit them
        server.Handler.store = Store(os.path.join(tmp.name, 'u.db'))
        server.Handler.tasks = Tasks(server.Handler.store)
        server.Handler.talk = type('Talk', (), {'send': None})()

        def no_subprocess(*a, **k):
            raise AssertionError(f'no command may carry a push: {a}')
        subprocess.run = no_subprocess
        try:
            server.start_notify(live=True, loops=False)
            n = server.Handler.notify
            n.inline = True
            self.assertIsInstance(server.Handler.webpush, webpush.WebPush)
            n.post({'level': 'urgent', 'title': '🔴 the home server is offline'}, now=at(20, 10))
            n.flush(at(20, 10, 20))
            got = n.view(now=at(20, 11))
            self.assertEqual(got['notices'][0]['state'], 'held')  # waits in the inbox, tried again next pass
            self.assertEqual({p['channel'] for p in got['pushes']}, {'webpush'})
            self.assertFalse(any(p['ok'] for p in got['pushes']))
            self.assertEqual(got['channel'], 'none')
            self.assertEqual(machines.PHONE(at(20, 11)), 'phone pings are off: the hub has no push key')  # on /machines
            self.assertTrue(server.Handler.talk.send('🔇 Beacon talk lost its own voice'))  # talk's alarm: a notice too
            self.assertEqual(n.view()['notices'][0]['source'], '🗣️ Talk')
        finally:
            subprocess.run = real_run
            machines.NOTIFY, machines.PHONE = hooks
            if real_env is not None:
                os.environ['VAPID_PRIVATE_KEY'] = real_env
            for k, v in saved.items():
                setattr(server.Handler, k, v)

    def test_a_dead_channel_backs_off_and_is_named(self):
        self.ok = False
        with self.assertLogs('beacon.notify', 'WARNING') as logs:
            self.n.post({'level': 'urgent', 'title': '🔴 login dead'}, now=at(20, 10))  # failure 1
            self.n.flush(at(20, 10, 0) + 30)  # inside RETRY: no try
            self.n.flush(at(20, 10, 1))  # failure 2, then wait 2 min
            self.n.flush(at(20, 10, 2))
            self.n.flush(at(20, 10, 3))  # failure 3, then wait 4 min
            self.assertEqual(self.n.health(at(20, 10, 3)),
                             'phone pings fail: 3 tries in a row, nothing reached the phone for 1 h')
            for minute in range(4, 60):
                self.n.flush(at(20, 10, minute))
        self.assertEqual(len(self.sent), 6)  # 10:00, :01, :03, :07, :15, :31: not one a minute
        self.assertEqual(len(self.n.view(now=at(20, 11))['pushes']), 6)
        self.assertEqual(sum('fail' in x for x in logs.output), 1)  # one warning when it went down
        self.assertEqual(self.n.health(at(20, 11)), 'phone pings fail: 6 tries in a row, nothing reached the phone for 1 h')
        self.n.flush(at(20, 11, 30))  # past RETRY_MAX: tried again even at its slowest
        self.assertEqual(len(self.sent), 7)
        self.ok = True
        with self.assertLogs('beacon.notify', 'WARNING') as logs:
            self.n.flush(at(20, 12, 1))
        self.assertEqual(self.n.view(now=at(20, 13))['notices'][0]['state'], 'pushed')
        self.assertIn('work again', logs.output[0])
        self.assertIsNone(self.n.health(at(20, 13)))

    def test_an_urgent_notice_stuck_in_the_inbox_is_named(self):
        self.ok = False
        self.n.post({'level': 'urgent', 'title': '🔴 login dead'}, now=at(20, 10))
        self.assertIsNone(self.n.health(at(20, 10, 30)))  # one failure, half an hour: not yet
        self.assertEqual(self.n.health(at(20, 12)),
                         'urgent notices wait in the inbox (1): none reached the phone for 2 h')
        self.n.off = lambda: 'no phone turned them on in the Beacon app'
        self.assertEqual(self.n.health(at(20, 12)), 'phone pings are off: no phone turned them on in the Beacon app')

    def test_the_same_trouble_buzzes_once_a_day(self):
        self.n.post({'level': 'urgent', 'title': '🔴 Claude login needs a refresh on devbox'}, now=at(20, 9))
        again = self.n.post({'level': 'urgent', 'title': '🔴 Claude login needs a refresh on cloud, devbox'},
                            now=at(20, 16))
        self.assertEqual((again['level'], again['state']), ('urgent', 'kept'))  # on the page, no second ping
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
        gate, sending, sent = threading.Event(), threading.Event(), threading.Event()

        def slow(*_):
            sending.set()
            gate.wait(5)
            sent.set()
            return True, 'test', None
        self.n.inline, self.n.send = False, slow
        self.n.post({'level': 'urgent', 'title': '🔴 box down', 'key': 'wake:box'})  # a key that rings at any hour
        self.assertTrue(sending.wait(5))  # the push is under way
        start = clock.monotonic()
        self.n.post({'title': 'news while it sends'})
        self.assertLess(clock.monotonic() - start, 1)
        self.assertFalse(sent.is_set())  # it was still sending when the post came back
        gate.set()
        with self.n.sending:  # the push thread is done before the database goes
            pass

    def test_an_agents_job_never_wakes_him(self):
        """Outdated copies, failing jobs, red CI and a full disk are agent work: normal, never urgent."""
        for key, title in [('drift:cloud:collector', '🔴 cloud: its collector stopped updating 6 h ago'),
                           ('job:devbox:systemd:sweep', '🔴 devbox: sweep keeps failing'),
                           ('failed-task-agent-5.service', '🔴 task-agent-5 keeps failing (no good run in 20 min)'),
                           ('disk-watch_', '🔴 cloud disk 86% full after cleanup'),
                           ('machine:gamer:disk', '🔴 gamer: disk C: 96% full'),
                           ('', '🔴 Beacon: a change on main fails its checks')]:
            x = self.n.post({'level': 'urgent', 'title': title, 'key': key}, now=at(20, 2))
            self.assertEqual((x['level'], x['state']), ('normal', 'held'), title)
        self.assertEqual(self.sent, [])

    def test_his_hands_still_break_through(self):
        for key, title in [('machine:devbox', '🔴 devbox is offline (25 h)'),
                           ('fab-signin', '🔴 Signed out of the store: free assets won\'t claim'),
                           ('drift:hub:sources', "🔴 hub: GitHub login: can't read the source of beacon"),
                           ('machine:pi-1', '🔴 pi-1 is offline (2 h)'),
                           ('machine:pi-2', '🔴 pi-2 is offline (2 h)'),
                           ('', '🔑 Claude on devbox is signed out')]:
            x = self.n.post({'level': 'urgent', 'title': title, 'key': key}, now=at(20, 9 + len(self.sent)))
            self.assertEqual(x['state'], 'pushed', title)  # an hour apart, by day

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
        self.n.post({'level': 'urgent', 'title': '🔴 devbox: sweep keeps failing', 'key': 'job:devbox:systemd:sweep'},
                    now=at(20, 9))
        got = self.n.flush(at(20, 9, 15))
        self.assertEqual((got['count'], self.sent[0][1]), (1, 'news'))  # the failure is still settling
        self.n.post({'title': 'more news'}, now=at(20, 12, 10))
        got = self.n.flush(at(20, 12, 30))
        self.assertEqual(got['count'], 2)
        self.assertEqual(self.sent[1][1], '📬 1 broken, 1 news')  # what is inside, so he can leave it
        self.assertIn('🔴 Sweep keeps failing on devbox', self.sent[1][2])  # a sentence, not a log line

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
