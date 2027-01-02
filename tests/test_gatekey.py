"""The merge gate's own key (client/gatekey.py) and what the gate does with it: nothing here reaches GitHub."""
import base64
import importlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'client'))
sys.path.insert(0, os.path.join(ROOT, 'hub'))
agentrun, gatekey, settings = (importlib.import_module(name) for name in ('agentrun', 'gatekey', 'settings'))


class Key(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.pem = os.path.join(folder.name, 'gate.pem')
        subprocess.run(['openssl', 'genrsa', '-out', self.pem, '2048'], check=True, capture_output=True)
        self.calls = []
        for patch in (mock.patch.dict(settings.CONFIG['agent'], {'gate_app': {'id': 42, 'key': self.pem}}),
                      mock.patch.object(gatekey, 'call', self.answer)):
            patch.start()
            self.addCleanup(patch.stop)

    def answer(self, method, path, login, body=None):
        self.calls.append((method, path, login, body))
        return {'id': 7, 'token': 'short', 'check_suites': [{'head_sha': 'f' * 40}]}

    def test_the_example_settings_have_no_key_and_lock_nothing(self):
        with mock.patch.dict(settings.CONFIG['agent'], {'gate_app': {'id': 0, 'key': '~/x.pem'}}):
            self.assertFalse(gatekey.configured())
            self.assertIn('no agent.gate_app', gatekey.open_lock('o/app', 'a' * 40))

    def test_its_login_is_signed_by_the_key(self):
        head, body, sign = gatekey.app_jwt().split('.')
        def pad(s):
            return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))
        self.assertEqual(json.loads(pad(body))['iss'], '42')
        with tempfile.NamedTemporaryFile() as sig, tempfile.NamedTemporaryFile() as pub:
            sig.write(pad(sign))
            sig.flush()
            subprocess.run(['openssl', 'rsa', '-in', self.pem, '-pubout', '-out', pub.name], check=True, capture_output=True)
            subprocess.run(['openssl', 'dgst', '-sha256', '-verify', pub.name, '-signature', sig.name],
                           input=f'{head}.{body}'.encode(), check=True, capture_output=True)

    def test_opening_asks_for_checks_on_one_repo_and_passes_one_commit(self):
        self.assertEqual(gatekey.open_lock('o/app', 'a' * 40), '')
        asked, sent = self.calls[1][3], self.calls[2]
        self.assertEqual(asked, {'repositories': ['app'], 'permissions': {'checks': 'write'}})
        self.assertEqual((sent[1], sent[2], sent[3]['name'], sent[3]['head_sha'], sent[3]['conclusion']),
                         ('/repos/o/app/check-runs', 'short', 'merge gate', 'a' * 40, 'success'))

    def test_shutting_leaves_it_waiting_never_failed(self):
        self.assertEqual(gatekey.shut_lock('o/app', 'a' * 40), '')
        self.assertEqual((self.calls[2][3]['status'], self.calls[2][3].get('conclusion')), ('queued', None))

    def test_a_key_that_cannot_be_read_is_words_not_a_crash(self):
        os.remove(self.pem)
        self.assertIn('private key could not be read', gatekey.open_lock('o/app', 'a' * 40))

    def test_the_setup_test_reports_on_main(self):
        with mock.patch('builtins.print'):
            self.assertEqual(gatekey.main(['test', 'o/app']), 0)
        self.assertEqual(self.calls[-1][3]['head_sha'], 'f' * 40)

    def test_the_gates_own_check_never_holds_its_review(self):
        rollup = [{'name': 'ci', 'status': 'COMPLETED', 'conclusion': 'SUCCESS'}, {'name': 'merge gate', 'status': 'QUEUED'}]
        out = subprocess.CompletedProcess([], 0, json.dumps({'statusCheckRollup': rollup}), '')
        with mock.patch.object(agentrun, 'ask', lambda *a, **k: out):
            self.assertEqual(agentrun.checks('https://github.com/o/app/pull/1', 'gh', {})[0], 'green')


if __name__ == '__main__':
    unittest.main()
