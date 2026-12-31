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

    CITY = (Path(__file__).parent / 'market_city.mjs').read_text(encoding='utf-8')

    def test_the_tabs_the_niches_and_the_map_filter_one_list(self):
        self.assertEqual(self.run_js(self.CITY + """
await open('');
const seen = [[views(), rows()]];
tap('tab:niches'); seen.push([views(), rows(), location.search]);
tap('niche:cafe'); seen.push([views(), rows(), location.search]);
tap('niche:close'); tap('tab:map'); seen.push([views(), rows(), drawn()]);
tap('place:South'); seen.push([rows(), drawn(), location.search]);
tap('tab:firm');
const firm = location.search;
tap('tab:firm'); seen.push([views(), firm === location.search, firm.includes('firm=b')]);
say(seen);
"""), [['firm', 'abc'], ['niches', 'abc', '?tab=niches'], ['niches', 'd', '?niche=cafe&segment=look&tab=niches'],
       ['map', 'abc', 'Map of 3 firms'], ['bc', 'Map of 2 firms', '?district=South&tab=map'], ['firm', True, True]])

    def test_a_city_is_a_link_and_stays_in_every_address(self):
        self.assertEqual(self.run_js(self.CITY + """
await open('?city=small&tab=niches', 'Small');
const links = document.getElementById('view').querySelector('.mk-cities').kids;
tap('niche:roof');
say([calls[0].url, links.map((a) => [a.text, a.attrs.href, a.attrs['aria-current'] || '']), location.search]);
"""), ['http://hub/api/market?city=small', [['Big', '?city=big&tab=niches', ''], ['Small', '?city=small&tab=niches', 'page']],
       '?niche=roof&city=small&tab=niches'])

    def test_a_city_with_nobody_to_write_to_first_opens_on_the_next_best(self):
        self.assertEqual(self.run_js(self.CITY + """
await open('?ai=any', 'Big', { firms: FIRMS.slice(3) });
const chip = at('dim:ai').text.trim(), none = rows();
tap('clear');
say([chip, none, rows(), location.search]);
"""), ['AI-built', '', 'd', '?firm=d'])

    def test_erasing_the_search_gives_back_what_was_picked(self):
        self.assertEqual(self.run_js(self.CITY + """
await open('?tab=niches');
const out = [];
tap('niche:cafe'); await type('e'); out.push(rows()); await type(''); out.push(rows());      // a niche on its next best
tap('niche:close'); out.push(rows());
tap('kind:look'); await type('a'); await type(''); out.push(rows());                         // the kind that was picked
tap('kind:first'); await type('a'); tap('kind:look'); await type(''); out.push(rows());      // and one picked meanwhile
say(out);
"""), ['de', 'd', 'abc', 'd', 'd'])

    def test_taking_a_filter_away_gives_back_the_firms_to_write_to(self):
        self.assertEqual(self.run_js(self.CITY + """
await open('?state=works&segment=all');
const all = rows();
tap('dim:state');
const back = rows();
tap('kind:look'); tap('tab:map'); tap('place:South'); tap('dim:district');         // a kind picked by hand stays
say([all, back, rows(), location.search]);
"""), ['abcdef', 'abc', 'd', '?segment=look&tab=map'])

    def test_on_a_phone_one_tap_closes_the_firm_however_it_was_opened(self):
        self.assertEqual(self.run_js(self.CITY + """
global.matchMedia = () => ({ matches: true, addEventListener() {} });
let steps = 0, backs = 0;
const push = history.pushState;
history.pushState = (...a) => { steps += 1; push(...a); }; history.back = () => { backs += 1; };
const row = (i) => document.getElementById('list').querySelectorAll('.mk-row')[i].on.click({ preventDefault() {} });
const cross = () => document.getElementById('view').all.find((e) => e.attrs['aria-label'] === 'Close');
const close = () => cross().on.click({ preventDefault() {} });
await open('?firm=a');
row(1); const linked = location.search; close();
const shut = [steps, backs, location.search];                                                // came by a link: no step to go back
row(0); row(1); close();
say([linked, shut, [steps, backs]]);                                                         // opened here: one step, one Back
"""), ['?firm=b', [0, 0, ''], [1, 1]])

    def test_two_numbers_are_two_links_and_one_with_a_slash_stays_one(self):
        self.assertEqual(self.run_js("""
const { phones } = await web('market-firm.js');
say(['602/123 456', '602123456/603123456', '+420 1; +420 2; +420 3', null].map((phone) => phones({ phone })));
"""), [['602/123 456'], ['602123456', '603123456'], ['+420 1', '+420 2'], []])

    def test_a_site_nobody_scored_is_never_called_ugly(self):
        self.assertEqual(self.run_js("""
const { reason } = await web('market-firm.js');
const say2 = (looks) => reason({ since: 2012, state: 'works', age: 9, year: 2017, looks });
say([say2({ score: null }), say2(null), say2({ score: 5 })]);
"""), ['In business since 2012, but the website has a footer from 2017.'] * 2
       + ['In business since 2012, but the website looks bad and has a footer from 2017.'])

    def test_forward_to_a_firm_opened_from_another_tab_shows_that_firm(self):
        self.assertEqual(self.run_js(self.CITY + """
let moved = () => {};
global.addEventListener = (k, f) => { if (k === 'popstate') moved = f; };
await open('?tab=map');
location.search = '?firm=b'; moved();
const there = location.search;
location.search = '?tab=map'; moved(); const back = [views(), location.search];
location.search = '?firm=c'; moved();
say([there, back, location.search]);
"""), ['?firm=b', ['map', '?tab=map'], '?firm=c'])

    def test_a_picked_firm_stays_picked_on_the_other_tabs(self):
        self.assertEqual(self.run_js(self.CITY + """
await open('');
tap('tab:map');
const own = location.search;                                                                 // opened by itself: not picked
tap('tab:firm');
document.getElementById('list').querySelectorAll('.mk-row')[1].on.click({ preventDefault() {} });
tap('tab:map'); const there = location.search;
tap('tab:firm'); const back = location.search;
tap('tab:map'); tap('place:North');                       // b is in the South
say([own, there, back, location.search]);
"""), ['?tab=map', '?tab=map&firm=b', '?firm=b', '?district=North&tab=map'])

    def test_another_city_opens_on_the_tab_that_shows(self):
        self.assertEqual(self.run_js(self.CITY + """
await open('?tab=map');
const link = () => document.getElementById('view').querySelector('.mk-cities').kids[1].attrs.href, out = [link()];
tap('tab:niches'); out.push(link()); tap('tab:firm'); out.push(link());
say(out);
"""), ['?city=small&tab=map', '?city=small&tab=niches', '?city=small'])

    def test_a_shortcut_of_the_browser_never_changes_the_firm(self):
        self.assertEqual(self.run_js("""
let key; document.addEventListener = (_k, f) => { key = f; };
const { firmPanel } = await web('market-firm.js');
const steps = [], panel = firmPanel({ onClose() {}, onStep: (by) => steps.push(by), where: () => ({ at: 1, of: 3 }) });
panel.el.hidden = false; panel.el.offsetWidth = 100;
const press = (more) => key({ key: 'ArrowDown', target: {}, preventDefault() {}, ...more });
press({}); press({ metaKey: true }); press({ ctrlKey: true }); press({ altKey: true }); press({ shiftKey: true });
say(steps);
"""), [1])

    def test_money_and_advice_are_not_cut_short(self):
        self.assertEqual(self.run_js("""
const { board, nicheView } = await web('market-niches.js');
const n = { id: 'x', label: 'x', group: 'Services', value_low: 1500, value_high: 2500, good: 0, ok: 0, weak: 0, dead: 0,
  problems: [{ problem: 'P', fix: '1) Add booking, e.g. a calendar; 2) Call', ask: [], sources: [] }] };
const list = Array.from({ length: 5 }, (_, i) => ({ id: 'x' + i, name: 'x', niche: 'x', segment: 'first' }));
const el = board([n], list, 'CZK', { onPick() {}, onFirm() {} });
say([el.querySelectorAll('.mk-card')[0].text.includes('1.5K to 2.5K CZK'),
  nicheView(n, list, 'CZK', { onClose() {}, onFirm() {} }).text.includes('Try: Add booking, e.g. a calendar')]);
"""), [True, True])

    def test_a_niche_with_firms_to_write_to_comes_first(self):
        self.assertEqual(self.run_js("""
const { board } = await web('market-niches.js');
const niche = (id, more) => ({ id, label: id, group: 'Services', ...more });
const firms = (id, segment, n, screens) => Array.from({ length: n },
  (_, i) => ({ id: id + i, name: id, niche: id, segment, screens }));
const list = [...firms('few', 'first', 3), ...firms('many', 'first', 5), ...firms('ranked', 'skip', 2, true),
  ...firms('plain', 'skip', 50)];
const el = board([niche('plain', { rank: 2 }), niche('ranked', { rank: 1 }), niche('few'),
  niche('many', { value_low: 600000, value_high: 1800000 }), niche('empty')], list, 'CZK', { onPick() {}, onFirm() {} });
say([el.querySelectorAll('.mk-card').map((c) => c.text.trim()), el.querySelectorAll('.mk-nb').map((c) => c.dataset.k)]);
"""), [['many 5 leads One client: 600K to 1.8M CZK', 'few 3 leads', 'ranked 2 firms'], ['niche:plain']])

    def test_the_map_draws_what_is_on_it_and_opens_the_crowd_up_with_the_zoom(self):
        self.assertEqual(self.run_js("""
const { crowdApart, onScreen } = await web('market-map.js');
const whole = crowdApart(1, 1, 18000, true), close = crowdApart(20, 1, 18000, true), few = crowdApart(1, 1, 200, true);
say([onScreen([{ x: 0, y: 0 }, { x: 60, y: 10 }, { x: 53, y: 10 }], { k: 2, x: 5, y: 5 }, { w: 100, h: 100 }, 24),
  [whole, close, few > .5, crowdApart(1, 1, 18000, false)]]);
"""), [[[5, 5], [111, 25]], [0, 1, True, 1]])


if __name__ == '__main__':
    unittest.main()
