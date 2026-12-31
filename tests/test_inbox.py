"""What the inbox shows (hub/inbox.py): one entry per trouble in plain words, what needs him apart from the rest, one action."""
import os
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'hub'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import inbox
import logins
from inbox import DAY, Known, sentence, threads, trouble
from notify import Notify
from store import Store
from test_tasks import LiveHub

NOW = 1_800_000_000.0
HOUR = 3600


class Rows:
    """Notices as the table keeps them, oldest first."""

    def __init__(self):
        self.rows = []

    def add(self, title, ago, **more):
        blank = {'body': '', 'key': '', 'level': 'normal', 'source': '🖥️ devbox', 'link': '', 'state': 'pushed',
                 'read_at': None, 'repeats': 0}
        self.rows.append({**blank, 'id': len(self.rows) + 1, 'created_at': NOW - ago, 'title': title, **more})
        return self

    def show(self, known=None):
        return threads(self.rows, known or Known(), NOW)


class OneTroubleTest(unittest.TestCase):
    def test_every_senders_alarm_about_one_job_is_one_entry(self):
        got = Rows().add('⚠️ Background job sync on devbox keeps failing', 5 * HOUR, key='failed-sync.service') \
            .add('🔴 devbox: sync keeps failing', 4 * HOUR, key='job:devbox:systemd:sync', level='inbox', source='🖥️ Machines') \
            .add('⚠️ Photo copy stopped: rsync exit 11. Log: ~/x.log', 3 * HOUR, key='sync').show()
        self.assertEqual([(t['group'], t['title'], t['times'], t['from']) for t in got],
                         [('broken', 'Photo copy stopped', 3, 'devbox')])

    def test_the_same_job_on_two_machines_is_two(self):
        got = Rows().add('🔴 devbox: sync keeps failing', HOUR, key='job:devbox:systemd:sync') \
            .add('🔴 laptop: com.example.sync keeps failing', HOUR, key='job:laptop:launchd:com.example.sync') \
            .add('⚠️ Sync says no', HOUR, key='sync').show()
        self.assertEqual(len(got), 3)  # whose 'sync' it is can't be told: it stays on its own

    def test_names_behind_the_senders_words(self):
        same = [({'key': 'machine:devbox'}, {'title': '🔴 devbox not answering for 10 min.'}),
                ({'key': 'claude-login:devbox'}, {'title': '🔴 Claude login needs a refresh on devbox'}),
                ({'key': 'main-red-me/app'}, {'title': '✅ App: main passes its checks again'}),
                ({'title': '🔑 9 keys not saved'}, {'title': '🔑 2 keys not saved'})]
        for a, b in same:
            blank = {'key': '', 'title': '', 'source': ''}
            self.assertEqual(trouble({**blank, **a}), trouble({**blank, **b}), b)
        one, two = ({'key': '', 'source': '', 'title': f'🔴 pi-{n} is away'} for n in (1, 2))
        self.assertNotEqual(trouble(one), trouble(two))

    def test_a_malformed_key_never_breaks_the_page(self):
        for key in ('job:', 'job:x', 'failed-', 'machine:', 'drift:', ':ok'):
            self.assertEqual(len(Rows().add('🔴 odd', 10, key=key).show()), 1, key)


