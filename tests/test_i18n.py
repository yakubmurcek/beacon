"""Czech (web/i18n.js + web/i18n-cs.js): every page can switch, and the word list stays loadable."""
import json
import os
import pathlib
import re
import shutil
import sqlite3
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
os.environ['BEACON_CONFIG'] = str(ROOT / 'config.example.json')  # the example settings, never the box's own
sys.path[:0] = [str(ROOT / 'hub')]
WEB = ROOT / 'web'

import freshness  # noqa: E402
import machines  # noqa: E402
from moves import machine_problem  # noqa: E402


class Czech(unittest.TestCase):
    def test_every_page_loads_the_switch_before_the_body(self):
        for f in WEB.glob('*.html'):
            head = f.read_text().split('<body', 1)[0]
            self.assertIn('localStorage.getItem("hub.lang")', head, f'{f.name}: no Czech loader in the head')

    @unittest.skipUnless(shutil.which('node'), 'needs node')
    def test_word_list_parses_and_placeholders_match(self):
        out = subprocess.run(['node', '-e', 'global.window={};require(process.argv[1]);console.log(JSON.stringify(window.HUB_CS))',
                              str(WEB / 'i18n-cs.js')], capture_output=True, text=True, check=True).stdout
        cs = json.loads(out)
        self.assertGreater(len(cs['exact']), 500)
        for en, tr in cs['patterns'].items():
            names = set(re.findall(r'\{(\w+)\}', en))
            used = set(re.findall(r'\{(\w+)(?:\|[^}]*)?\}', tr))
            self.assertEqual(names, used, f'pattern {en!r}: placeholders differ in Czech')
            for forms in re.findall(r'\{\w+\|([^}]*)\}', tr):
                self.assertEqual(len(forms.split('|')), 3, f'pattern {en!r}: plural needs one|few|many')
            # a plural form writes its number itself: '{n} {n|den|dny|dní}' read 'zbývá 23 23 dní' (2026-12-01)
            twice = set(re.findall(r'\{(\w+)\|', tr)) & set(re.findall(r'\{(\w+)\}', tr))
            self.assertFalse(twice, f'pattern {en!r}: {sorted(twice)} written twice in Czech')

    def test_no_words_in_css(self):
        """A hint written in a stylesheet (content: '...') never reaches the word list, so it stays English."""
        for f in WEB.glob('*.css'):
            for text in re.findall(r'content:\s*[\'"]([^\'"]*)[\'"]', f.read_text()):
                self.assertIsNone(re.search(r'[A-Za-z]{3}', text),
                                  f'{f.name}: content: {text!r} cannot be translated; put it in the page')

    @unittest.skipUnless(shutil.which('node'), 'needs node')
    def test_a_run_of_parts_is_swapped_part_by_part(self):
        """'last seen 3 d ago · key expired 2 d ago': a one-part pattern must not swallow the run ('před před 3 d')."""
        js = ("global.window={};global.document={documentElement:{}};"
              "global.MutationObserver=class{observe(){}};"
              "require(process.argv[1]);require(process.argv[2]);"
              "console.log(JSON.stringify(process.argv.slice(3).map(window.hubT)))")
        said = ['last seen 36 d ago · key expired 35 d ago', 'last seen 2 h ago', 'offline · 13 h',
                'CPU 4% · load 1.2 · 16 cores']
        out = subprocess.run(['node', '-e', js, str(WEB / 'i18n-cs.js'), str(WEB / 'i18n.js'), *said],
                             capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), ['naposledy viděn před 36 d · klíč vypršel před 35 d',
                                           'naposledy viděn před 2 h', 'offline · 13 h', 'CPU 4% · zátěž 1.2 · 16 jader'])

    @unittest.skipUnless(shutil.which('node'), 'needs node')
    def test_has_knows_what_tr_swaps_whole(self):
        """No part known alone, yet a one-part pattern takes the whole run: tr swaps it, so the layout check's has()
        must call it known, or a translated line is reported as English."""
        js = ("global.window={};global.document={documentElement:{}};"
              "global.MutationObserver=class{observe(){}};"
              "require(process.argv[1]);require(process.argv[2]);"
              "console.log(JSON.stringify(process.argv.slice(3).map((s) => [window.hubT(s) !== s, window.hubT.has(s)])))")
        said = ['last ran soon · maybe ago', 'Normal ones never at night, late · later to 7:00', 'foo bar · baz qux']
        out = subprocess.run(['node', '-e', js, str(WEB / 'i18n-cs.js'), str(WEB / 'i18n.js'), *said],
                             capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), [[True, True], [True, True], [False, False]])


    def test_no_pattern_takes_another_patterns_line(self):
        """Each pattern's own line, holes filled, comes out as that pattern alone would say it: a looser pattern earlier
        in the list ('{name}: …') may not take a line meant for another ('The graph is not reachable: {x}')."""
        js = r"""
const load = (dict) => {
  delete require.cache[require.resolve(process.argv[2])];
  global.window = { HUB_CS: dict }; global.document = { documentElement: {} };
  global.MutationObserver = class { observe() {} };
  require(process.argv[2]);
  return window.hubT;
};
global.window = {}; require(process.argv[1]);
const full = window.HUB_CS;
const all = load(full);
const bad = [];
for (const [en, cs] of Object.entries(full.patterns)) {
  const line = en.replace(/\{(n\d?)\}/g, '3').replace(/\{\w+\}/g, 'Qzxw');
  const alone = load({ exact: {}, patterns: { [en]: cs } });
  if (all(line) !== alone(line)) bad.push(`${en} -> ${all(line)} (alone: ${alone(line)})`);
}
console.log(JSON.stringify(bad));
"""
        out = subprocess.run(['node', '-e', js, str(WEB / 'i18n-cs.js'), str(WEB / 'i18n.js')],
                             capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), [])


