"""Making the merge gate's GitHub App (client/gatekey_setup.py), with a stand-in for GitHub."""
import html
import importlib
import json
import os
import re
import stat
import sys
import tempfile
import threading
import unittest
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'client'))
setup_mod = importlib.import_module('gatekey_setup')
MADE = {'id': 42, 'html_url': 'https://github.com/apps/o-merge-gate', 'pem': 'the key'}


class Setup(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.key = os.path.join(folder.name, 'new', 'gate.pem')
        self.setup = setup_mod.Setup(self.key, 'http://box:8799/', 'o/app')
        self.github = mock.Mock(return_value=MADE)
        patch = mock.patch.object(setup_mod.gatekey, 'call', self.github)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_form_asks_github_for_checks_and_nothing_else(self):
        text = self.setup.answer('/')
        manifest = json.loads(html.unescape(re.search(r'name="manifest" value="([^"]+)"', text)[1]))
        self.assertEqual((manifest['default_permissions'], manifest['public'], manifest['hook_attributes']['active'],
                          manifest['redirect_url']), ({'checks': 'write'}, False, False, 'http://box:8799/made'))
        self.assertIn(f'apps/new?state={self.setup.state}"', text)

    def test_the_code_becomes_a_key_only_its_user_reads(self):
        text = self.setup.answer(f'/made?code=abc&state={self.setup.state}')
        self.assertIn('https://github.com/apps/o-merge-gate/installations/new', text)
        self.assertNotIn('the key', text)
        with open(self.key) as f:
            self.assertEqual(f.read(), 'the key')
        self.assertEqual(stat.S_IMODE(os.stat(self.key).st_mode), 0o600)
        self.assertEqual(self.github.call_args[0], ('POST', '/app-manifests/abc/conversions', ''))
        self.assertIn('Install it', self.setup.answer('/'))  # asked again: no second app

    def test_a_stranger_or_a_bad_code_gets_nothing(self):
        for query in ('code=abc&state=guess', 'code=abc', f'code=../x&state={self.setup.state}'):
            self.assertIn('Not from this setup', self.setup.answer(f'/made?{query}'))
        self.github.assert_not_called()

    def test_a_refusal_leaves_no_file_and_an_old_key_is_never_replaced(self):
        back = f'/made?code=abc&state={self.setup.state}'
        self.github.side_effect = setup_mod.gatekey.KeyProblem('GitHub answered 404')
        self.assertIn('answered 404', self.setup.answer(back))
        self.assertFalse(os.path.exists(self.key))
        with open(self.key, 'w') as f:
            f.write('old')
        self.assertIn('FileExistsError', self.setup.answer(back))
        with open(self.key) as f:
            self.assertEqual(f.read(), 'old')

    def test_it_serves_the_page_and_stops_once_the_app_is_made(self):
        server = setup_mod.http.server.HTTPServer(('127.0.0.1', 0), setup_mod.handler(self.setup))
        self.addCleanup(server.server_close)
        for path in ('/', f'/made?code=abc&state={self.setup.state}'):
            one = threading.Thread(target=server.handle_request)
            one.start()
            with urllib.request.urlopen(f'http://127.0.0.1:{server.server_port}{path}', timeout=10) as r:
                self.assertEqual((r.status, r.headers['Cache-Control']), (200, 'no-store'))
            one.join()
        made = mock.Mock(number=42, keyfile=self.key + '.none')
        with mock.patch('builtins.print') as said, mock.patch.object(setup_mod, 'Setup', return_value=made):
            self.assertEqual(setup_mod.main(['k', 'http://box:18799', '127.0.0.1', 'o/app']), 0)
            self.assertIn('app 42', said.call_args[0][0])
            made.number = 0
            self.assertEqual(setup_mod.main(['k', 'http://box:18799', '127.0.0.1', 'o/app', '0']), 1)
            made.keyfile = self.key
            self.assertEqual(setup_mod.main(['k', 'http://box:18799', '127.0.0.1', 'o/app']), 1)
            self.assertEqual(setup_mod.main(['k']), 2)


if __name__ == '__main__':
    unittest.main()
