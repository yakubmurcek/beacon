"""Every clock time, day and quiet hour the owner meets is on his clock (settings.TIMEZONE), whatever zone the server
runs in. The live server runs on UTC: "signs out 01:23" was really 02:23 on his wall."""
import ast
import glob
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'hub'))
import backups
import find
import labs
import logins
import questions
import registry
import settings
from notify import Notify
from store import Store
from ux import Tally

HUB = os.path.dirname(os.path.abspath(settings.__file__))
HIS = ZoneInfo(settings.TIMEZONE)
# calls that read the process's own zone when they get no more arguments than this: right on a laptop, off on the server
SERVER_CLOCK = {'localtime': 1, 'ctime': 1, 'today': 0, 'now': 0, 'fromtimestamp': 1, 'astimezone': 0, 'combine': 2}


def server_clock(tree):
    """The lines of a module that read the server's own clock."""
    for call in ast.walk(tree):
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr in SERVER_CLOCK:
            owner = ast.unparse(call.func.value)
            theirs = call.func.attr in ('today', 'now') and owner.split('.')[-1] not in ('date', 'datetime')
            if not theirs and len(call.args) <= SERVER_CLOCK[call.func.attr] and not call.keywords:
                yield call.lineno


def his(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=HIS).timestamp()


class OnTheServersClock(unittest.TestCase):
    zone = 'UTC'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patch = mock.patch.dict(os.environ, {'TZ': self.zone})
        patch.start()
        self.addCleanup(time.tzset)  # runs after the variable is back
        self.addCleanup(patch.stop)
        time.tzset()
        self.store = Store(os.path.join(self.tmp.name, 'u.db'))

    def test_a_login_ends_at_his_hour(self):
        sent = []
        with mock.patch.object(logins, 'BOXES', {'devbox': {}}):
            logins.Logins(sent.append, '', expiry=lambda b: his(25, 2, 23)).check(his(23, 12))
        self.assertEqual(sent[0]['title'], '🔑 Claude on devbox signs out Fri 25 Dec 02:23')

    def test_just_after_his_midnight_is_the_new_day(self):
        at = his(24, 0, 30)
        self.assertEqual((backups.day(at), find._day(at), registry.day(at)), ('24 Dec', '24 Dec', '2026-12-24'))
        self.assertIn('12-24 00:30', questions.said_text(1, [{'answered_at': at, 'question': 'q', 'answer': 'a'}]))
        t = Tally()
        t.add('view', 'inbox', None, at, 0, {})
        self.assertEqual(t.pages['inbox']['days'], {'2026-12-24'})

    def test_labs_daily_cap_starts_at_his_midnight(self):
        lab = labs.Labs(self.store)
        with self.store.connect() as con:
            con.executemany('INSERT INTO labs_calls (at) VALUES (?)', [(his(23, 23, 40),), (his(24, 0, 10),)])
        with mock.patch('time.time', return_value=his(24, 0, 30)):
            self.assertEqual(lab.calls_today(), 1)

    def test_quiet_hours_and_the_days_pings_are_his(self):
        sent = []
        n = Notify(self.store, lambda *a: (sent.append(a), (True, 'test', None))[1])
        n.inline = True
        self.assertEqual([n.awake(his(23, h, m)) for h, m in ((7, 59), (8, 0), (21, 59), (22, 0))], [False, True, True, False])
        n.post({'title': '🔴 devbox is offline', 'key': 'machine:devbox', 'level': 'urgent'}, now=his(23, 22, 5))
        n.post({'title': 'Report is in', 'key': 'report'}, now=his(23, 22, 6))
        n.flush(his(24, 7, 55))
        self.assertEqual(sent, [])
        n.flush(his(24, 8, 1))
        self.assertEqual(sent[0][0], 'urgent')
        days = {d['day']: d['notices'] for d in n.view(now=his(24, 0, 30))['days']}
        self.assertEqual((list(days)[-1], days['2026-12-24'], days['2026-12-23']), ('2026-12-24', 0, 2))


class FarWestOfHim(OnTheServersClock):
    zone = 'America/Los_Angeles'


class NoServerClock(unittest.TestCase):
    def test_hub_never_reads_the_processs_own_zone(self):
        found = []
        for path in sorted(glob.glob(os.path.join(HUB, '*.py'))):
            with open(path, encoding='utf-8') as f:
                found += [f'{os.path.basename(path)}:{line}' for line in server_clock(ast.parse(f.read()))]
        self.assertEqual(len(list(server_clock(ast.parse('time.localtime(x)\ndate.today()\ndatetime.fromtimestamp(x)')))), 3)
        self.assertEqual(found, [], 'use settings.local(at): the server runs on UTC')


if __name__ == '__main__':
    unittest.main()
