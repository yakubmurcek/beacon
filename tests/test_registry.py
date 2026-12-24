"""The project registry (hub/registry.py): clones fold into one project, the machine rules, the words that tell
projects apart, what counts as an active project, and the lines a routing model reads."""
import http.server
import importlib
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')  # the example settings, never the box's own
sys.path.insert(0, os.path.join(ROOT, 'hub'))
registry = importlib.import_module('registry')
settings = importlib.import_module('settings')

CFG = settings.CONFIG['registry']
RULES = CFG['machine_rules']
GAME = {'gamer': 1}


def repo(name, remote=None, kinds=(), about=None):
    return {'name': name, 'remote': remote, 'kinds': list(kinds), 'about': about}


class Rules(unittest.TestCase):
    def test_clones_fold_into_the_repo_they_copy(self):
        folded = registry.fold_repos([repo('snow-game', 'https://github.com/x/snow-game.git'),
                                      repo('snow-game-shop', 'git@github.com:x/snow-game'),
                                      repo('notes')])
        self.assertEqual(folded, {'snow-game': 'snow-game', 'snow-game-shop': 'snow-game', 'notes': 'notes'})

    def test_every_form_of_a_remote_is_one_repo(self):
        for url in ('https://github.com/x/Snow.git', 'git@github.com:x/snow', 'ssh://git@github.com/x/snow.git',
                    'https://token@github.com/x/snow', 'github.com/x/snow/'):
            self.assertEqual(registry.remote_key(url), 'github.com/x/snow', url)

    def test_a_kind_rule_beats_where_sessions_ran(self):
        self.assertEqual(registry.pick_machine({'unreal'}, {'devbox': 9}, True, RULES, 'devbox')[0], 'gamer')
        self.assertEqual(registry.pick_machine({'ios'}, {}, False, RULES, 'devbox')[0], 'laptop')

    def test_a_repo_on_the_default_machine_runs_there(self):
        self.assertEqual(registry.pick_machine(set(), {'laptop': 50}, True, RULES, 'devbox')[0], 'devbox')

    def test_elsewhere_it_goes_where_most_sessions_ran(self):
        self.assertEqual(registry.pick_machine(set(), {'laptop': 8, 'gamer': 2}, False, RULES, 'devbox')[0], 'laptop')
        self.assertEqual(registry.pick_machine(set(), {'laptop': 5, 'gamer': 5}, False, RULES, 'devbox')[0], 'devbox')

    def test_words_tell_projects_apart_and_fold_czech(self):
        words = registry.top_words({'snow': ['Sníh na střeše, sníh všude', 'snow lobby sníh'],
                                    'site': ['web pro kavárnu', 'web menu kavárna']})
        self.assertIn('snih', words['snow'])
        self.assertTrue({'kavarnu', 'kavarna'} & set(words['site']))
        self.assertNotIn('web', words['snow'])

    def test_pseudo_folders_and_work_copies_are_no_projects(self):
        for name in ('(home)', 'scratch', '.wt-x', 'task-12-99', '1234', '0f3a9b2c-1111-2222-3333-444455556666'):
            self.assertFalse(registry.is_project(name), name)
        self.assertTrue(registry.is_project('snow-game'))


