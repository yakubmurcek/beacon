// A made-up city of six firms for tests/test_market_js.py, and what a visitor does on its page.
const COLS = ['id', 'name', 'niche', 'segment', 'district', 'state', 'lat', 'lon'];
const FIRMS = [['a', 'A', 'roof', 'first', 'North', 'works', 1, 1], ['b', 'B', 'roof', 'first', 'South', 'works', 2, 2],
  ['c', 'C', 'roof', 'first', 'South', 'works', 3, 3], ['d', 'D', 'cafe', 'look', 'South', 'works', 4, 4],
  ['e', 'E', 'cafe', 'skip', 'North', 'works', 5, 5], ['f', 'F', 'bank', 'skip', 'North', 'works', 6, 6]];
const niche = (id, more) => ({ id, label: id, group: 'Services', good: 0, ok: 0, weak: 1, dead: 0, ...more });
const reply = (city) => ({ city, slug: city.toLowerCase(), made: '2026-12-30', cities: [{ slug: 'big', city: 'Big', firms: 6 }, { slug: 'small', city: 'Small', firms: 2 }],
  cols: COLS, firms: FIRMS, niches: [niche('bank'), niche('cafe', { rank: 1 }), niche('roof', { value_high: 90000 })],
  problems: {}, segments: [], agents: {}, refused: ['b'], funnel: [], sources: [], limits: [], ai: {}, base: false });
const at = (k) => document.getElementById('view').all.find((e) => e.dataset.k === k);
const tap = (k) => at(k).on.click({ preventDefault() {} });
const rows = () => document.getElementById('list').querySelectorAll('.mk-row').map((r) => r.dataset.id).join('');
const type = async (q) => { const box = document.getElementById('view').all.find((e) => e.attrs.type === 'search'); box.value = q; box.on.input(); await new Promise((ok) => setTimeout(ok, 140)); };
const views = () => ['firm', 'niches', 'map', 'places', 'data'].filter((k) => !document.getElementById(`view-${k}`).hidden).join();
const drawn = () => document.getElementById('view').all.find((e) => e.tag === 'canvas' && e.attrs['aria-label']).attrs['aria-label'].split('.')[0];
const open = async (search, city = 'Big', more = {}) => { location.search = search; await web('market.js'); calls[0].say(200, { ...reply(city), ...more }); await later(); };