class EndsTest(unittest.TestCase):
    def test_a_green_notice_closes_it_and_a_new_failure_opens_a_new_one(self):
        rows = Rows().add('🔴 devbox: sync keeps failing', 9 * HOUR, key='job:devbox:systemd:sync') \
            .add('🟢 fixed: devbox: sync keeps failing', 8 * HOUR, key='job:devbox:systemd:sync:ok', level='inbox')
        t = rows.show()[0]
        self.assertEqual((t['group'], t['over'], t['title'], t['action']),
                         ('earlier', 'fixed', 'Sync works again on devbox', None))
        t = rows.add('🔴 devbox: sync keeps failing', HOUR, key='job:devbox:systemd:sync').show()[0]
        self.assertEqual((t['group'], t['since'], t['times']), ('broken', NOW - HOUR, 1))

    def test_the_hubs_alarm_list_closes_what_it_no_longer_names(self):
        rows = Rows().add('⚠️ Background job sync on devbox keeps failing', 5 * HOUR, key='failed-sync.service')
        self.assertEqual(rows.show(Known(alarms={'job:devbox:systemd:sync'}))[0]['group'], 'broken')
        gone = rows.show(Known(alarms=set()))[0]
        self.assertEqual((gone['over'], gone['title']), ('quiet', 'Sync keeps failing on devbox'))  # no 🟢: never 'fixed'
        self.assertEqual(rows.show(Known(alarms=None))[0]['group'], 'broken')  # not known: nothing is claimed fixed
        fresh = Rows().add('⚠️ Background job sync on devbox keeps failing', 600, key='failed-sync.service')
        self.assertEqual(fresh.show(Known(alarms=set()))[0]['group'], 'broken')  # the list has not caught up yet

    def test_what_nobody_reports_any_more_leaves(self):
        self.assertEqual(Rows().add('🔴 odd smell', 2 * DAY, level='urgent').show()[0]['group'], 'needs')
        self.assertEqual(Rows().add('🔴 odd smell', 4 * DAY, level='urgent').show()[0]['over'], 'quiet')

    def test_a_tasks_ask_ends_with_its_card_or_its_pull_request(self):
        ask = Rows().add('🧭 Shop page (#7)', HOUR, body='Before I hand this over, one question: which photo?')
        merge = Rows().add('🤖 Shop page (#7)', HOUR, body='It is ready.\nMerge it, or tell me what to change.')
        noted = {7: {'https://github.com/me/shop/pull/3'}}
        self.assertEqual(ask.show()[0]['title'], 'Question about: Shop page')
        self.assertEqual(merge.show()[0]['title'], 'Ready to merge: Shop page')
        for rows, still, gone in ((ask, Known(asked={7}), Known(asked=set())),
                                  (merge, Known(merging={7}, prs_at=NOW), Known(merging={8}, prs_at=NOW, noted=noted))):
            self.assertEqual(rows.show(still)[0]['group'], 'needs')
            self.assertEqual(rows.show(gone)[0]['over'], 'closed')
            self.assertEqual(rows.show(Known(tasks={7: ('done', 'Shop page')}))[0]['over'], 'closed')


    def test_green_pull_requests_end_when_none_of_them_waits(self):
        def pr(n, repo='me/shop', red=False, age=9):
            return {'url': f'https://github.com/{repo}/pull/{n}', 'red': red, 'age_days': age, 'tasks': []}
        def show(*prs, at=NOW):
            still = {p['url']: (p['age_days'], p['red']) for p in prs}
            return Rows().add('⏸️ shop: 19 green PRs open over 1 working day', 2 * DAY, key='stuck-prs-me/Shop').show(
                Known(merging=set(), still=still, prs_at=at))[0]
        self.assertEqual((show(pr(1))['group'], show(pr(1))['title']),
                         ('needs', '1 pull request in shop waits for your Merge'))  # today's number, not that day's
        self.assertEqual(show(pr(1, 'me/other'), pr(3, age=0))['over'], 'closed')
        self.assertEqual(show(pr(1), pr(2, red=True))['title'], '1 pull request in shop waits for your Merge')
        self.assertEqual(show(pr(2, red=True))['group'], 'needs')  # one failed check: still open, so still his
        self.assertIn('19', show(at=NOW - 3 * DAY)['title'])  # GitHub not read since: nothing is claimed
        self.assertEqual(show(at=NOW - 3 * DAY)['group'], 'needs')

    def test_a_sign_in_ends_its_notice_without_a_green_one(self):
        rows = Rows().add('🔑 Claude on devbox is signed out', 2 * HOUR, key='claude-login:devbox', source='🔑 Claude logins')
        self.assertEqual(rows.show(Known(signed_in={'devbox': (NOW, 0)}))[0]['over'], 'fixed')
        for seen in ({}, {'laptop': (NOW, 0)}, {'devbox': (NOW - 3 * HOUR, 0)}):
            self.assertEqual(rows.show(Known(signed_in=seen))[0]['group'], 'needs')

    def test_a_login_the_server_refuses_ends_only_with_a_new_sign_in(self):
        for level in ('urgent', 'normal'):  # the box's own check: its end date is 20 days off, so the hub reads it as good
            rows = Rows().add('🔴 Claude login needs a refresh on devbox', 2 * HOUR, level=level, source='🤖 Claude Code',
                              body="• devbox: login refused by Claude's servers")
            self.assertEqual(rows.show(Known(signed_in={'devbox': (NOW, 0)}))[0]['group'], 'needs')
            self.assertEqual(rows.show(Known(signed_in={'devbox': (NOW, NOW - 3 * HOUR)}))[0]['group'], 'needs')
            self.assertEqual(rows.show(Known(signed_in={'devbox': (NOW, NOW - HOUR)}))[0]['over'], 'fixed')
            rows.add('🔑 Claude on devbox signs out Friday', HOUR, key='claude-login:devbox', source='🔑 Claude logins')
            self.assertEqual(rows.show(Known(signed_in={'devbox': (NOW, 0)}))[0]['group'], 'needs')

    def test_waiting_answers_end_once_they_are_taken(self):
        rows = Rows().add('⚠️ Your answers on Decisions wait and no run has started for 20 min', 5 * HOUR, key='dispatch-stuck')
        for waits, over in ((0.0, 'fixed'), (NOW - 60, 'fixed'), (NOW - 6 * HOUR, ''), (None, '')):
            self.assertEqual(rows.show(Known(answer_waits=waits))[0]['over'], over, waits)