class Build(unittest.TestCase):
    def setUp(self):
        repos = {'devbox': [repo('snow-game', 'github.com/x/snow-game', about='A snow game'),
                            repo('snow-game-shop', 'github.com/x/snow-game')],
                 'gamer': [repo('racer', 'github.com/x/racer', kinds=['unreal'])]}
        usage = {'snow-game-fix': {'hosts': {'devbox': 30}, 'last': '2026-01-10', 'firsts': ['fix the snow lobby'],
                                   'in_projects': True},
                 'phone-app': {'hosts': {'laptop': 40}, 'last': '2026-01-12', 'firsts': ['paywall on the app'],
                               'in_projects': True},
                 'Downloads': {'hosts': {'laptop': 90}, 'last': '2026-01-12', 'firsts': ['x'], 'in_projects': False},
                 'old-thing': {'hosts': {'devbox': 3}, 'last': '2025-06-01', 'firsts': [], 'in_projects': True}}
        tasks = [{'project': 'racer', 'status': 'todo', 'title': 'Racer: drift handling', 'updated': '2026-01-11'}]
        known = {'names': {'snow-game': 'Snow Game'}, 'about': {'snow-game': {'what': 'a winter game'}}}
        self.reg = registry.build(repos, usage, tasks, CFG, known, '2026-01-15')
        self.by = {p['name']: p for p in self.reg['projects']}

    def test_one_entry_per_project(self):
        self.assertEqual(sorted(self.by), ['old-thing', 'phone-app', 'racer', 'snow-game'])
        self.assertEqual(self.by['snow-game']['folders'], {'devbox': ['snow-game', 'snow-game-shop']})
        self.assertEqual(self.by['snow-game']['hosts'], {'devbox': 30})  # the work copy's sessions count here

    def test_machine_aliases_and_what(self):
        self.assertEqual(self.by['racer']['machine'], 'gamer')
        self.assertEqual(self.by['phone-app']['machine'], 'laptop')
        self.assertEqual(self.by['snow-game']['machine'], 'devbox')
        self.assertIn('snow game', self.by['snow-game']['aliases'])
        self.assertEqual(self.by['snow-game']['what'], 'a winter game')

    def test_active_means_open_tasks_or_recent_work(self):
        self.assertTrue(self.by['racer']['active'])
        self.assertTrue(self.by['phone-app']['active'])
        self.assertFalse(self.by['old-thing']['active'])

    def test_settings_add_words_and_can_pin_a_machine(self):
        cfg = dict(CFG, extra={'snow-game': {'words': ['Sníh'], 'aliases': ['the snow one'], 'machine': 'gamer'}})
        reg = registry.build({'devbox': [repo('snow-game')]}, {}, [], cfg, {}, '2026-01-15')
        p = reg['projects'][0]
        self.assertEqual((p['machine'], p['machine_why']), ('gamer', 'settings'))
        self.assertIn('snih', p['words'])
        self.assertIn('the snow one', p['aliases'])

    def test_prompt_lists_only_active_projects(self):
        text = registry.prompt_text(self.reg)
        self.assertIn('racer [gamer]', text)
        self.assertNotIn('old-thing', text)


class Listing(unittest.TestCase):
    def test_parse_reads_the_listing_lines(self):
        rows = registry._parse('snow\tgit@github.com:x/snow.git\tunreal godot\tA game\r\nnotes\t\t\t\n')
        self.assertEqual(rows[0], {'name': 'snow', 'remote': 'git@github.com:x/snow.git', 'kinds': ['unreal', 'godot'],
                                   'about': 'A game'})
        self.assertEqual(rows[1]['remote'], None)


class Gather(unittest.TestCase):
    def test_until_leaves_the_day_itself_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, 'c.db')
            con = sqlite3.connect(db)
            con.execute('CREATE TABLE items (thread_id, ts, text, meta_json, source, kind, sender)')
            con.executemany("INSERT INTO items VALUES (?, ?, 'fix the lobby', ?, ?, 'session', 'user')", [
                (d, f'2026-01-{d}T10:00:00', '{"cwd": "/x/projects/snow", "host": "devbox"}', registry.SOURCE)
                for d in ('14', '15')])
            con.commit()
            con.close()
            with mock.patch.object(registry.settings, 'corpus_db', return_value=db), \
                    mock.patch.object(registry, 'hub_tasks', return_value=[]):
                reg = registry.gather({}, '2026-01-15')
        self.assertIn('1 messages', reg['sources']['sessions'])

    def test_a_hub_that_gives_no_tasks_is_not_a_hub_without_tasks(self):
        class Hub(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'{"error": "restarting"}'
                self.send_response(503)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(('127.0.0.1', 0), Hub)
        self.addCleanup(srv.server_close)
        threading.Thread(target=srv.handle_request, daemon=True).start()
        with self.assertRaisesRegex(OSError, '503'):
            registry.hub_tasks(f'http://127.0.0.1:{srv.server_port}')


class Output(unittest.TestCase):
    def test_out_names_a_file_beside_the_live_registry_and_nothing_outside(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = os.path.realpath(tmp)
            cfg = {'path': os.path.join(d, 'registry.json')}
            self.assertEqual(registry.out_path(cfg, None), os.path.join(d, 'registry.json'))
            self.assertEqual(registry.out_path(cfg, 'test-set.json'), os.path.join(d, 'test-set.json'))
            for bad in ('../x.json', '/etc/x.json', '.', f'{d}-other/x.json'):
                self.assertEqual(registry.out_path(cfg, bad), '', bad)


if __name__ == '__main__':
    unittest.main()
