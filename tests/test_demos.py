"""Demos (hub/demos.py, web/demos.js): each repo's demos.json is the one source, and no link is called good that isn't."""
import importlib
import json
import subprocess
import unittest
from types import SimpleNamespace
from unittest import mock

from page_in_node import draw
from test_tasks import LiveHub  # puts the hub's folder on the path and points the settings at the example

demos = importlib.import_module('demos')

PNG = b'\x89PNG....'
SHOP = {'id': 'shop', 'name': 'Example Shop', 'trade': 'barber', 'town': 'Brno', 'url': 'https://shop.example.com',
        'shot': 'demos/shop.webp'}


def node(repo, *rows, text=None):
    return {'nameWithOwner': f'me/{repo}', 'defaultBranchRef': {'target': {'oid': 'c' * 40}},
            'file': {'text': text if text is not None else json.dumps({'demos': rows})}}


def hub(*nodes, leads=(), check=lambda _u: True, fetch=lambda *_a, **_k: PNG):
    return demos.Demos(lambda: list(leads), lambda _owner: list(nodes), check, fetch)


class TheList(unittest.TestCase):
    def one(self, row, **more):
        return hub(node('a', row), **more).view()['demos'][0]

    def test_every_repo_with_the_file_adds_its_demos_and_the_rest_add_nothing(self):
        got = hub(node('a', SHOP, {**SHOP, 'id': 'two', 'sample': True}), {'nameWithOwner': 'me/plain', 'file': None},
                  node('b', SHOP)).view()
        self.assertEqual([d['id'] for d in got['demos']], ['me/a/shop', 'me/b/shop', 'me/a/two'])
        self.assertEqual((got['problems'], got['failed']), ([], False))

    def test_a_broken_file_or_entry_is_named_and_hides_only_itself(self):
        got = hub(node('a', text='{'), node('b', SHOP, {'name': 'No id'}, SHOP), node('c', text='[]'),
                  node('d')).view()  # an empty list is a repo without demos yet, nothing wrong
        self.assertEqual([d['id'] for d in got['demos']], ['me/b/shop'])
        self.assertEqual([p.split(',')[0] for p in got['problems']],
                         ['demos.json in me/a is not valid JSON',
                          '2 in demos.json of me/b left out: each needs its own id and a name.',
                          'demos.json in me/c has no "demos" list'])

    def test_shown_is_the_files_day_else_what_outreach_knows(self):
        for row, status, want in ((SHOP, 'drafted', (False, '')), (SHOP, 'sent', (False, '')),
                                  (SHOP, 'replied', (True, '')), (SHOP, 'meeting', (True, '')),
                                  ({**SHOP, 'shown': '2026-12-16'}, 'drafted', (True, '2026-12-16')),
                                  ({**SHOP, 'shown': 'soon'}, '', (False, '')),
                                  ({**SHOP, 'lead': 'Other'}, 'meeting', (False, ''))):
            with self.subTest(row=row, status=status):
                d = self.one(row, leads=[{'name': 'example shop', 'status': status}])
                self.assertEqual((d['shown'], d['shown_on']), want)

    def test_only_a_web_address_is_a_link_and_only_a_public_one_is_checked(self):
        asked = []
        d = self.one({**SHOP, 'url': 'javascript:alert(1)', 'preview': 'http://shop'}, check=asked.append)
        self.assertEqual((d['url'], d['preview'], d['opens'], asked), ('', 'http://shop', None, []))
        self.assertIs(self.one(SHOP, check=lambda _u: False)['opens'], False)

    def test_github_away_keeps_the_last_list_and_says_so(self):
        d = hub(node('a', SHOP))
        d.view()
        for read in (mock.Mock(side_effect=subprocess.CalledProcessError(1, 'gh')), mock.Mock(side_effect=KeyError('data'))):
            d.read, d.cache = read, demos.SWR()
            with self.assertLogs('beacon.demos', 'WARNING'):
                got = d.view()
            self.assertEqual((len(got['demos']), got['failed']), (1, True))

    def test_labs_gets_counts_and_never_a_firms_name_town_or_link(self):
        got = hub(node('a', SHOP, {**SHOP, 'id': 'x', 'name': 'Zoo', 'url': '', 'shown': '2026-12-16'},
                       {**SHOP, 'id': 'y', 'sample': True})).items()
        self.assertEqual([(i['title'], i['tone'], i['sub']) for i in got['items']],
                         [('Made for a firm', 'warn', '2 in all · 1 of 2 shown to the owner · 1 of 2 have a working public link'),
                          ('Samples by trade', 'good', '1 in all · 1 of 1 have a working public link')])
        self.assertEqual(got['count'], 3)
        for private in ('Example Shop', 'Zoo', 'Brno', 'shop.example.com', 'me/a'):
            self.assertNotIn(private, json.dumps(got))

    def test_labs_never_gives_a_count_nobody_made(self):
        d = hub(node('a', SHOP))
        good, d.read = d.read, mock.Mock(side_effect=OSError('down'))
        with self.assertLogs('beacon.demos', 'WARNING'):
            got = d.items()
        self.assertNotIn('count', got)
        self.assertEqual([(i['title'], i['sub']) for i in got['items']],
                         [('GitHub did not answer', 'so how many demos there are is unknown')])
        d.read, d.cache = good, demos.SWR()
        d.items()
        d.read, d.cache = mock.Mock(side_effect=OSError('down')), demos.SWR()
        with self.assertLogs('beacon.demos', 'WARNING'):
            got = d.items()
        self.assertEqual((got['count'], got['items'][0]['sub']), (1, 'the counts are from an earlier read'))

    def test_labs_says_when_a_broken_file_hides_demos(self):
        got = hub(node('a', SHOP), node('secret-firm', text='{')).items()
        self.assertEqual((got['count'], got['items'][0]['title']), (1, 'Some demos are missing here'))
        self.assertNotIn('secret-firm', json.dumps(got))


