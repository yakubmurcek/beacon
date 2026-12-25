"""The feature map (web/ux-map.json, task 2496): one entry per page part, on a page that exists, in plain words.

That each selector still finds its part on the drawn page is checked by scripts/layout_check.mjs (it needs Chrome).
"""
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KINDS = {'card', 'form', 'list', 'filters', 'control', 'nav', 'view'}


def nav_pages():
    with open(os.path.join(ROOT, 'web', 'nav-pages.js'), encoding='utf-8') as f:
        src = f.read()
    return set(re.findall(r'"id": "([\w-]+)"', src))


class FeatureMap(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, 'web', 'ux-map.json'), encoding='utf-8') as f:
            self.map = json.load(f)
        self.parts = self.map['parts']

    def test_every_part_is_well_formed(self):
        pages = nav_pages() | {'shell'}
        ids = [p['id'] for p in self.parts]
        self.assertEqual(len(ids), len(set(ids)), 'a part id is listed twice')
        for p in self.parts:
            with self.subTest(p['id']):
                self.assertIn(p['page'], pages, 'its page is not in the nav (scripts/nav.py)')
                self.assertTrue(p['id'].startswith(p['page'] + '.'), 'ids are <page>.<part>')
                self.assertRegex(p['id'], r'^[\w-]+\.[a-z0-9-]+$')
                self.assertIn(p['kind'], KINDS)
                self.assertTrue(p['selector'].strip())
                self.assertNotRegex(p['selector'], r':nth-|\.on\b|\.is-', 'a selector on a state or a position breaks')
                self.assertTrue(p['label'] and not re.search(r'[#_{}]|\.js\b', p['label']), 'labels are plain words')

    def test_every_page_has_parts(self):
        mapped = {p['page'] for p in self.parts}
        for page in nav_pages() - {'agenda', 'wall', 'money'}:  # passed-through apps: no ux.js there yet (design note)
            with self.subTest(page):
                self.assertIn(page, mapped, 'a page with no part on the map: its use would count as taps on nothing')


if __name__ == '__main__':
    unittest.main()
