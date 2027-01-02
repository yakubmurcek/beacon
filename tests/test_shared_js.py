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
console.log(JSON.stringify([id, 'local_' + id, 'snow-game', '12', 'task-42-1700000000', 'task-42 scratch',
  '.scratch'].map(pname)));
process.exit(0);
"""), ['No project', 'No project', 'Snow game', 'Run 12', 'Task 42', 'Task 42 scratch', 'Scratch'])

    def test_a_short_title_keeps_what_the_task_is_about(self):
        self.assertEqual(self.run_js("""
const { shortTitle } = await import('file://' + shared.replace('shared.js', 'names.js'));
const titles = ['Shop: cart works', 'Shop mails replace SMS: urgent ones only', 'Shop map: the map shows', 'Call Eva: 14:00',
  'Shop (mobile): fix menu', 'Shop - till: fix menu', 'Shop 1.1: try it', 'Shop v2: done'];
console.log(JSON.stringify(titles.map((title) => shortTitle({ title, project: 'shop' })))); process.exit(0);"""),
                         ['Cart works', 'Mails replace SMS: urgent ones only', 'The map shows', 'Call Eva: 14:00',
                          'Mobile: fix menu', 'Till: fix menu', 'Try it', 'Done'])

    def test_clean_up_never_offers_to_drop_a_task_planned_ahead(self):
        self.assertEqual(self.run_js("""
const { isStale } = await import('file://' + shared.replace('shared.js', 'tasks-rules.js'));
const day = (n) => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10);
const task = (o) => ({ tags: [], status: 'todo', due: null, updated_at: Date.now() / 1000 - 30 * 86400, ...o });
console.log(JSON.stringify([task({}), task({ due: day(-3) }), task({ due: day(0) }), task({ due: day(20) + 'T09:00' }),
  task({ updated_at: Date.now() / 1000 }), task({ tags: ['parked'] }), task({ tags: ['auto'] })].map(isStale)));
process.exit(0);
"""), [True, True, False, False, False, False, False])

    def markdown(self, *texts):
        return self.run_js(f"""
const {{ markdown }} = await import('file://' + shared);
console.log(JSON.stringify({json.dumps(texts)}.map(markdown))); process.exit(0);""")

    def test_a_numbered_list_goes_on_from_its_number_after_a_bullet(self):
        self.assertEqual(self.markdown('1. one\n- a detail\n2. two'),
                         ['<ol><li>one</li></ol><ul><li>a detail</li></ul><ol start="2"><li>two</li></ol>'])

    def test_links_code_and_bold_do_not_break_each_other(self):
        a = '<a href="https://x.test/a" target="_blank" rel="noopener">'
        self.assertEqual(self.markdown('`https://x.test/a`', '**see https://x.test/a now**', '**https://x.test/a**',
                                       '`**` and `a <b>`', '[the `run` page](https://x.test/a)', '`see [x](https://x.test/a)`'),
                         [f'<p>{a}<code>https://x.test/a</code></a></p>',
                          f'<p><strong>see {a}https://x.test/a</a> now</strong></p>',
                          f'<p><strong>{a}https://x.test/a</a></strong></p>',
                          '<p><code>**</code> and <code>a &lt;b&gt;</code></p>',
                          f'<p>{a}the <code>run</code> page</a></p>',
                          '<p><code>see [x](https://x.test/a)</code></p>'])

    def test_the_top_projects_and_personal_never_share_a_colour(self):
        got = self.run_js("""
window.BEACON.project_colors = { game: 'yellow' };
const { projectColor } = await import('file://' + shared.replace('shared.js', 'names.js'));
const slots = { hub: 4, shop: 2 };  // the hub's slot is yellow, which another project was given by hand
console.log(JSON.stringify(['game', 'hub', 'shop', 'personal'].map((p) => projectColor(p, slots, slots))));
process.exit(0);""")
        self.assertEqual(len(set(got)), 4, got)

    def test_a_slot_lent_for_a_day_moves_nobodys_colour(self):
        lent, held, crowded = self.run_js("""
window.BEACON.project_colors = { game: 'yellow', club: 'violet' };
const { projectColor } = await import('file://' + shared.replace('shared.js', 'names.js'));
const held = { hub: 4, shop: 1 }, lent = { ...held, visitor: 2 };  // Usage lends a free slot to a project of the day
const all = { a: 1, hub: 2, c: 3, shop: 4, e: 5, f: 6, g: 7, h: 8 };
const of = (slots, base) => ['hub', 'shop', 'personal'].map((p) => projectColor(p, slots, base));
console.log(JSON.stringify([of(lent, held), of(held, held), of(all, all)]));
process.exit(0);""")
        self.assertEqual(lent, held)
        self.assertEqual(len(set(crowded)), 3, crowded)  # every slot held: Personal still has its own

    def test_the_capture_line_reads_days_times_and_plain_words(self):
        got = self.run_js("""
const { parseCapture, dueOf } = await import('file://' + shared.replace('shared.js', 'tasks-capture.js'));
const { pragueToday } = await import('file://' + shared);
const say = (t) => { const p = parseCapture(t, [{ project: 'Shop' }], null); return [p.text, dueOf(p), p.project]; };
console.log(JSON.stringify({ today: pragueToday(), tomorrow: pragueToday(1), got: ['Call Eva 14:00',
  'Call Eva tomorrow 9:05 #shop',
  'Fix the constructor', 'Ratio 25:99', 'Party 31.2.2027', 'Trip v nedeli'].map(say) })); process.exit(0);""")
        self.assertEqual(got['got'][:5], [
            ['Call Eva', f"{got['today']}T14:00", None], ['Call Eva', f"{got['tomorrow']}T09:05", 'Shop'],
            ['Fix the constructor', None, None], ['Ratio 25:99', None, None], ['Party 31.2.2027', None, None]])
        self.assertEqual(got['got'][5][0], 'Trip')
        self.assertIsNotNone(got['got'][5][1])

    def test_the_hour_columns_follow_the_clock_on_a_day_it_changes(self):
        got = self.run_js("""
window.BEACON.timezone = 'Europe/Prague';
const { minutesPerHour } = await import('file://' + shared.replace('shared.js', 'usage-hours.js'));
const day = (iso, hours) => { const on = Array(hours * 60).fill(0); on.fill(1, 600, 630);
  return minutesPerHour(on, Date.parse(iso) / 1000).map((m, k) => [k, m]).filter(([, m]) => m); };
console.log(JSON.stringify([day('2026-12-01T23:00Z', 24), day('2026-03-28T23:00Z', 23), day('2026-10-24T22:00Z', 25)]));
process.exit(0);""")
        self.assertEqual(got, [[[10, 30]], [[11, 30]], [[9, 30]]])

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