class ReviewTest(unittest.TestCase):
    """What a fresh review found on 2026-12-23: troubles that hid while they were still on."""

    def test_the_live_alarm_list_wins_over_green_and_silence(self):
        on = Known(alarms={'machine:devbox', 'job:devbox:schtask:train:once'})
        rows = Rows().add('🔴 devbox is offline (1 h)', 9 * HOUR, key='machine:devbox', level='urgent') \
            .add('🟢 fixed: devbox is offline (1 h)', 8 * HOUR, key='machine:devbox:ok', level='inbox')
        self.assertEqual((rows.show(on)[0]['group'], rows.show(Known(alarms=set()))[0]['over']), ('needs', 'fixed'))
        once = Rows().add('🔴 devbox: train failed on its one run', 5 * DAY, key='job:devbox:schtask:train:once')
        self.assertEqual((once.show(on)[0]['group'], once.show(Known(alarms=set()))[0]['over']), ('broken', 'quiet'))

    def test_an_open_trouble_keeps_its_highest_level_and_his_step(self):
        t = Rows().add('🔴 Store says no', 9 * HOUR, key='store', level='urgent', body='👉 Call them.') \
            .add('🔴 Store says no', HOUR, key='store').show()[0]
        self.assertEqual((t['group'], t['urgent'], t['step']), ('needs', True, 'Call them.'))

    def test_a_backup_that_needs_the_laptop_awake_is_his(self):
        got = Rows().add('⚠️ Backup stopped working: rsync exit 11', 3 * HOUR, key='backup', source='🖥️ laptop') \
            .add('🔴 laptop: backup keeps failing', 2 * HOUR, key='job:laptop:launchd:com.example.backup') \
            .add('⚠️ Backup: nothing new for 90 h. Open the laptop and leave it awake', 4 * HOUR, key='backup-stale').show()
        self.assertEqual([(t['group'], t['times']) for t in got], [('needs', 1), ('broken', 2)])

    def test_what_github_has_not_answered_yet_is_open(self):
        def over(body='It is in PR #12.', **known):
            return Rows().add('🤖 Shop (#7)', 300, body=f'{body}\nMerge it, or tell me what to change.') \
                .show(Known(merging=set(), **known))[0]['over']
        ours, theirs = ('https://github.com/me/shop/pull/12', 'https://github.com/me/other/pull/12')
        noted = {7: {ours}}
        self.assertEqual(over(prs_at=NOW - 600, noted=noted), '')          # read before the ask
        self.assertEqual(over(prs_at=NOW, noted=noted, prs={ours}), '')    # open, only not linked to its task yet
        self.assertEqual(over(prs_at=NOW, prs=set()), '')                  # whose PR 12 it is can't be told
        self.assertEqual(over(prs_at=NOW, noted=noted, prs={theirs}), 'closed')  # another repo's 12 is not this one
        self.assertEqual(over(f'It is in {ours}', prs_at=NOW, prs={ours}), '')
        self.assertEqual(over(f'It is in {ours}', prs_at=NOW, prs={theirs}), 'closed')

    def test_every_suffix_of_a_key_goes(self):
        for end in (':ok', ':gone', ':gone:ok', ':once:ok'):
            self.assertEqual(trouble({'key': 'job:devbox:systemd:sync' + end}), 'job:devbox:sync')

    def test_a_job_self_repair_gave_up_on_waits_for_him(self):
        rows = Rows().add('🙋 Backup needs you', 9 * DAY, key='repair:backup', body='👉 Sign in.')
        self.assertEqual(rows.show()[0]['group'], 'needs')
        rows.add('🟢 Backup works again', HOUR, key='repair:backup', level='inbox')
        self.assertEqual(rows.show()[0]['over'], 'fixed')


