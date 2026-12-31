"""The scripts of /market in node, over a page of a few lines: the list follows the open firm, the letter button is
never another firm's, and a site's faults and the funnel's steps read right."""
import json
import subprocess
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / 'web'
PAGE = (Path(__file__).parent / 'market_page.mjs').read_text(encoding='utf-8')


class MarketJs(unittest.TestCase):
    def run_js(self, js):
        out = subprocess.run(['node', '--no-warnings', '--input-type=module', '-e', PAGE + js, str(WEB)],
                             capture_output=True, text=True, check=False)
        self.assertEqual(out.returncode, 0, out.stderr[-1500:])
        return json.loads(out.stdout)

    def test_a_fault_is_told_once(self):
        self.assertEqual(self.run_js("""
const { faults } = await web('market-parts.js');
say([faults({ state: 'free', lacks: ['only a page on a free builder', 'no clear prices'] }),
  faults({ state: 'works', lacks: ['old technology', 'built with 2000s web technology'] })]);
"""), [['Free address', 'No prices'], ['Old technology']])

    def test_a_funnel_step_nobody_reached_is_not_the_whole_city(self):
        self.assertEqual(self.run_js("""
const { shareOf } = await web('market-charts.js');
const all = { n: 100, label: 'Firms' };
say([shareOf(all), shareOf({ n: 5 }, all), shareOf({ n: 40 }, all), shareOf({ n: 0 }, all), shareOf({}, all)]);
"""), [['Everybody', 'the whole city'], ['1 in 20', 'of “Firms”'], ['1 in 2.5', 'of “Firms”'],
       ['None', 'of “Firms”'], ['None', 'of “Firms”']])

    LIST = """
const { firmList, best } = await web('market-list.js');
const list = firmList({ onOpen() {}, onSort() {}, href: (id) => id, niche: () => null, agent: () => '',
  bar: new El('div'), empty: () => new El('p') });
const firm = (i, more = {}) => ({ id: `f${i}`, name: `Firm ${i}`, segment: 'first', state: 'works', ...more });
const rows = () => list.el.querySelectorAll('.mk-row');
const marked = () => rows().filter((r) => r.classList.contains('on')).map((r) => r.dataset.id);
"""

    def test_the_list_follows_the_open_firm_however_far_the_arrows_go(self):
        self.assertEqual(self.run_js(self.LIST + """
list.show(Array.from({ length: 1000 }, (_, i) => firm(i)), 'best', false);
const drawn = rows().length, lost = [];
let now = list.first(); list.mark(now);
for (let i = 1; i < 700; i++) { now = list.next(1); list.mark(now); if (String(marked()) !== `f${i}`) lost.push(i); }
say([drawn, now, lost, list.where()]);
"""), [40, 'f699', [], {'at': 700, 'of': 1000}])

    def test_what_stands_first(self):
        self.assertEqual(self.run_js(self.LIST + """
const firms = best([firm(1, { segment: 'look' }), firm(2, { looks: 60, speed: 2 }), firm(3, { looks: 10, wants: 'no' }),
  firm(4, { priority: 9, speed: 8 })]);
const order = (sort, n) => { list.show(firms, sort, true); return rows().slice(0, n).map((r) => r.dataset.id).join(' '); };
say([order('best', 4), order('looks', 2), order('speed', 2)]);
"""), ['f4 f2 f1 f3', 'f3 f2', 'f4 f2'])

    def test_the_letter_button_is_never_another_firms(self):
        self.assertEqual(self.run_js("""
const { firmPanel } = await web('market-firm.js');
const panel = firmPanel({ onClose() {}, onStep() {}, where: () => ({ at: 1, of: 3 }) });
const foot = panel.el.querySelector('.mk-d-foot');
const state = () => [foot.hidden, foot.inert, foot.text.includes('Draft the letter')];
const firm = (id) => ({ id, name: id, segment: 'first', state: 'works', letter: true, lacks: [], why_money: [] });
const out = [];
panel.open(firm('a'), null, 'City'); out.push(state());
calls.at(-1).say(200, firm('a')); await later(); out.push(state());
panel.open(firm('b'), null, 'City'); out.push(state());           // still the button of a: it must not answer
calls.at(-1).say(500, { error: 'no' }); await later(); out.push(state());
panel.open(firm('c'), null, 'City'); calls.at(-1).say(200, firm('c')); await later(); out.push(state());
say(out);
"""), [[True, True, False], [False, False, True], [False, True, True], [True, False, False], [False, False, True]])


if __name__ == '__main__':
    unittest.main()
