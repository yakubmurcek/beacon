"""The Workflows page says what a job does in plain words (hub/plainwords.py), never the registry's code.

The owner on a step reading "claude -p --model sonnet": it should never show. The last test reads the box's own
registry when there is one, so a job added with a step no rule names fails here instead of showing code to the owner.
"""
import json
import os
import re
import sys
import tomllib
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'hub'))
import plainwords  # noqa: E402

LOCAL = os.path.expanduser('~/.config/beacon/config.json')
CODE = re.compile(r'`|--\w|\.(py|js|mjs|json|md|sh|toml)\b|https?:|/\w+/|[A-Z]{3,}_|->|→|⇄')


def titles(*parts, machines=()):
    return [(s['phase'], s['t'], s['s']) for s in plainwords.steps(list(parts), machines)]


class Steps(unittest.TestCase):
    def test_a_job_reads_as_what_it_takes_in_and_does(self):
        self.assertEqual(
            titles('fetchers (public JSON/HTML)', '⇄ LLM: claude -p --model x', 'plain-code check: ids', '⇄ notify: Telegram'),
            [('in', 'Fetches from the web', ''), ('do', 'Claude reads and decides', ''), ('do', 'Checks the results', ''),
             ('do', 'Pings you', 'a message on your phone')])

    def test_an_alarm_is_not_a_ping_and_no_llm_is_not_a_step(self):
        self.assertEqual(titles('no LLM', '⇄ notify: telegram-alarm on failure'),
                         [('do', 'Alarms you if it breaks', 'a message on your phone')])

    def test_the_same_step_twice_shows_once_and_keeps_calls_out(self):
        rows = plainwords.steps(['git push', '⇄ GitHub: PRs of the repo', 'restic → S3 store'])
        self.assertEqual([(r['t'], r['ext']) for r in rows], [('Syncs with GitHub', True), ('Backs up off-site', False)])

    def test_a_copy_names_its_machine(self):
        self.assertEqual(titles('zpool status', 'scp from pi', machines=('pi',))[1], ('do', 'Copies files', 'from pi'))
        self.assertEqual(titles('zpool status', '⇄ pi: /srv/files', machines=('pi',))[1], ('do', 'Copies files', 'to pi'))

    def test_a_step_no_rule_knows_shows_without_its_code(self):
        self.assertFalse(plainwords.known('Counts pears --deep in ~/pears/box.json'))
        self.assertEqual(plainwords.step('Counts pears --deep in ~/pears/box.json (SECRET_KEY)')['t'], 'Counts pears in')
        self.assertEqual(plainwords.step('~/x/run.py --all')['t'], 'Does its own step')


class Gives(unittest.TestCase):
    def test_the_most_useful_two_first(self):
        self.assertEqual(plainwords.gives('journal; Telegram, http://beacon/tasks'), ['Tasks in Beacon', 'A ping on your phone'])
        self.assertEqual(plainwords.gives('ads-live.json -> Beacon list'), ['Closed ads marked in Leads'])
        self.assertEqual(plainwords.gives('~/logs/x.log'), ['A log on the machine'])
        self.assertEqual(plainwords.gives('—'), [])

    def test_a_site_is_named_and_a_port_is_not(self):
        self.assertEqual(plainwords.gives('https://my-shop.example.com'), ['The My Shop site'])
        self.assertEqual(plainwords.gives('http://box:8097'), ['A page on your network'])


class You(unittest.TestCase):
    def test_the_page_talks_to_the_owner(self):
        self.assertEqual(plainwords.you('Agents search his chats when he asks (task 12).'),
                         'Agents search your chats when you ask.')
        self.assertEqual(plainwords.you('Your first system (2026-01-02).'), 'Your first system.')
        self.assertEqual(plainwords.you('Sam, 2026-01-02: run it all.'), 'Run it all.')


class OwnRegistry(unittest.TestCase):
    def test_every_step_in_this_boxes_registry_has_plain_words(self):
        try:
            with open(LOCAL, encoding='utf-8') as f:
                path = os.path.expanduser((json.load(f).get('workflows') or {}).get('registry') or '')
            with open(path, 'rb') as f:
                jobs = tomllib.load(f).get('workflow') or []
        except OSError:
            self.skipTest('no workflow registry on this box')
        parts = {(w.get('name'), p) for w in jobs for p in w.get('parts') or []}
        self.assertEqual(sorted(f'{n}: {p}' for n, p in parts if not plainwords.known(p)), [],
                         'a step without plain words: add a rule to STEPS in hub/plainwords.py')
        shown = [t for w in jobs for s in plainwords.steps(w.get('parts') or []) for t in (s['t'], s['s'])]
        shown += [g for w in jobs for g in plainwords.gives(w.get('outputs'))]
        self.assertEqual([t for t in shown if CODE.search(t)], [], 'code on the Workflows page')


if __name__ == '__main__':
    unittest.main()
