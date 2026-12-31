"""Machines > Setup: the setup's parts from the registry, each with a state read from its machine, never a guess
(hub/parts.py), the one write a part may make, and the tab as he sees it (web/setup-view.js)."""
import copy
import importlib
import json
import os
import sys
import tempfile
import time
import tomllib
import unittest
from unittest import mock

from page_in_node import draw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('BEACON_CONFIG', os.path.join(ROOT, 'config.example.json'))
sys.path.insert(0, os.path.join(ROOT, 'hub'))

parts = importlib.import_module('parts')
server = importlib.import_module('server')

NOW = 1_800_000_000
H = 3600
REGISTRY = tomllib.loads('''
[prepare]
lap = "get-ready"
[[workflow]]
name = "keys-check"
machine = "box"
jobs = ["keys-check", "gamer:Keys *"]
[[workflow]]
name = "sync"
machine = "box"
check = { type = "systemd", unit = "sync.service" }
[[part]]
id = "keys"
title = "Keys"
group = "Safety"
icon = "key"
gives = "See your keys."
workflows = ["keys-check"]
after = "Send the line it prints"
undo = "rm keys"
[part.add]
lap = "add keys"
[[part]]
id = "sync"
title = "Sync"
group = "Files"
icon = "box"
gives = "The same files everywhere."
workflows = ["sync"]
[[part]]
id = "guard"
title = "Guard"
group = "Safety"
icon = "lock"
gives = "No leaks."
machines = ["lap", "box"]
''')


def box(name='box', online=True, **jobs):
    return {'machine': name, 'online': online, 'seen_at': NOW - 60, 'role': 'home server', 'tailscale': {'os': 'linux'},
            'jobs': [{'name': n.replace('_', '-'), 'status': st, 'why': 'exit 1' if st == 'failed' else None}
                     for n, st in jobs.items()]}


def build(machines=(), used=None):
    rows = parts.build(REGISTRY, list(machines), {'lap': 'laptop'}, used, NOW)
    return {r['machine']: r for r in rows}


def states(row):
    return {p['id']: p['state'] for p in row['parts']}


class State(unittest.TestCase):
    def test_a_part_is_on_failing_or_off_by_its_job(self):
        self.assertEqual(states(build([box(keys_check='ok', sync='failed')])['box']),
                         {'keys': 'on', 'sync': 'failing', 'guard': 'unknown'})
        self.assertEqual(states(build([box(other='ok')])['box']), {'keys': 'off', 'sync': 'off', 'guard': 'unknown'})
        self.assertEqual(states(build([box(keys_check='gone', sync='moved')])['box'])['keys'], 'off')
        why = [p['why'] for p in build([box(sync='failed')])['box']['parts'] if p['id'] == 'sync']
        self.assertEqual(why, ['exit 1'])

    def test_a_job_named_for_another_machine_counts_there(self):
        self.assertEqual(states(build([box('gamer', **{'Keys check': 'ok'})])['gamer']), {'keys': 'on'})

    def test_a_silent_machine_is_unknown_whatever_it_sent_last(self):
        for m in (box(online=False, keys_check='ok'), {'machine': 'box', 'online': True, 'jobs': []}):
            self.assertEqual(set(states(build([m])['box']).values()), {'unknown'})
        self.assertFalse(build()['laptop']['reports'])

    def test_the_command_has_what_a_fresh_machine_needs_in_front(self):
        rows = build([box(keys_check='ok')])
        self.assertEqual(next(iter(rows)), 'laptop', 'a machine with something to add comes first')
        used = build([box(keys_check='ok')], {'lap': {'keys': NOW}})
        self.assertEqual(next(iter(used)), 'laptop', 'and keeps its place once it is on')
        self.assertEqual(rows['laptop']['label'], 'Lap')
        keys, guard = rows['laptop']['parts']
        self.assertEqual((keys['add'], keys['after'], keys['undo']),
                         ('get-ready && add keys', 'Send the line it prints', 'rm keys'))
        self.assertEqual((guard['add'], guard['after']), (None, None))
        self.assertEqual({p['add'] for p in rows['box']['parts']}, {None})

    def test_a_part_that_says_it_was_used_is_on(self):
        def keys(ago, *machines):
            return build(machines, {'lap': {'keys': NOW - ago}})['laptop']['parts'][0]
        self.assertEqual((keys(2 * H)['state'], keys(2 * H)['used_at']), ('on', NOW - 2 * H))
        self.assertEqual(states(build((), {'lap': {'keys': NOW}})['laptop'])['guard'], 'unknown', 'only that part')
        self.assertEqual(keys(40 * 24 * H)['state'], 'unknown', 'too long ago to say')
        failing = build([box(keys_check='failed')], {'box': {'keys': NOW}})['box']
        self.assertEqual(states(failing)['keys'], 'failing', 'a use does not hide a broken job')
        gone = build([box(other='ok')], {'box': {'keys': NOW}})['box']
        self.assertEqual(states(gone)['keys'], 'off', 'nor turn on what the machine says is off')


