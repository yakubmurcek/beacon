"""web/shared.js in node: what api() shares between two reads, and who may see the data a page kept (snap)."""
import json
import logging
import re
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from test_tasks import LiveHub

WEB = Path(__file__).resolve().parent.parent / 'web'
STUBS = r"""
const [shared, own] = process.argv.slice(1);
const kept = { 'hub.snap.week0': '1', 'hub.snap.moves.tasks': '2', 'hub.snap.tasks': '3' };
const ways = { getItem: (k) => kept[k] ?? null, setItem: (k, v) => { kept[k] = v; }, removeItem: (k) => { delete kept[k]; } };
for (const [k, value] of Object.entries(ways)) Object.defineProperty(kept, k, { value });
global.localStorage = kept;
let reloads = 0;
global.location = { origin: 'http://hub', reload: () => { reloads++; } };
global.window = { BEACON: { timezone: 'UTC' } };
global.document = { documentElement: { dataset: own ? { own: '' } : {} }, querySelector: () => null, getElementById: () => null };
global.addEventListener = () => {}; global.requestAnimationFrame = () => 0; global.MutationObserver = class { observe() {} };
const calls = [];
global.fetch = (url, o) => new Promise((ok) => calls.push((status, data) => ok(new Response(JSON.stringify(data), { status }))));
const { api, snap } = await import('file://' + shared);
"""


class SharedJs(unittest.TestCase):
    def run_js(self, js, own=True):
        args = ['--input-type=module', '-e', STUBS + js, str(WEB / 'shared.js'), 'own' if own else '']
        out = subprocess.run(['node', '--no-warnings', *args],
                             capture_output=True, text=True, check=True).stdout
        return json.loads(out)

    def test_a_session_id_is_no_project_name(self):
        self.assertEqual(self.run_js("""
const { pname } = await import('file://' + shared.replace('shared.js', 'names.js'));
const id = '0abc1234-6e97-5885-b7a8-57252d00bda2';
console.log(JSON.stringify([id, 'local_' + id, 'snow-game', '12'].map(pname)));
process.exit(0);
"""), ['No project', 'No project', 'Snow game', 'Run 12'])

    def test_a_read_from_before_a_write_is_not_shared_after_it(self):
        self.assertEqual(self.run_js("""
const before = [api('/api/x'), api('/api/x')];
const write = api('/api/x/done', {});
const during = api('/api/x');
calls[1](200, {}); await write;
const after = [api('/api/x'), api('/api/x')];
calls[0](200, 'old'); await before[0]; calls[2](200, 'old');
after.push(api('/api/x'));  // the old read's end leaves the new one shared
calls[3](200, 'new');
console.log(JSON.stringify([await Promise.all(before), await during, await Promise.all(after), calls.length]));"""),
                         [['old', 'old'], 'old', ['new', 'new', 'new'], 4])

    def test_without_his_login_kept_private_data_is_gone(self):
        look = "console.log(JSON.stringify(['week0', 'moves.tasks', 'tasks'].map(snap.get).concat(Object.keys(kept).length)));"
        self.assertEqual(self.run_js(look), [1, 2, 3, 3])
        self.assertEqual(self.run_js(look, own=False), [None, None, 3, 1])

    def test_a_refused_read_takes_the_private_page_off_the_screen_once(self):
        self.assertEqual(self.run_js("""
snap.get('week0');
for (const n of [0, 1]) { const r = api('/api/week').catch(() => 0); calls[n](401, {}); await r; }
console.log(JSON.stringify([snap.get('week0'), snap.get('tasks'), reloads]));"""), [None, 3, 1])


class PrivateList(LiveHub, unittest.TestCase):
    def test_every_page_that_keeps_login_only_data_is_on_the_list(self):
        own = re.compile(re.search(r'const OWN = /(.+)/;', (WEB / 'shared.js').read_text())[1])
        handler, found = self.server.Handler, set()
        logging.disable()  # a read that is not refused meets a mock and fails: only the 401s count
        self.addCleanup(logging.disable, logging.NOTSET)
        services = {r[0] for r in [*self.server.GET_ROUTES.values(), *(r for _, r in self.server.GET_PREFIXES)] if r[0]}
        for name in services - {'store', 'tasks', 'questions'}:
            patch = mock.patch.object(handler, name, mock.Mock(), create=True)
            patch.start()
            self.addCleanup(patch.stop)
        for f in WEB.glob('*.js'):
            js = f.read_text()
            keys = re.findall(r"snap\.set\((?:'([\w.-]+)'|KEPT)", js)
            reads = re.findall(r"(?:api|fetch)\([`'](/api/[\w/-]+)[^`']*[`'](?:\)|, \{ cache)", js) if keys else []
            if any(self.call(path)[0] == 401 for path in reads):
                found.add(f.name)
                self.assertEqual([k for k in keys if not own.match(k or 'moves.x')], [], f.name)
        want = ('week', 'events', 'meetings', 'usage-map', 'beacon-map', 'knowledge', 'buildlog', 'moves')
        self.assertLessEqual({f'{w}.js' for w in want}, found)


if __name__ == '__main__':
    unittest.main()