NOW = 1_800_000_000


class FakeSources:
    """freshness.Sources without git or GitHub: every source moved on 30 h ago."""
    def __init__(self):
        self.failing = {'beacon': NOW - 7200}

    def head(self, repo, now):
        return ('new', NOW - 30 * 3600)

    def file(self, source):
        return ('new', NOW - 30 * 3600)

    def repo_file(self, repo, source, now):
        return ('new', NOW - 30 * 3600)

    def behind(self, source, sha):
        return None


def job(status, **kw):
    return dict({'id': 'systemd:photo-sync', 'name': 'photo-sync', 'kind': 'timer', 'status': status,
                 'bad_since': NOW - 3600, 'own': True}, **kw)


def tailnet(**kw):
    return dict({'online': True, 'last_seen': None, 'os': 'linux', 'ip': '100.64.0.1', 'relay': 'Frankfurt',
                 'direct': False, 'key_expiry': None}, **kw)


def hub_lines():
    """Every line hub/machines.py (and hub/moves.py from its alarms) writes about a machine, made by the hub's own
    functions, so a new English line in one of them fails here until it has its Czech."""
    jobs = [job('failed'), job('failed', kind='schtask', next_run=None), job('overdue'), job('gone'), job('gone', kind='daemon'),
            job('failed', name='Nightly Backup', kind='schtask', next_run=NOW + 3600)]  # a Windows task: spaces in its name
    lines = [machines.problem_text(j) for j in jobs]
    lines += [machines.gone_job('x', {'name': 'x', 'kind': k, 'last_seen': NOW})['why'] for k in ('timer', 'daemon')]
    for reported in (True, False):
        m = {'online': False, 'always_on': True, 'problems': [], 'tailscale': None, 'seen_at': None}
        machines.machine_state(m, [], reported, NOW)
        lines += m['problems']
    gb = 10 ** 9
    disks = machines.plain_disks([{'mount': '/', 'size': 100 * gb, 'free': 4 * gb},
                                  {'mount': 'C:\\', 'size': 200 * gb, 'free': 3 * gb},
                                  {'mount': '/srv/data', 'size': 300 * gb, 'free': 2 * gb}])
    lines += [d['label'] for d in disks] + machines.disk_problems({'disks': disks})
    lines.append(machines.stale_scan({'x': {'last_seen': NOW - 4000}}, NOW))
    lines.append(machines.overdue_why({'state': 'ok', 'next_run': NOW - 9000}, NOW, True))
    lines.append(machines.overdue_why({'state': 'running', 'kind': 'timer', 'started': NOW - 8 * 3600}, NOW, True))
    lines.append(machines.plain_why('last result 0x1'))
    # outdated copies: its collector, checkouts and files behind, a tool behind another box, dead hooks, a blind spot
    box = machines.Machines.__new__(machines.Machines)
    box.sources = FakeSources()
    old = machines.missing_since, freshness.spec
    machines.missing_since = lambda c, now: NOW - 9 * 3600
    freshness.spec = lambda: {'checkouts': [{'name': 'beacon', 'repo': 'r', 'strict': ['devbox']},
                                            {'name': 'notes', 'repo': 'r'}],
                              'files': [{'name': 'telegram-alarm', 'source': 's'}], 'version_lag': {'claude': 0}}
    try:
        notes = {'name': 'notes', 'branch': 'main', 'sha': 'old', 'time': 1, 'dirty': True}
        fresh = {'checkouts': [{'name': 'beacon', 'branch': 'side'}, notes],
                 'files': [{'name': 'telegram-alarm', 'sha256': 'old'}]}
        drift = box._drift('devbox', {'versions': {'collector': 'abc1234 2026-11-30'}, 'fresh': fresh}, NOW)
        drift += freshness.check('devbox', dict(fresh, checkouts=[dict(fresh['checkouts'][1], dirty=False)]), box.sources, NOW)
        boxes = [{'machine': n, 'online': True, 'versions': {'claude': v}} for n, v in (('devbox', '2.1.0'), ('gamer', '2.1.9'))]
        lag = box._lag(boxes, NOW)
    finally:
        machines.missing_since, freshness.spec = old
    con = sqlite3.connect(':memory:')
    con.row_factory = sqlite3.Row
    con.execute('CREATE TABLE endings (machine TEXT, source TEXT, created_at REAL)')
    con.executemany('INSERT INTO endings VALUES (?, ?, ?)', [('devbox', 'backstop', NOW)] * 9)
    drift += [d for ds in lag.values() for d in ds] + list(freshness.deaf_hooks(con, NOW).values())
    lines += [d['text'] for d in drift]
    # what reaches the Next row: the move each alarm becomes
    view = {'machine': 'devbox', 'tailscale': None, 'role': None}
    alarms = [machines.offline_alarm(dict(view, seen_at=NOW - 5 * 3600), NOW)[0],
              machines.offline_alarm(dict(view, seen_at=None, tailscale={'last_seen': NOW - 3 * 3600}), NOW)[0]]
    alarms += [machines.job_alarm('devbox', dict(j, why=None), NOW)[1][0] for j in jobs]
    stale = machines.stale_scan({'x': {'last_seen': NOW - 4000}}, NOW)
    alarms += [t for t, _, _ in machines.online_alarms({'machine': 'devbox', 'always_on': True, 'jobs': [],
                                                         'problems': [stale], 'drift': drift[:1]}, NOW).values()]
    lines += [x for t in alarms for x in machine_problem('k', t)]
    return [x for x in lines if x]


