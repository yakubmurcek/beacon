"""The design system holds: colours live only in web/tokens.css, pages load one stack of sheets, no override layers.

Earlier clean-ups regressed because each one stacked a new skin over the last (brand.css, then cyber.css beating it
with `:not(#x)`). These checks keep the single layer: tokens.css -> app.css -> the page's sheet -> hub.css.
"""
import glob
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, 'web')
COLOUR = re.compile(r'#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(\s*\d')
# tokens.css defines the colours; hub-shell.css carries a copy of the Night ones for the budget and Lighthouse apps
COLOUR_HOMES = {'tokens.css', 'hub-shell.css'}


def sheets():
    for path in sorted(glob.glob(os.path.join(WEB, '*.css'))):
        with open(path, encoding='utf-8') as f:
            yield os.path.basename(path), re.sub(r'/\*.*?\*/', '', f.read(), flags=re.S)


def tokens(text, selector):
    """name -> value for the custom properties in the first block whose selector starts with `selector`."""
    start = text.index(selector)
    block = text[text.index('{', start) + 1:text.index('}', start)]
    return {m.group(1): ' '.join(m.group(2).split()) for m in re.finditer(r'(--[\w-]+):\s*([^;]+);', block)}


class DesignSystem(unittest.TestCase):
    def test_colours_only_in_tokens(self):
        for name, css in sheets():
            if name in COLOUR_HOMES:
                continue
            for line in css.splitlines():
                with self.subTest(sheet=name, line=line.strip()[:80]):
                    self.assertIsNone(COLOUR.search(line), f'{name}: use a token from tokens.css, not a raw colour')

    def test_every_stylesheet_has_balanced_braces(self):
        # one stray '}' silently drops the next rule (2026-11-24: the lead grid fell to one column)
        for path in sorted(glob.glob(os.path.join(WEB, '*.css'))):
            depth = 0
            with open(path, encoding='utf8') as f:
                text = re.sub(r'/\*.*?\*/', '', f.read(), flags=re.S)
            for n, line in enumerate(text.split('\n'), 1):
                for ch in line:
                    depth += {'{': 1, '}': -1}.get(ch, 0)
                    self.assertGreaterEqual(depth, 0, f'{os.path.basename(path)}:{n}: a closing brace too many')
            self.assertEqual(depth, 0, f'{os.path.basename(path)}: an unclosed brace')

    def test_the_build_logs_two_marks_have_two_colours(self):
        """Its legend showed agent time and code changes in one colour: two tokens with the same value (2026-12-23)."""
        css = dict(sheets())
        root = tokens(css['tokens.css'], ':root')
        used = [root[re.search(re.escape(mark) + r' \{[^}]*background: var\((--[\w-]+)\)', css['buildlog.css'])[1]]
                for mark in ('.bar-key', '.dot-key', '.day-bar span', '.day-bar i')]
        self.assertEqual((used[0], used[1]), (used[2], used[3]))  # the legend is the chart
        self.assertNotEqual(used[0], used[1])

    def test_no_override_layers(self):
        for name, css in sheets():
            with self.subTest(sheet=name):
                self.assertNotIn(':not(#x)', css, f'{name}: specificity hacks mean a second skin is fighting the first')
        for gone in ('brand.css', 'cyber.css'):
            self.assertFalse(os.path.exists(os.path.join(WEB, gone)), f'{gone} came back: put the look in tokens.css')

    def test_pages_load_one_stack(self):
        for path in sorted(glob.glob(os.path.join(WEB, '*.html'))):
            with open(path, encoding='utf-8') as f:
                links = re.findall(r'<link rel="stylesheet" href="([^"]+)"', f.read())
            name = os.path.basename(path)
            with self.subTest(page=name):
                self.assertGreaterEqual(len(links), 3, name)
                self.assertEqual(links[:2], ['tokens.css', 'app.css'], f'{name}: tokens.css then app.css come first')
                self.assertEqual(links[-1], 'hub.css', f'{name}: hub.css (the header) comes last')

    def test_a_sub_view_of_tasks_is_as_tall_as_its_rows(self):
        """Clean up's filter chips were 8 px high on a desktop: the board's `flex: 1 1 0` gave the grid no height, and a
        row that scrolls sideways is the one a grid may squeeze."""
        css = dict(sheets())['tasks.css']
        sub = re.search(r'body\.tk-sub #view\.tk-scroll \{([^}]*)\}', css)[1]
        self.assertIn('flex: none', sub)

    def test_shell_copy_matches_tokens(self):
        with open(os.path.join(WEB, 'tokens.css'), encoding='utf-8') as f:
            paper = tokens(re.sub(r'/\*.*?\*/', '', f.read(), flags=re.S), ':root {')
        with open(os.path.join(WEB, 'hub-shell.css'), encoding='utf-8') as f:
            shell = tokens(re.sub(r'/\*.*?\*/', '', f.read(), flags=re.S), '.top, .top .apps {')
        skip = {'--glass', '--sel-fg', '--sel-bg'}  # resolved there: the other apps have no --bg or --text to point at
        for name, value in shell.items():
            if name in skip or name not in paper or 'var(' in paper[name]:
                continue
            with self.subTest(token=name):
                self.assertEqual(value.lower(), paper[name].lower(), f'hub-shell.css {name} drifted from tokens.css')

    def test_backdrop_stays_plain(self):
        # his call 2026-12-23: "more professional": no drifting glows, grid floor or node network behind the pages
        with open(os.path.join(WEB, 'app.css'), encoding='utf-8') as f:
            css = f.read()
        for name in ('cy-drift', 'cy-floor', 'body::before', 'body::after'):
            self.assertNotIn(name, css, f'the moving backdrop came back ({name})')
        with open(os.path.join(WEB, 'hub.js'), encoding='utf-8') as f:
            self.assertNotIn('cyber-bg', f.read(), 'the backdrop node network came back')

    def test_nothing_glows(self):
        # his call 2026-12-23: no glow. A blurred shadow in a colour, or a colour that fades out in a circle, is one;
        # a ring (no blur), the dark shadows of tokens.css and a dark edge that keeps text readable are not
        dark = re.compile(r'var\(--(bg|deep|panel|scrim|img-scrim)\)')
        for name, css in sheets():
            shadows = ', '.join(re.findall(r'(?:box-shadow|text-shadow|drop-shadow)[^;}]*', css))
            colour = r'(?:[^,()]|\((?:[^()]|\([^()]*\))*\))*'
            blurs = re.findall(r'(?<!\d )(?<!px )(?<![\w-])-?\d+(?:px)? -?\d+(?:px)? [1-9]\d*px ' + colour, shadows)
            washes = re.findall(r'radial-gradient\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*,\s*transparent(?: \d+%)?\)', css)
            self.assertEqual([x for x in blurs + washes if not dark.search(x)], [], f'{name} glows')

    def test_one_theme(self):
        # the redesign is Night only: a second theme block or a theme switch would bring back two looks to keep apart
        for name, css in sheets():
            self.assertNotIn('[data-theme', css, f'{name} styles a second theme')
        with open(os.path.join(WEB, 'hub.js'), encoding='utf-8') as f:
            self.assertNotIn('theme-toggle', f.read(), 'the header grew a theme switch again')

    def test_picked_project_colours_reach_pages(self):
        # a colour the owner picks for a project (config project_colors) is what every page draws it in
        import sys
        sys.path.insert(0, ROOT)
        from hub import settings
        colours = settings.browser()['project_colors']
        self.assertTrue(colours, 'config.example.json lost its project_colors example')
        self.assertFalse([k for k in colours if k.startswith('_')], 'notes in project_colors leak to the pages')


if __name__ == '__main__':
    unittest.main()