class Used(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, 'data', 'setup-used.json')
        self.used = parts.Used(self.path)

    def test_it_keeps_machine_part_and_time_only(self):
        self.assertEqual(self.used.read(), {})
        self.used.save(REGISTRY, {'machine': 'lap', 'part': 'keys', 'at': 5, 'note': 'x'}, NOW)
        self.used.save(REGISTRY, {'machine': 'lap', 'part': 'keys'}, NOW + 5)      # straight after: not written again
        self.used.save(REGISTRY, {'machine': 'box', 'part': 'keys'}, NOW + 9)
        with open(self.path, encoding='utf-8') as f:
            self.assertEqual(json.load(f), {'lap': {'keys': NOW}, 'box': {'keys': NOW + 9}})
        self.used.save(REGISTRY, {'machine': 'lap', 'part': 'keys'}, NOW + H)
        self.assertEqual(self.used.read()['lap'], {'keys': NOW + H})

    def test_only_a_part_the_registry_has_there(self):
        for body in ({}, {'machine': 'lap'}, {'machine': 'lap', 'part': 'sync'}, {'machine': 'nope', 'part': 'keys'},
                     {'machine': ['lap'], 'part': {'a': 1}}):
            with self.subTest(body), self.assertRaises(ValueError):
                self.used.save(REGISTRY, body, NOW)
        self.assertFalse(os.path.exists(self.path))

    def test_a_broken_file_is_nothing_known(self):
        os.makedirs(os.path.dirname(self.path))
        for text in ('{', '[]', '{"lap": {"keys": "soon"}, "box": 3}'):
            with open(self.path, 'w', encoding='utf-8') as f:
                f.write(text)
            with self.subTest(text), self.assertLogs('hub.parts') if text == '{' else mock.MagicMock():
                self.assertEqual({k: v for k, v in self.used.read().items() if v}, {})
        self.used.save(REGISTRY, {'machine': 'lap', 'part': 'keys'}, NOW)
        self.assertEqual(self.used.read()['lap'], {'keys': NOW})


class Write(unittest.TestCase):
    """The route: who may write is tests/test_access.py's; here, what it answers."""

    def post(self, body, who='agent'):
        h = mock.Mock(spec=server.Handler)
        h.writer_body.return_value = (who, body) if who else (None, None)
        h.machines.part_used.side_effect = [{'ok': True}] if body.get('part') == 'keys' else ValueError('no such part')
        server.POST_ROUTES['/api/setup/used'][1](h, '/api/setup/used')
        return [c.args for c in h.send_json.call_args_list]

    def test_it_answers_and_refuses(self):
        self.assertEqual(self.post({'machine': 'lap', 'part': 'keys'}), [(200, {'ok': True})])
        self.assertEqual(self.post({'part': 'x'}), [(400, {'error': 'bad request: no such part'})])
        self.assertEqual(self.post({}, who=None), [])


class Tab(unittest.TestCase):
    SEEN = "say([words('.su-box'), words('.su-silent'), words('.su-h'), words('.su-add').length, words('.su-part')]);"

    def draw(self, machines=(), used=None, machine='', js=SEEN):
        rows = parts.build(REGISTRY, list(machines), {'lap': 'laptop'}, used)
        go = f"location.hash = '#/setup{machine}'; const {{ setupView }} = await import(`file://${{web}}/setup-view.js`);\n" \
             f"view.replaceChildren(...setupView(answers.rows, '{machine[1:]}', ''));\n"
        return draw('shared', {'rows': rows}, go + js)

    def test_a_silent_machine_says_nothing_is_known_and_never_off(self):
        tiles, silent, heads, cards, lines = self.draw([box(keys_check='ok')])
        self.assertEqual(tiles[0], 'LapNothing known')
        self.assertEqual(silent, ['Nothing is known about Lap. No reports, so any part below may be on or not.'])
        self.assertEqual((heads, cards), (['Can be added now', "Can't be added alone yet"], 1))
        self.assertEqual(lines, ['GuardNo leaks.'])

    def test_a_used_part_leaves_the_card_and_reads_active(self):
        tiles, silent, heads, cards, lines = self.draw(used={'lap': {'keys': time.time() - 2 * H}}, machine='/laptop')
        self.assertIn('Lap1 on', tiles)
        self.assertEqual(silent, ['Little is known about Lap. No reports, so any other part may be on or not.'])
        self.assertEqual((heads, cards), (['Active', "Can't be added alone yet"], 0))
        self.assertEqual(lines[0], 'KeysSee your keys.Used 2 h agoCopy undo')

    def test_a_reporting_machine_groups_by_state(self):
        _, silent, heads, _, lines = self.draw([box(sync='failed')], machine='/box')
        self.assertEqual((silent, heads), ([], ['Active', "Not on it, can't be added alone yet", 'Not known']))
        self.assertEqual(lines, ['SyncThe same files everywhere.Failing', 'KeysSee your keys.', 'GuardNo leaks.'])

    def test_a_broken_part_is_active_and_failing_never_offered_again(self):
        addable = copy.deepcopy(REGISTRY)
        addable['part'][0]['add']['box'] = 'add keys'
        with mock.patch.dict(REGISTRY, addable):
            _, _, heads, cards, lines = self.draw([box(keys_check='failed')], machine='/box')
        self.assertEqual((heads[0], cards), ('Active', 0))
        self.assertIn('KeysSee your keys.Failing', lines)

    def test_copy_takes_the_whole_command(self):
        got = self.draw(js="const got = [], clipboard = { writeText: async (t) => { got.push(t); } };\n"
                           "globalThis.isSecureContext = true;\n"
                           "Object.defineProperty(globalThis, 'navigator', { value: { clipboard } });\n"
                           "await tap('.su-copy'); say(got);")
        self.assertEqual(got, ['get-ready && add keys'])

    def test_no_parts_list_says_so(self):
        got = draw('shared', {}, "const { setupView } = await import(`file://${web}/setup-view.js`);\n"
                                 "view.replaceChildren(...[setupView([], undefined, '')].flat()); say(view.text);")
        self.assertIn('No setup parts yet', got)


if __name__ == '__main__':
    unittest.main()