def page_view():
    """A made-up /api/machines with a box in every state the map and the device list draw."""
    ts = tailnet
    stats = {'mem_total': 8e9, 'mem_avail': 2e9, 'temp_c': 51, 'disks': []}
    return [
        {'machine': 'cloud', 'online': True, 'state': 'ok', 'problems': [], 'stats': stats, 'tailscale': ts(direct=True)},
        {'machine': 'devbox', 'online': True, 'state': 'bad', 'problems': ['a', 'b'], 'stats': stats, 'tailscale': ts()},
        {'machine': 'gamer', 'online': True, 'state': 'warn', 'problems': ['a'], 'stats': None, 'tailscale': ts(relay=None)},
        {'machine': 'laptop', 'online': False, 'state': 'asleep', 'problems': [], 'seen_at': NOW - 5 * 3600,
         'tailscale': ts(online=False, last_seen=NOW - 5 * 3600, key_expiry=NOW - 3 * 86400)},
        {'machine': 'pi', 'online': False, 'state': 'offline', 'problems': [], 'tailscale': None},
        {'machine': 'phone', 'online': True, 'state': 'ok', 'problems': [], 'stats': None,
         'tailscale': ts(relay='Nuremberg', key_expiry=NOW + 5 * 86400)},
    ]


NAME_ARG = re.compile(r'(?:\w+\.machine|n\.name|w)')  # the text a page draws for a box or a DNS name


def js_calls(src):
    """Every h(...) / s(...) call in a page's source, as its top-level arguments (strings, templates and nested calls
    kept whole), so an attrs object with `${...}` in it is read to its end."""
    for i in range(len(src) - 1):
        if src[i] in 'hs' and src[i + 1] == '(' and (i == 0 or not (src[i - 1].isalnum() or src[i - 1] in '_.$')):
            args = split_args(src, i + 2)
            if args:
                yield args


def split_args(src, i):
    args, depth, start, quote, tmpl = [], 0, i, None, []
    while i < len(src):
        c = src[i]
        if quote:
            if c == '\\':
                i += 1
            elif c == quote:
                quote = None
            elif quote == '`' and src.startswith('${', i):
                tmpl.append(depth)
                quote, depth, i = None, depth + 1, i + 1
        elif c in '\'"`':
            quote = c
        elif c in '([{':
            depth += 1
        elif c in ')]}':
            if tmpl and c == '}' and depth - 1 == tmpl[-1]:
                tmpl.pop()
                depth, quote = depth - 1, '`'
            elif depth == 0:
                return [*args, src[start:i].strip()]
            else:
                depth -= 1
        elif c == ',' and depth == 0:
            args.append(src[start:i].strip())
            start = i + 1
        i += 1
    return None


