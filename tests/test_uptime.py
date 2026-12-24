import os

os.environ['BEACON_CONFIG'] = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.example.json')
import json
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'hub'))
import uptime

LOG = {'uptime': {'7d': 98.0, '30d': 99.0}, 'uptime_unplanned': {'7d': 100.0, '30d': 99.6}, 'down_now': False,
       'probed_since': '2026-12-14',
       'outages': [{'start': 1797000000 + i * 1000, 'end': 1797000600 + i * 1000, 'minutes': 10, 'kind': 'planned',
                    'note': ''} for i in range(7)]}


def printing(d):
    return [sys.executable, '-c', 'print(' + repr(json.dumps(d)) + ')']


class UptimeTest(unittest.TestCase):
    def test_reads_the_log_newest_outages_first_and_trimmed(self):
        u = uptime.read(printing(LOG))
        self.assertEqual(u['uptime']['7d'], 98.0)
        self.assertEqual(len(u['outages']), uptime.SHOWN)
        self.assertEqual(u['outages'][0]['start'], 1797006000)  # newest first
        self.assertEqual(u['outages_30d'], 7)

    def test_a_failing_command_is_a_line_not_a_crash(self):
        self.assertEqual(uptime.read([sys.executable, '-c', 'raise SystemExit(1)']), {'error': 'outage log unreadable'})

    def test_only_machines_with_a_command_get_a_line_and_the_page_never_waits(self):
        calls = []
        u = uptime.Uptime(run=lambda cmd: calls.append(cmd) or {'ok': True})
        with mock.patch.dict('uptime.CONFIG', {'uptime_commands': {'devbox': ['x'], '_about': 'text'}}):
            self.assertIsNone(u.get('cloud'))
            self.assertEqual(u.get('devbox', wait=True), {'ok': True})
            self.assertEqual(u.get('devbox'), {'ok': True})  # fresh: answered from the last read
        self.assertEqual(calls, [['x']])


if __name__ == '__main__':
    unittest.main()