class GroupsTest(unittest.TestCase):
    def test_his_hands_are_apart_from_agents_work_and_news(self):
        cases = [('needs', '🔴 devbox stopped reporting (20 min)', 'machine:devbox', 'urgent'),
                 ('needs', '🔑 Claude on devbox is signed out', 'claude-login:devbox', 'normal'),
                 ('needs', '🙋 Nightly backup needs you', 'repair:nightly', 'normal'),
                 ('broken', '⏸️ Self-repair paused itself for 6 hours', 'repair:paused', 'normal'),
                 ('broken', '🔴 devbox: main disk 97% full', 'machine:devbox:disk', 'normal'),
                 ('broken', '🔴 app: main is red (tests)', 'main-red-me/app', 'urgent'),
                 ('news', '🎟 3 new events', '', 'normal'),
                 ('earlier', 'just a record', '', 'inbox')]
        for group, title, key, level in cases:
            self.assertEqual(Rows().add(title, HOUR, key=key, level=level).show()[0]['group'], group, title)

    def test_done_leaves_and_a_new_report_brings_it_back(self):
        rows = Rows().add('🔴 devbox is offline (2 h)', 30 * HOUR, key='machine:devbox', level='urgent', read_at=NOW - DAY)
        self.assertEqual((rows.show()[0]['group'], rows.show()[0]['over']), ('earlier', 'done'))
        rows.add('🔴 devbox is offline (26 h)', HOUR, key='machine:devbox', level='urgent')
        self.assertEqual(rows.show()[0]['group'], 'needs')

    def test_old_news_leaves_the_unread_count_by_itself(self):
        def news(ago, **more):
            t = Rows().add('📈 Numbers are in', ago, **more).show()[0]
            return t['group'], t['unread']
        self.assertEqual(news(HOUR), ('news', True))
        self.assertEqual(news(HOUR, read_at=NOW), ('news', False))
        self.assertEqual(news(30 * HOUR), ('news', False))
        self.assertEqual(news(4 * DAY), ('earlier', False))
        brief = Rows().add('☀️ Monday', 30 * HOUR, source='Brief').add('☀️ Tuesday', 6 * HOUR, source='Brief').show()
        self.assertEqual([t['group'] for t in brief], ['news', 'earlier'])

    def test_many_asks_of_one_kind_are_one_entry(self):
        rows = Rows()
        for n in range(3):
            rows.add(f'🧭 Page {n} (#{n + 1})', HOUR, body='Before I hand this over, one question: which?')
        rows.add('🤖 Shop (#9)', HOUR, body='Merge it, or tell me what to change.') \
            .add('⏸️ app: 4 green PRs open over 1 working day', HOUR,
                 body='• a https://github.com/me/app/pull/1\n• b https://github.com/me/app/pull/2')
        got = {t['title']: t for t in rows.show()}
        self.assertEqual(set(got), {'3 agents have a question for you', 'Finished work waits for your Merge'})
        self.assertEqual(got['3 agents have a question for you']['ids'], [1, 2, 3])  # one Done covers all of them
        self.assertEqual(got['Finished work waits for your Merge']['items'],
                         [{'title': 'Shop', 'href': '/tasks#/task/9'},
                          {'title': '4 pull requests in app wait for your Merge', 'href': 'https://github.com/me/app/pulls'}])


    def test_urgent_is_on_top_of_what_needs_him_then_the_newest(self):
        got = Rows().add('🔴 Store says no', 5 * HOUR, key='store', level='urgent') \
            .add('🙋 Backup needs you', 3 * HOUR, key='repair:b').add('🙋 Photos needs you', HOUR, key='repair:p').show()
        self.assertEqual([(t['urgent'], t['at']) for t in got],
                         [(True, NOW - 5 * HOUR), (False, NOW - HOUR), (False, NOW - 3 * HOUR)])


