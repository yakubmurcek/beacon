"""Where the hub's neighbour apps run: found from the machines' own reports, so a moved app needs no settings edit."""
import importlib
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')  # the example settings, never the box's own
sys.path[:0] = [os.path.join(ROOT, 'collector'), os.path.join(ROOT, 'hub')]

host = importlib.import_module('host')
routes = importlib.import_module('routes')

NOW = 1_800_000_000


def report(*units):
    return {'listen': [{'unit': u, 'ports': p, 'tailnet': t} for u, p, t in units]}


class LocateTest(unittest.TestCase):
    def test_follows_the_machine_that_reports_the_unit(self):
        hosts = [('devbox', NOW - 20, report(('budget.service', [3080], [3080]))),
                 ('cloud', NOW - 5, report(('beacon.service', [4829], [4829])))]
        r = routes.locate('budget', hosts, NOW, own='cloud')
        self.assertEqual((r['url'], r['machine'], r['fresh']), ('http://devbox:3080', 'devbox', True))

    def test_the_hubs_own_box_is_reached_over_loopback(self):
        hosts = [('cloud', NOW, report(('hal-power.service', [8095], [])))]
        self.assertEqual(routes.locate('power', hosts, NOW, own='cloud')['url'], 'http://127.0.0.1:8095')

    def test_a_unit_nothing_outside_its_box_reaches_is_no_route(self):
        hosts = [('devbox', NOW, report(('hal-power.service', [8095], [])))]
        self.assertIsNone(routes.locate('power', hosts, NOW, own='cloud'))

    def test_mid_move_the_fresh_report_wins_and_a_hung_box_keeps_its_route(self):
        old = ('devbox', NOW - 3600, report(('budget.service', [3080], [3080])))
        new = ('gamer', NOW, report(('budget.service', [3080], [3080])))
        self.assertEqual(routes.locate('budget', [old, new], NOW, own='cloud')['machine'], 'gamer')
        hung = routes.locate('budget', [old], NOW, own='cloud')
        self.assertEqual((hung['machine'], hung['fresh']), ('devbox', False))

    def test_an_old_collector_without_listen_is_unknown_and_settings_take_over(self):
        hosts = [('devbox', NOW, {'jobs': []})]
        self.assertIsNone(routes.locate('buildlog', hosts, NOW, own='cloud'))
        r = routes.resolve('buildlog', hosts, NOW, own='cloud')
        self.assertEqual((r['url'], r['via']), ('http://devbox:8097', 'settings'))
        self.assertIsNone(routes.resolve('budget', hosts, NOW, own='cloud'), 'no unit report, no url: no guess')

    def test_an_env_override_always_wins(self):
        hosts = [('devbox', NOW, report(('budget.service', [3080], [3080])))]
        with mock.patch.dict(os.environ, {'BUDGET_URL': 'http://localhost:9999'}):
            self.assertEqual(routes.resolve('budget', hosts, NOW, own='cloud')['via'], 'env')

    def test_a_plain_url_setting_still_works(self):
        with mock.patch.dict(routes.APPS, {'budget': 'http://box:3080'}):
            self.assertEqual(routes.resolve('budget', [], NOW)['url'], 'http://box:3080')


class CollectorTest(unittest.TestCase):
    def test_served_units_counts_tailnet_reach(self):
        socks = [('3080', '127.0.0.1', 'budget.service', 'next-server'),
                 ('8097', '100.64.0.7', 'buildlog-shots.service', 'python3'),
                 ('13100', '127.0.0.1', 'nginx.service', 'nginx'),
                 ('5432', '127.0.0.1', None, 'ssh')]
        node = {'3080': '3080', '3100': '13100', '9999': '1'}
        got = {u['unit']: (u['ports'], u['tailnet']) for u in host.served_units(socks, node)}
        self.assertEqual(got, {'budget.service': ([3080], [3080]), 'buildlog-shots.service': ([8097], [8097]),
                               'nginx.service': ([13100], [3100])})

    def test_node_serve_reads_only_the_boxs_own_name(self):
        status = {'Web': {'box.example.ts.net:3080': {'Handlers': {'/': {'Proxy': 'http://127.0.0.1:3080'}}},
                          'box.example.ts.net:443': {'Handlers': {'/': {'Path': '/srv'}}}},
                  'Services': {'svc:x': {'Web': {}}}}
        self.assertEqual(host.node_serve(status), {})  # no TCP block: the port's protocol is unknown, left out
        status['TCP'] = {'3080': {'HTTP': True}, '443': {'HTTPS': True}}
        status['Web']['box.example.ts.net:443'] = {'Handlers': {'/': {'Proxy': 'http://127.0.0.1:8080'}}}
        self.assertEqual(host.node_serve(status), {'3080': '3080'}, 'an https port is not http://box:port')
        self.assertEqual(host.node_serve(None), {})

    def test_a_failed_ss_keeps_the_last_good_list(self):
        good = [{'unit': 'budget.service', 'ports': [3080], 'tailnet': [3080]}]
        cache = {'listen': good, 'listen_at': 0}
        timeout = host.subprocess.TimeoutExpired('ss', 5)
        with (mock.patch.object(host, 'WIN', False), mock.patch.object(host, 'MAC', False),
              mock.patch.object(host.os, 'geteuid', return_value=0, create=True),
              mock.patch.object(host.subprocess, 'run', side_effect=timeout)):
            self.assertEqual(host.listen(cache, NOW), good)
        self.assertEqual(cache['listen_at'], 0, 'retried on the next run')

    def test_a_failed_tailscale_or_empty_ss_keeps_the_last_good_list(self):
        good = [{'unit': 'budget.service', 'ports': [3080], 'tailnet': [3080]}]
        socks = [('3080', '127.0.0.1', 'budget.service', 'node')]
        for found, status in ((socks, None), ([], {})):
            cache = {'listen': good, 'listen_at': 0}
            with (mock.patch.object(host, 'WIN', False), mock.patch.object(host, 'MAC', False),
                  mock.patch.object(host.os, 'geteuid', return_value=0, create=True),
                  mock.patch.object(host, 'sockets', return_value=found),
                  mock.patch.object(host, 'serve_status', return_value=status),
                  mock.patch.object(host.shutil, 'which', return_value='/usr/bin/tailscale')):
                self.assertEqual(host.listen(cache, NOW), good)
            self.assertEqual(cache['listen_at'], 0)

    def test_not_root_is_unknown_not_empty(self):
        with (mock.patch.object(host, 'WIN', False), mock.patch.object(host, 'MAC', False),
              mock.patch.object(host.os, 'geteuid', return_value=1000, create=True)):
            self.assertIsNone(host.listen({}, NOW))


if __name__ == '__main__':
    unittest.main()