class MachinesInCzech(unittest.TestCase):
    """The Machines page in Czech: every line the hub and the page write about a box has its Czech (the stale page
    showed 'Check cloud', 'asleep · 5 h', '1 needs a look', 'relay hel' in English, 2026-12-01)."""

    def said(self):
        js = r"""
import { createRequire } from 'node:module';
const [words, cs, i18n, input] = process.argv.slice(1);
const { machines, lines, now, hub, boxes, prose } = JSON.parse(input);
global.window = { BEACON: { machines: boxes } }; global.document = { documentElement: {} };
global.MutationObserver = class { observe() {} };
const require = createRequire(cs);
require(cs); require(i18n);
const w = await import('file://' + words);
const page = machines.flatMap((m) => [w.detail(m, now), w.routeWords(m, hub), w.seenWords(m.tailscale, now),
  w.keyWords(m.tailscale, now, 30 * 86400), ...w.deviceWords(m, now, 30 * 86400)]).filter(Boolean);
page.push(w.needsWords(1), w.needsWords(3));
const known = (x) => window.hubT.has(x);
console.log(JSON.stringify({ details: machines.map((m) => w.detail(m, now)), prose: prose.map(window.hubT),
  missing: [...new Set([...page, ...lines].filter((x) => !known(x)))] }));
"""
        data = {'machines': page_view(), 'lines': hub_lines(), 'now': NOW, 'hub': 'cloud',
                'boxes': list(json.loads((WEB.parent / 'config.example.json').read_text())['machines']),
                'prose': ['Fix Nightly Backup on devbox', 'Fix the alarm on phones', 'Update the docs on mobile']}
        out = subprocess.run(['node', '--no-warnings', '--input-type=module', '-e', js, str(WEB / 'machines-words.js'),
                              str(WEB / 'i18n-cs.js'), str(WEB / 'i18n.js'), json.dumps(data)],
                             capture_output=True, text=True, check=True).stdout
        return json.loads(out)

    def test_every_machine_line_has_its_czech(self):
        self.assertEqual(self.said()['missing'], [])

    def test_a_job_with_spaces_but_never_a_sentence(self):
        """'Fix Nightly Backup on devbox' (a move from a Windows task) is Czech; 'Fix the alarm on phones', a line an
        agent wrote, stays as written: the box slot takes only the deployment's machines."""
        self.assertEqual(self.said()['prose'], ['Oprav Nightly Backup na devbox', 'Fix the alarm on phones',
                                                'Update the docs on mobile'])

    def test_a_name_is_never_translated(self):
        """A box called like a word ('other') read in Czech ('jiné') on the map (2026-12-01): every element that draws a
        machine's or a name's own text, or carries it as its label, says translate="no", so the word list never swaps
        it; and a pattern's name hole ({m}, {w}) keeps the name as written."""
        calls = list(js_calls((WEB / 'machines.js').read_text(encoding='utf-8')))
        named = [args for args in calls if (len(args) >= 3 and (NAME_ARG.fullmatch(args[-1]) or 'shortName(' in args[-1]))
                 or (len(args) >= 2 and "'aria-label': m.machine" in args[1])]
        self.assertGreaterEqual(len(named), 10)
        for args in named:
            self.assertIn("translate: 'no'", args[1], ', '.join(args)[:160])
        js = r"""
global.window = { BEACON: { machines: ['cloud'] } }; global.document = { documentElement: {} };
global.MutationObserver = class { observe() {} };
require(process.argv[1]); require(process.argv[2]);
console.log(JSON.stringify(['Check other', 'Fix backup on cloud', 'other'].map(window.hubT)));
"""
        out = subprocess.run(['node', '-e', js, str(WEB / 'i18n-cs.js'), str(WEB / 'i18n.js')],
                             capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), ['Zkontroluj other', 'Oprav backup na cloud', 'jiné'])

    def test_the_map_says_a_word_or_a_number_under_a_name(self):
        """'nightly-check keeps fail…' under a box was a problem sentence cut short; the sheet has it whole."""
        details = self.said()['details']
        self.assertIn('2 problems', details)
        self.assertIn('asleep · 5 h', details)
        for d in details:
            self.assertLessEqual(len(d), 16, d)


if __name__ == '__main__':
    unittest.main()