class WordsTest(unittest.TestCase):
    def test_alarm_lines_become_sentences(self):
        jobs = {'tv-on': ('TV at five', '')}
        for want, title, key in [
                ('TV at five keeps failing on pi', '🔴 pi: tv-on keeps failing', 'job:pi:systemd:tv-on'),
                ('Photo snapshots keep failing on pi', '🔴 pi: photo-snapshots keeps failing', 'job:pi:systemd:photo-snapshots'),
                ('UI review did not run when it should have on pi', '🔴 pi: ui-review did not run when it should have',
                 'job:pi:systemd:ui-review'),
                ('Task agent 5 keeps failing', '🔴 task-agent-5 keeps failing (no good run)', 'failed-task-agent-5.service'),
                ('pi has been silent for 18 days', '🔴 pi stopped reporting (432 h)', 'machine:pi'),
                ('pi stopped sending its numbers', '🔴 pi: its collector stopped updating 6 h ago', 'drift:pi:collector'),
                ('claude on pi is an old version', '🔴 pi: claude 2.1.3 is outdated (newest here 2.2.0)', 'drift:pi:claude'),
                ('Mac backup stopped', '⚠️ Mac backup stopped: rsync exit 11. Log: ~/x/y.log on the Mac', 'mac-backup'),
                ('Daily collection had errors on pi',
                 '🔴 Daily collection had errors on pi: sales 2026: tool --vendor: Error: no', 'x'),
                ('Not live yet: the text is ready', '⚠️ Not live yet: the text is ready', '')]:
            self.assertEqual(sentence(title, key, jobs), want)

    def test_a_title_that_says_nothing_takes_the_next_line(self):
        self.assertEqual(inbox.headline('🔴 Needs a look:', '• disk 2 is failing\nrest'),
                         ('🔴 Needs a look: disk 2 is failing', 'rest'))
        self.assertEqual(inbox.headline('🔴 Disk 2 is failing', 'rest'), ('🔴 Disk 2 is failing', 'rest'))

    def test_the_give_up_notice_reads_as_step_why_and_tried(self):
        """Self-repair's one alert when it gives up: what broke, what was tried, his next step."""
        t = Rows().add('🙋 Nightly backup needs you', 60, key='repair:nightly', link='/map#backup/nightly',
                       source='🔧 Self-repair',
                       body='👉 Sign in again on devbox.\nWhy: Its login expired.\n'
                            'What it is for: Copies photos.\nTried: Ran it again.').show()[0]
        self.assertEqual([t[k] for k in ('title', 'step', 'why', 'what', 'tried', 'detail')],
                         ['Nightly backup needs you', 'Sign in again on devbox.', 'Its login expired.',
                          'Copies photos.', 'Ran it again.', ''])
        self.assertEqual(t['action'], {'label': 'See the job', 'href': '/map#backup/nightly', 'icon': 'job'})

    @mock.patch.object(inbox, 'MACHINES', {'devbox': {}, 'laptop': {}})
    def test_one_action_or_none(self):
        def act(title, **more):
            return Rows().add(title, 60, **more).show()[0]['action']
        self.assertEqual(act('🎁 Signed out', body='👉 ssh devbox sudo claim login')['copy'], 'ssh devbox sudo claim login')
        for step in ('ssh devbox rm -rf x', 'ssh evil.example sudo claim login', 'sudo claim login; rm x', 'claude mcp add x'):
            self.assertIsNone(act('🎁 Signed out', body=f'👉 {step}'), step)
        # self-repair's words can come from a log through a model: neither its command nor its link is offered
        self.assertIsNone(act('🙋 Backup needs you', key='repair:backup',
                              body='👉 ssh devbox sudo claim login https://evil.example'))
        self.assertEqual(act('🔑 Claude signs out', link='https://hub/machines#/login/devbox')['label'], 'Sign in')
        self.assertEqual(act('🔴 pi is offline (2 h)', key='machine:pi')['href'], '/machines#/m/pi')
        self.assertIsNone(act('📥 45 files filed'))
        self.assertNotIn('reply here', str(Rows().add('🔴 pi: sync keeps failing', 60, key='job:pi:systemd:sync',
                                                      body='👉 reply here: fix sync on pi').show()))


class HubTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.sent = []

        def send(*a):
            self.sent.append(a)
            return True, 'test', None
        self.n = Notify(Store(os.path.join(self.tmp.name, 'u.db')), send, 'UTC')
        self.n.inline = True
        self.noon = NOW - NOW % DAY + 12 * HOUR

    def test_a_flapping_job_pings_once_a_day_whoever_reports_it(self):
        for i in range(5):
            at = self.noon - 3 * HOUR + i * 2 * HOUR
            self.n.post({'title': '⚠️ Background job sync on devbox keeps failing', 'key': 'failed-sync.service',
                         'source': '🖥️ devbox'}, now=at)
            self.n.flush(at + HOUR + 60)
            self.n.post({'text': '🔴 devbox: sync keeps failing', 'key': 'job:devbox:systemd:sync',
                         'source': '🖥️ Machines'}, now=at + HOUR + 90)
        self.assertEqual([a[1] for a in self.sent], ['⚠️ Sync keeps failing on devbox'])
        self.assertEqual(len(self.n.view(now=self.noon + 9 * HOUR)['threads']), 1)

    def offline(self, at, **more):
        return self.n.post({'title': '🔴 devbox is offline (30 min)', 'key': 'machine:devbox', 'level': 'urgent', 'every': DAY,
                            **more}, now=at)

    def back(self, at):
        return self.n.post({'title': '🟢 fixed: devbox is offline (30 min)', 'key': 'machine:devbox:ok', 'every': DAY}, now=at)

    def seen(self, at, alarms=('machine:devbox',)):
        self.n.known = lambda: Known(alarms=set(alarms))
        return [(t['group'], t['over']) for t in self.n.view(now=at)['threads']]

    def test_broken_again_after_a_night_green_goes_out_in_the_morning(self):
        night = self.noon - 9 * HOUR
        self.offline(night)
        self.back(night + HOUR)
        self.offline(night + 3 * HOUR)
        self.assertEqual(self.sent, [])
        self.n.flush(self.noon - 4 * HOUR + 60)
        self.assertEqual([a[0] for a in self.sent], ['urgent'])
        self.assertEqual(self.seen(self.noon), [('needs', '')])

    def test_broken_again_after_a_day_green_rings_when_four_hours_are_up(self):
        nine = self.noon - 3 * HOUR
        self.offline(nine)
        self.back(nine + 1800)
        self.assertEqual(self.seen(nine + 1860, ()), [('earlier', 'fixed')])
        self.offline(nine + HOUR)
        self.assertEqual(self.seen(nine + HOUR + 60), [('needs', '')])
        self.n.flush(nine + 4 * HOUR - 60)
        self.assertEqual(len(self.sent), 1)
        self.assertIsNone(self.n.health(nine + 4 * HOUR - 60))  # waiting its turn is not a dead channel
        self.n.flush(nine + 4 * HOUR + 60)
        self.assertEqual([a[0] for a in self.sent], ['urgent', 'urgent'])

    def test_a_flapping_box_rings_every_four_hours_and_blocks_no_other_alarm(self):
        for minute in range(0, 16 * 60, 5):  # 6:00 to 22:00, 20 min off, 20 min on
            at = self.noon - 6 * HOUR + minute * 60
            if minute % 40 == 0:
                self.offline(at)
            elif minute % 40 == 20:
                self.back(at)
            if minute == 14 * 60:
                self.n.post({'title': '🔴 Signed out of the store', 'key': 'store', 'level': 'urgent'}, now=at)
            self.n.flush(at)
        flaps = [a for a in self.sent if 'silent' in a[1]]
        self.assertTrue(3 <= len(flaps) <= 4, flaps)
        self.assertIn(('urgent', '🔴 Signed out of the store'), [a[:2] for a in self.sent])

    def test_a_trouble_back_and_worse_rings_at_once(self):
        self.n.post({'title': '🔴 Store says no', 'key': 'store'}, now=self.noon - 2 * HOUR)
        self.n.flush(self.noon)
        self.n.post({'title': '🟢 Store works', 'key': 'store:ok'}, now=self.noon + 60)
        self.n.post({'title': '🔴 Store says no', 'key': 'store', 'level': 'urgent'}, now=self.noon + 120)
        self.assertEqual([a[0] for a in self.sent], ['digest', 'urgent'])

    def test_told_twice_an_urgent_trouble_stays_urgent(self):
        self.offline(self.noon - 3 * HOUR)
        again = self.offline(self.noon + 5 * HOUR, every=0)
        self.assertEqual((again['level'], again['state'], len(self.sent)), ('urgent', 'kept', 1))
        self.assertEqual(self.seen(self.noon + 6 * HOUR), [('needs', '')])

    def test_the_same_words_turned_urgent_are_no_repeat(self):
        for level in ('normal', 'urgent', 'urgent'):
            self.n.post({'title': '🔴 Store says no', 'key': 'store', 'level': level}, now=self.noon)
        self.assertEqual([a[0] for a in self.sent], ['urgent'])

    def test_what_is_told_once_stays_as_long_as_it_is_on(self):
        self.n.post({'title': '🙋 Backup needs you', 'key': 'repair:backup'}, now=self.noon - 20 * DAY)
        self.offline(self.noon - 20 * DAY)
        self.assertEqual(self.seen(self.noon), [('needs', ''), ('needs', '')])
        self.assertEqual(self.seen(self.noon, ()), [('needs', '')])

    def test_a_trouble_that_turns_urgent_still_goes_out(self):
        self.n.post({'title': '⚠️ Disks look odd', 'key': 'disks'}, now=self.noon)
        self.n.flush(self.noon + 700)
        self.n.post({'title': '🔴 Disks: one is gone', 'key': 'disks', 'level': 'urgent'}, now=self.noon + 800)
        self.assertEqual([a[0] for a in self.sent], ['digest', 'urgent'])

    def test_a_push_opens_its_entry_and_done_can_be_taken_back(self):
        x = self.n.post({'title': '🔴 devbox is offline (1 h)', 'key': 'machine:devbox', 'level': 'urgent',
                         'body': '👉 reply here: check it'}, now=self.noon)
        self.assertEqual(self.sent[0][1:], ('🔴 devbox has been silent for 1 hour', '', f'/inbox#/n/{x["id"]}'))
        self.assertEqual(self.n.view(now=self.noon)['unread'], 1)
        self.n.read([x['id']])
        self.assertEqual(self.n.view(now=self.noon)['unread'], 0)
        self.n.read([x['id']], back=True)
        self.assertEqual(self.n.view(now=self.noon)['unread'], 1)

    def test_the_hub_reads_its_own_alarms_tasks_cards_and_pull_requests(self):
        with self.n.store.connect() as con:
            con.executescript("CREATE TABLE alarms (key TEXT); CREATE TABLE tasks (id INTEGER, status TEXT, title TEXT, body TEXT"
                              ");"
                              "CREATE TABLE task_comments (task_id INTEGER, text TEXT);"
                              "INSERT INTO task_comments VALUES (7, 'Opened https://github.com/me/shop/pull/3 for it');"
                              "CREATE TABLE questions (task_id INTEGER, status TEXT, answered_at REAL, applied_at REAL);"
                              "INSERT INTO tasks VALUES (7, 'doing', 'Shop', '');"
                              "INSERT INTO questions VALUES (7, 'open', NULL, NULL), (8, 'answered', 50, 60),"
                              "(8, 'answered', 70, NULL);")
            prs = [{'tasks': [7], 'url': 'https://github.com/me/shop/pull/3', 'red': False, 'age_days': 2},
                   {'tasks': [8], 'url': 'https://github.com/me/shop/pull/4', 'red': True, 'age_days': 2}]
            flows = {'workflow': [{'name': 'sync-box', 'title': 'Photo copy', 'area': 'backup', 'check': {'unit': 'sync.timer'}}]}
            known = inbox.look(con, prs, flows)
            self.assertIsNone(known.alarms)  # the watch has not made its first pass
            self.assertEqual((known.noted[7], len(known.prs)), ({'https://github.com/me/shop/pull/3'}, 2))
            self.assertEqual((known.still, known.answer_waits), ({
                'https://github.com/me/shop/pull/3': (2, False), 'https://github.com/me/shop/pull/4': (2, True)}, 70))
            self.assertEqual((known.tasks, known.asked, known.merging), ({7: ('doing', 'Shop')}, {7}, {7, 8}))
            self.assertEqual(known.jobs['sync'], ('Photo copy', '/map#backup/sync-box'))
            con.execute("INSERT INTO alarms VALUES ('_baseline'), ('job:devbox:systemd:sync')")
            self.assertIn('job:devbox:sync', inbox.look(con, None, {}).wrong)


