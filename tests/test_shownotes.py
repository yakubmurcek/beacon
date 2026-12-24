"""Share view (/notes-only): nothing shows that is not on the list, as it stood at the list's commit."""
import importlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, 'hub'), os.path.join(ROOT, 'tests')]
os.environ['BEACON_CONFIG'] = os.path.join(ROOT, 'config.example.json')

shownotes = importlib.import_module('shownotes')
LiveHub = importlib.import_module('test_tasks').LiveHub

GATES = """---
title: hidden front
description: Acme Bakery secret
---
# Approval gates

An agent waits for a person before it pays, see [[acme-prices|the prices]] and [plan](../plan.md).

- Ask first.
- Acme Bakery wanted this,
  on two lines.
- Mail jan@novak.example or call +420 777 111 222, box 10.1.2.3, http://homebox:8080/x, /home/jan/notes

## Our setup
Our secret setup.
### Deeper
Also ours.

## Sources
https://docs.example.com/gates and [docs](https://docs.example.com)

## Only Acme
Acme Bakery again.
"""


class Notes:
    def make(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.brain = os.path.join(self.tmp.name, 'brain')
        self.list = os.path.join(self.tmp.name, 'show-notes.txt')
        self.write('knowledge/reference/gates.md', GATES)
        self.write('knowledge/reference/salary.md', '# Salary\n\nSalary is private money.\n')
        self.write('knowledge/people.md', '# People\n\nJan Novak.\n')
        self.git('init', '-q')
        self.commit()
        self.show('hide: acme bakery', 'knowledge/reference/gates.md', 'topic: Agents', 'without: Our setup')
        return shownotes.ShowNotes(self.list, self.brain)

    def write(self, rel, text):
        os.makedirs(os.path.dirname(os.path.join(self.brain, rel)), exist_ok=True)
        with open(os.path.join(self.brain, rel), 'w') as f:
            f.write(text)

    def git(self, *args):
        return subprocess.run(['git', '-C', self.brain, '-c', 'user.email=t@t', '-c', 'user.name=t', *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    def commit(self):
        self.git('add', '.')
        self.git('commit', '-qm', 'notes')
        self.sha = self.git('rev-parse', 'HEAD')

    def show(self, *lines):
        with open(self.list, 'w') as f:
            f.write('\n'.join(['# read before adding', f'commit {self.sha}', *lines]) + '\n')
        os.utime(self.list, ns=(1, getattr(self, 'tick', 1)))
        self.tick = getattr(self, 'tick', 1) + 10**9


class ShowNotesTest(Notes, unittest.TestCase):
    def setUp(self):
        self.s = self.make()

    def tearDown(self):
        self.tmp.cleanup()

    def everything(self, *questions):
        return json.dumps([self.s.overview(), *[self.s.note(n['id']) for n in self.s.overview()['notes']],
                           *[self.s.search(q)['items'] for q in questions]])

    def test_only_listed_notes_exist(self):
        self.assertEqual([n['id'] for n in self.s.overview()['notes']], ['gates'])
        self.assertIsNone(self.s.note('salary'))
        self.assertIsNone(self.s.note('../people'))
        self.assertEqual(self.s.search('salary private money')['items'], [])

    def test_hidden_words_sections_and_front_matter_are_gone_everywhere(self):
        text = self.everything('acme bakery setup', 'who pays', 'jan novak').lower()
        for word in ('acme bakery', 'two lines', 'secret', 'our setup', 'deeper', 'also ours', 'only acme'):
            self.assertNotIn(word, text)
        self.assertIn('ask first', text)

    def test_addresses_numbers_and_machines_are_cleaned_and_public_links_stay(self):
        text = self.s.note('gates')['text']
        for word in ('novak', '777', '10.1.2.3', 'homebox', '/home/jan', '../plan.md', '[['):
            self.assertNotIn(word, text)
        self.assertIn('https://docs.example.com/gates', text)
        self.assertIn('the prices', text)

    def test_a_later_edit_does_not_show(self):
        self.write('knowledge/reference/gates.md', '# Approval gates\n\nSomething new and private.\n')
        self.commit()
        self.assertNotIn('Something new', json.dumps(shownotes.ShowNotes(self.list, self.brain).note('gates')))

    def test_a_stray_common_word_is_no_answer(self):
        found = [(4.0, 'gates.md'), (2.8, 'agents.md'), (1.2, 'games.md')]
        self.assertEqual(shownotes.near(found, 16), ['gates.md', 'agents.md'])
        self.assertEqual(shownotes.near([(1.6, 'node.md'), (1.3, 'store.md')], 16), [])  # "phone number of a client"
        self.assertEqual(shownotes.near([], 16), [])

    def test_a_result_has_its_date_and_topic(self):
        hit = self.s.search('When does an agent wait for a person?')['items'][0]
        self.assertEqual((hit['id'], hit['topic']), ('gates', 'Agents'))
        self.assertGreater(hit['changed'], 0)
        self.assertIn('waits for a person', hit['snippet'])

    def test_a_renamed_section_hides_the_whole_note(self):
        self.show('knowledge/reference/gates.md', 'without: Our old setup')
        with self.assertLogs('beacon.shownotes', 'WARNING'):
            self.assertEqual(self.s.overview()['notes'], [])

    def test_a_line_it_cannot_read_shows_nothing(self):
        for bad in ('hidden: acme', 'knowledge/people.md', 'knowledge/reference/../people.md', 'hide:'):
            self.show('knowledge/reference/gates.md', bad)
            with self.assertRaises(ValueError, msg=bad):
                self.s.overview()

    def test_no_list_is_an_empty_page_not_an_error(self):
        os.remove(self.list)
        self.assertEqual(self.s.overview(), {'notes': [], 'words': 0})
        self.assertEqual(self.s.search('gates')['items'], [])

    def test_a_commit_not_here_yet_is_an_error_and_is_tried_again(self):
        good = self.sha
        self.sha = '0' * 40
        self.show('knowledge/reference/gates.md')
        with self.assertRaises(LookupError):
            self.s.overview()
        self.sha = good
        self.show('knowledge/reference/gates.md')
        self.assertEqual(len(self.s.overview()['notes']), 1)

    def test_a_version_number_is_no_address(self):
        self.assertIn('@sentry/cli@2.55.0', shownotes.clean('add @sentry/cli@2.55.0 now', []))


class ShownApiTest(LiveHub, unittest.TestCase):
    """Over HTTP: his login or the token, like the rest of Knowledge, and no way from here to anything else."""

    def setUp(self):
        super().setUp()
        self.notes = Notes()
        self.server.Handler.shown = self.notes.make()

    def tearDown(self):
        self.server.Handler.shown = None
        self.notes.tmp.cleanup()
        super().tearDown()

    def test_only_he_or_the_token_reads_it(self):
        for path in ('/api/shown/overview', '/api/shown/search?q=gate', '/api/shown/note?id=gates'):
            self.assertEqual(self.call(path)[0], 401, path)
            self.assertEqual(self.call(path, headers=self.me())[0], 200, path)

    def test_nothing_else_answers_under_it(self):
        for path in ('thread?id=t-im', 'calls', 'graph', 'notes', 'note?id=salary', 'note?id=../../people', 'note'):
            self.assertEqual(self.call('/api/shown/' + path, headers=self.me())[0], 404, path)

    def test_a_broken_list_says_so_without_its_words(self):
        self.notes.show('hidden: Secret Client')
        code, body = self.call('/api/shown/overview', headers=self.me())
        self.assertEqual(code, 500)
        self.assertNotIn('Secret', body['error'])

    def test_the_page_carries_no_menu_and_no_settings(self):
        """No nav, search-everything box, badge or owner's names: hub.js and /config.js stay off this page."""
        code, page = self.call('/notes-only')
        self.assertEqual(code, 200)
        for word in (b'hub.js', b'config.js', b'class="apps"', b'/decisions', b'knowledge.js', b'/tasks'):
            self.assertNotIn(word, page)
        with open(os.path.join(ROOT, 'web', 'notes-only.js')) as f:
            js = f.read()
        self.assertNotIn('/api/knowledge', js)
        with open(os.path.join(ROOT, 'web', 'brain-parts.js')) as f:
            js += f.read()  # what it draws with
        for word in ('snap', 'localStorage', 'sessionStorage', 'kn.asked'):  # nothing another page kept: no recent questions
            self.assertNotIn(word, js)


if __name__ == '__main__':
    unittest.main()
