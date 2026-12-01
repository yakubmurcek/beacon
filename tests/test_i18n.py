"""Czech (web/i18n.js + web/i18n-cs.js): every page can switch, and the word list stays loadable."""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

WEB = pathlib.Path(__file__).resolve().parent.parent / 'web'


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


    @unittest.skipUnless(shutil.which('node'), 'needs node')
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

if __name__ == '__main__':
    unittest.main()