class CauseGoneTest(LiveHub, unittest.TestCase):
    """A real hub on a temporary database: each entry is open while its cause is on and ends by itself after it."""

    def test_each_entry_ends_with_its_cause(self):
        hub, now = self.server.Handler, time.time()
        with hub.store.connect() as con:
            con.execute('CREATE TABLE IF NOT EXISTS alarms (key TEXT)')
        pr = {'url': 'https://github.com/me/shop/pull/1', 'red': False, 'age_days': 9, 'tasks': []}
        loose = SimpleNamespace(error=None, prs=[pr], read_at=now)
        ends = {'devbox': 0.0}
        n = Notify(hub.store)
        n.known = lambda: self.server.inbox_knows(hub.store)
        for title, key in (('⏸️ shop: 19 green PRs open over 1 working day', 'stuck-prs-me/shop'),
                           ('🔑 Claude on devbox is signed out', 'claude-login:devbox'),
                           ('⚠️ Your answers on Decisions wait and no run has started for 20 min', 'dispatch-stuck')):
            n.post({'title': title, 'key': key, 'source': logins.LOGINS}, now=now - 2 * HOUR)
        q = hub.questions.create({'question': 'Ship it?', 'options': ['Yes', 'No'], 'kind': 'decision', 'project': 'shop'})
        hub.questions.answer(q['id'], {'answer': 'Yes'})
        with hub.store.connect() as con:
            con.execute('UPDATE questions SET answered_at = ?', (now - 3 * HOUR,))
        with mock.patch.object(logins, 'BOXES', {'devbox': {}}), mock.patch.object(hub, 'loose', loose, create=True), \
             mock.patch.object(hub, 'logins', logins.Logins(expiry=ends.get), create=True):
            hub.logins.check(now)
            groups = {t['title']: t['group'] for t in n.view(now=now)['threads']}
            self.assertEqual(sorted(groups.values()), ['broken', 'needs', 'needs'], groups)
            self.assertIn('1 pull request in shop waits for your Merge', groups)
            ends['devbox'], loose.prs = now + 30 * DAY, []
            hub.logins.check(now)
            hub.questions.claim(q['id'], 'answer-dispatcher')
            self.assertEqual({t['group'] for t in n.view(now=now)['threads']}, {'earlier'})


if __name__ == '__main__':
    unittest.main()