class GitHub(unittest.TestCase):
    def test_every_page_of_repos_is_read(self):
        def page(name, more):
            return SimpleNamespace(stdout=json.dumps({'data': {'repositoryOwner': {'repositories': {
                'nodes': [{'nameWithOwner': name}, None], 'pageInfo': {'hasNextPage': more, 'endCursor': 'next'}}}}}))
        run = mock.Mock(side_effect=[page('me/a', True), page('me/b', False)])
        self.assertEqual([n['nameWithOwner'] for n in demos.repos('me', run)], ['me/a', 'me/b'])
        self.assertIn('after=next', run.call_args[0][0])
        with self.assertRaises(ValueError):
            demos.repos('me', mock.Mock(return_value=page('me/a', True)))

    def test_a_screenshot_is_read_once_per_commit_and_never_from_outside_its_repo(self):
        fetch = mock.Mock(return_value=PNG)
        d = hub(node('a', SHOP, {**SHOP, 'id': 'up', 'shot': '../x.png'}), fetch=fetch)
        self.assertEqual([d.shot('me/a/shop'), d.shot('me/a/shop')], [('image/png', PNG)] * 2)
        fetch.assert_called_once_with(f"repos/me/a/contents/demos/shop.webp?ref={'c' * 40}", raw=True)
        for key in ('me/a/up', 'me/a/none'):
            with self.assertRaises(LookupError):
                d.shot(key)
        with self.assertRaises(LookupError):  # a page of HTML is no picture
            hub(node('a', SHOP), fetch=lambda *_a, **_k: b'<html>').shot('me/a/shop')


class Routes(LiveHub, unittest.TestCase):
    def test_the_list_and_the_pictures_need_a_login(self):
        p = mock.patch.object(self.server.Handler, 'demos', hub(node('a', SHOP)), create=True)
        p.start()
        self.addCleanup(p.stop)
        for at in ('/api/demos', '/api/demos/shot?id=me%2Fa%2Fshop'):
            self.assertEqual(self.call(at)[0], 401)
        code, got = self.call('/api/demos', headers=self.me())
        self.assertEqual((code, got['demos'][0]['name']), (200, 'Example Shop'))
        self.assertEqual(self.call('/api/demos/shot?id=nope', headers=self.me())[0], 404)


class ThePage(unittest.TestCase):
    def draw(self, js, rows=(SHOP,), **more):
        return draw('demos', {'/api/demos': {**hub(node('a', *rows)).view(), **more}}, js)

    def test_a_link_he_cannot_show_says_so(self):
        rows = (SHOP, {**SHOP, 'id': 'b', 'name': 'B', 'url': ''}, {**SHOP, 'id': 'c', 'name': 'C', 'url': '', 'preview': 'http://c'})
        self.assertEqual(self.draw("say(words('.dm-bad'));", rows),
                         ['No public link yet', 'Not public: opens only on your network'])

    def test_a_search_needs_no_accents_and_a_sample_has_no_owner_to_see_it(self):
        rows = (SHOP, {**SHOP, 'id': 's', 'name': 'Kuchyně Klika', 'trade': 'kitchens', 'sample': True})
        got = self.draw("const all = words('.dm-seen'); const f = view.all('#dm-q')[0]; f.value = 'kuchyne'; f.on.input(); "
                        "say([all, words('h3'), words('h2')]);", rows)
        self.assertEqual(got, [['Not shown yet'], ['Kuchyně Klika'], ['Samples by trade1']])

    def test_github_away_is_never_no_demos_yet(self):
        self.assertEqual(self.draw("say([words('.dm-warn'), words('.empty-text')]);", (), failed=True, at=None, problems=[]),
                         [['GitHub did not answer. The demos show once it does.'], []])
