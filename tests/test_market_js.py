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
const list = firmList({ onOpen() {}, onSort() {}, href: (id) => id, niche: () => null, agent: () => '', refused: () => false,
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

    def test_a_number_is_a_link_only_when_the_hub_gives_one(self):
        self.assertEqual(self.run_js("""
const { callLine } = await web('market-firm.js');
const line = (call, url) => { const el = callLine({ call, phones: [{ text: '601 000 001', url }] });
  return [el.text.includes('601 000 001'), el.all.filter((e) => String(e.attrs.href).startsWith('tel:')).length,
    el.text.includes(call?.word || 'Can\\u2019t check')]; };
say([line({ state: 'check', word: 'Check first', from: 'Google Maps' }, 'tel:601000001'),
  line({ state: 'no', word: "Don't call", said: 'no', note: 'never', at: 1 }, ''), line(null, ''), callLine({ phones: [] })]);
"""), [[True, 1, True], [True, 0, True], [True, 0, True], None])

    def test_a_firm_that_said_no_says_so_in_the_list(self):
        self.assertEqual(self.run_js(self.CITY + """
await open('');
say(document.getElementById('list').querySelectorAll('.mk-row').map((r) => r.text.includes('Don\\u2019t call')));
"""), [False, True, False])

    PLACES = """
const law = (email, phone) => ({ email, phone, email_sole_trader: 'no', post: 'yes', visit: 'unclear', how: 'How',
  basis: 'law read', unsure: '', url: '' });
const spot = (id, price, hours, tone, more) => ({ id, kind: 'city', name: id, country: 'NL', country_name: 'N',
  place: 1, price, hours, how: hours ? 'car' : 'overseas',
  firms: 100, why: `why ${id}`, against: `against ${id}`, pick: '', cut: '', next: null,
  verdict: { word: tone === 'bad' ? 'Leave it' : 'Good', tone },
  contact: law('yes', 'no'), years: [2024], missing: [], range: null, trades: { list: [] }, test: null,
  facts: [{ id: 'price', text: `About ${price}`, value: price, url: 'https://example.com/p', year: 2024,
    unsure: 'Asking prices' }], ...more });
const cities = [spot('a', 900, 3, 'good'), spot('b', 2100, null, 'good', { contact: law('yes', 'yes') }),
  spot('c', 1200, 1, 'bad'), spot('d', 1000, 2, 'go', { next: 1 })];
const world = { made: '2030-01-01', warn: { email: 'W', answers: '', price: 'P' }, cities,
  countries: [spot('n', 900, 3, 'good', { kind: 'country', best: 'a' })] };
const cards = () => document.getElementById('view-places').querySelectorAll('.mk-place')
  .map((c) => c.dataset.k.slice(3)).join('');
const start = async (search) => { await open(search); calls[1].say(200, world); await later(); };
"""

    def test_places_the_picks_first_and_the_ruled_out_as_names(self):
        self.assertEqual(self.run_js(self.CITY + self.PLACES + """
await start('?tab=places');
tap('places:cities');
const names = document.getElementById('view-places').querySelectorAll('.mk-nb').map((c) => c.text.trim()), first = cards();
tap('places-sort:price'); const paid = cards();
tap('places-sort:hours'); const near = cards();
tap('places-sort:best'); tap('ask:call'); const call = cards();
say([calls[1].url, views(), rows(), first, names, paid, near, call]);
"""), ['http://hub/api/market/places', 'places', 'abc', 'dab', ['c'], 'bcda', 'cdab', 'b'])

    def test_a_place_opens_with_its_reasons_and_its_source_and_its_address_keeps_it(self):
        self.assertEqual(self.run_js(self.CITY + self.PLACES + """
await start('?tab=places&place=b');
const text = () => document.getElementById('view-places').text;
const has = ['why b', 'against b', 'Asking prices', 'Source, 2024', 'W'].map((x) => text().includes(x));
tap('place:close'); const closed = location.search;
tap('go:n'); const there = location.search;
tap('tab:map');
say([has, closed, there, location.search]);
"""), [[True] * 5, '?tab=places', '?tab=places&place=n', '?tab=map'])

    def test_a_card_marks_an_unsure_law_as_its_place_does(self):
        self.assertEqual(self.run_js(self.CITY + self.PLACES + """
cities[0].contact.unsure = 'Not certain: check before you send';
await start('?tab=places');
tap('places:cities');
say(document.getElementById('view-places').querySelectorAll('.mk-place').map((c) => c.text.includes('Not certain')));
"""), [False, True, False])

    def test_the_doubts_about_every_place_are_few_and_short(self):
        self.assertEqual(self.run_js(self.CITY + self.PLACES + """
await start('?tab=places');
say(document.getElementById('view-places').querySelectorAll('.mk-doubt').map((x) => x.text.trim()));
"""), ['W', 'P'])

    TOOLS = """
const tools = { verdict: [{ icon: 'cube', says: 'Start here' }], avoid: [], limits: [], products: [], ours: null,
  kinds: { calculator: { label: 'Price calculator', what: 'W', price: 'From 100', proof: 'none' } },
  trades: { roof: { tool: 'calculator', second: null, why: 'Quotes', ask: 'How many?', show: '', shot: false,
    examples: [{ firm: 'Made-up', url: 'https://example.com/c', does: 'D' }] } },
  counts: { roof: { read: 9, have: 2, open: 3, asks: 1 } } };
const { toolBoard, toolLine, toolNote } = await web('market-tools.js');
const niches = new Map([['roof', { id: 'roof', label: 'Roofers', group: 'Crafts' }]]);
"""

    def test_the_tools_say_how_many_firms_and_a_trade_opens(self):
        self.assertEqual(self.run_js(self.TOOLS + """
let picked = '';
const all = toolBoard(tools, niches, (id) => { picked = id; }), card = all.querySelector('.mk-tool');
card.on.click();
say([picked, ['3 firms can pay', '2 of 9 sites have one', 'No proof yet', '1 of them'].map((x) => all.text.includes(x))]);
"""), ['roof', [True] * 4])

    def test_a_firm_is_offered_a_tool_or_shown_its_own(self):
        self.assertEqual(self.run_js(self.TOOLS + """
const line = (tool) => toolLine({ niche: 'roof', url: 'https://example.com', tool }, tools)?.text || '';
const own = { kind: 'calculator', says: 'Count it', url: 'https://example.com/c' };
say([line({ offer: 'calculator', pages: 4, asks: 'x', has: [{ ...own, away: true }] }).includes('Offer them: price calculator'),
  line({ offer: '', pages: 4, has: [own] }).includes('They already have'), line({ offer: '', pages: 4, has: [] }),
  toolLine({ niche: 'roof' }, null), toolNote('cafe', tools), toolNote('roof', null),
  toolNote('roof', tools, null).text.includes('3 firms')]);
"""), [True, True, '', None, None, None, True])

    OFFERED = """
const TOOLS = { verdict: [], avoid: [], limits: [], products: [], ours: null,
  kinds: { calculator: { label: 'Calculator', what: 'W', proof: 'none' } },
  trades: { roof: { tool: 'calculator', second: null, why: 'Quotes', ask: '', show: '', shot: false, examples: [] },
    boats: { tool: 'calculator', second: null, why: 'No such firm here', ask: '', show: '', shot: false, examples: [] } },
  counts: { roof: { read: 3, have: 1, open: 2, asks: 0 } } };
const withTools = (search) => open(search, 'Big', { tools: TOOLS, cols: [...COLS, 'offer'],
  firms: FIRMS.map((f) => (f[0] === 'a' || f[0] === 'b' ? [...f, 'calculator'] : f)) });
const shown = () => document.getElementById('view-tools').text;
"""

    def test_a_trade_lists_exactly_the_firms_its_card_counts(self):
        self.assertEqual(self.run_js(self.CITY + self.OFFERED + """
await withTools('?tab=tools&district=North');
const seen = [[rows(), shown().includes('2 firms can pay')]];
tap('tool:roof'); seen.push([rows(), location.search, shown().includes('All trades')]);
tap('tool:close'); seen.push([rows(), location.search]);
tap('tab:niches'); tap('niche:roof'); tap('tab:tools'); seen.push([rows(), shown().includes('All trades')]);
tap('tab:niches'); tap('niche:tool'); seen.push([rows(), location.search]);
say(seen);
"""), [['a', True], ['ab', '?niche=roof&segment=all&offer=1&tab=tools', True], ['abc', '?tab=tools'], ['abc', False],
       ['ab', '?niche=roof&segment=all&offer=1&tab=tools']])

    def test_a_trade_this_city_does_not_have_opens_all_of_them(self):
        self.assertEqual(self.run_js(self.CITY + self.OFFERED + """
await withTools('?tab=tools&niche=boats&offer=1');
say([shown().includes('firms can pay'), shown().includes('All trades')]);
"""), [True, False])

    def test_an_answer_kept_from_before_the_research_does_not_hide_the_tab(self):
        self.assertEqual(self.run_js(self.CITY + self.OFFERED + """
localStorage.getItem = (k) => (k === 'hub.snap.market' ? JSON.stringify(reply('Big')) : null);
location.search = ''; await web('market.js');
const kept = [rows(), Boolean(at('tab:tools'))];
calls.find((c) => c.url.includes('/api/market?')).say(200, { ...reply('Big'), tools: TOOLS }); await later();
say([kept, [rows(), Boolean(at('tab:tools'))]]);
"""), [['abc', False], ['abc', True]])

    def test_a_city_without_the_research_has_no_such_tab(self):
        self.assertEqual(self.run_js(self.CITY + """
await open('?tab=tools');
say([Boolean(at('tab:tools')), rows(), views()]);
"""), [False, 'abc', 'firm'])

    def test_a_place_in_words(self):
        self.assertEqual(self.run_js("""
const { nine, standing, strip, way } = await web('market-places.js');
const line = strip([{ name: 'Low', n: 1 }, { name: 'Me', n: 10, me: true }, { name: 'High', n: 100 }], String, true);
say([[-1, 1, -6, 12].map(nine), [null, 0, 1.5, 6.9].map((hours) => way({ hours, how: 'plane, no fare' })),
  [{ place: 1, range: [1, 1] }, { place: 12, range: [3, 22] }, { place: 2, range: null }].map((p) => standing(p, 92)),
  line.attrs['aria-label'], line.all.filter((e) => e.classList.contains('me')).map((e) => e.attrs.style),
  strip([{ name: 'One', n: 1 }], String, false)]);
"""), [['10:00', '8:00', '15:00', '21:00'], ['Overseas', 'At home', '1.5 h by plane', '7 h by plane'],
       ['1st of 92, whatever counts more', '12th of 92, 3rd to 22nd when other things count more', '2nd of 92'],
       'From Low, 1, to High, 100', ['left:50%'], None])

    def test_every_flag_draws(self):
        self.assertEqual(self.run_js("""
const { flag } = await web('flags.js');
say(['IE', 'UK', 'NZ', 'HR', 'NO', 'EL', 'XX'].map((c) => Boolean(flag(c)?.all.length)));
"""), [True] * 6 + [False])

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
