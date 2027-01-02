"""The feature map (web/ux-map.json, task 2496): one entry per page part, on a page that exists, in plain words.

That each selector still finds its part on the drawn page is checked by scripts/layout_check.mjs (it needs Chrome). It
can't draw a part that only shows in some state ("when"), so for every part the names in its selector must be ones its
page still gives out: eight of Outreach's were dead for ten days after the 2026-12-21 redesign and nothing said so.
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


def read(name):
    with open(os.path.join(ROOT, 'web', name), encoding='utf-8') as f:
        return f.read()


def page_files():
    """page -> its HTML file (hub/server.py PAGE_FILES); the shell's own parts are looked up on a page with every nav row."""
    with open(os.path.join(ROOT, 'hub', 'server.py'), encoding='utf-8') as f:
        src = f.read()
    table = src[src.index('PAGE_FILES = {'):]
    files = dict(re.findall(r"'/([\w-]+)': '([\w-]+\.html)'", table[:table.index('}')]))
    return {**files, 'shell': files['outreach'], 'research': files['outreach']}


def page_source(html):
    """A page's HTML and every script it can run: its entry, what that imports, and what the shell loads by name."""
    todo = [*re.findall(r'src="/?([\w-]+\.js)', html), *re.findall(r'[\w-]+\.js\b', read('hub.js'))]
    seen = {}
    while todo:
        name = todo.pop()
        if name not in seen and os.path.exists(os.path.join(ROOT, 'web', name)):
            seen[name] = read(name)
            todo += re.findall(r"(?:from|import)\s*\(?\s*'\./([\w-]+\.js)'", seen[name])
    return '\n'.join([html, *seen.values()])


def names_given(source):
    """Every word handed out as a class or an id: class="…", { class: … }, id: …, className = …, el('div', '…')."""
    given = re.findall(r"""(?:\bclass|\bid|className|\bcls)['"]?\s*[:=(,]+\s*([^\n]{0,160})""", source)
    given += re.findall(r"\bel\('[\w-]+', '([^']*)'", source)
    return {w for text in given for w in re.findall(r'[a-zA-Z][\w-]*', text)}


def names_in(selector):
    return re.findall(r'[.#]([a-zA-Z][\w-]*)', re.sub(r'"[^"]*"', '', selector))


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

    def test_every_name_in_a_selector_is_one_its_page_gives_out(self):
        files, names = page_files(), {}
        for p in self.parts:
            html = files[p['page']]
            if html not in names:
                names[html] = names_given(page_source(read(html)))
            with self.subTest(p['id']):
                gone = [n for n in names_in(p['selector']) if n not in names[html]]
                self.assertEqual(gone, [], f"web/ux-map.json {p['selector']}: {html} gives no part this name any more; "
                                           'point the selector at the new one')

    def test_a_renamed_part_is_seen(self):
        given = names_given("h('div', { class: `tile ${on ? 'wide' : ''}`, id: 'list' });"
                            " el('p', 'lc lc-act');\nconst old = 'pcards';")
        self.assertLessEqual({'tile', 'wide', 'list', 'lc-act'}, given)
        self.assertEqual([n for n in names_in('.tile:has(a[href="/x.html"]) .pcards') if n not in given], ['pcards'])

    def test_every_page_has_parts(self):
        mapped = {p['page'] for p in self.parts}
        for page in nav_pages() - {'agenda', 'wall', 'money'}:  # passed-through apps: no ux.js there yet (design note)
            with self.subTest(page):
                self.assertIn(page, mapped, 'a page with no part on the map: its use would count as taps on nothing')


if __name__ == '__main__':
    unittest.main()
