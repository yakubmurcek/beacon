// Market (/market): who in one city could want a new website, who already has an AI-built one, which niches pay, and whom
// to approach first. Reads GET /api/market once (hub/marketmap.py; the numbers come from the brain, never from here) and
// filters in the browser. One screen to work in: the firms on the left all the time (first those worth a letter), and on
// the right the open one, full size. The niches, the map, where to sell next (market-places.js) and the data behind it are the
// other tabs; niches, tools (market-tools.js) and map filter the list.
// Every city the brain has a file for is a button on top; another city is another page load (?city=).
import { $, api, dayMonth, emptyState, h, num, showError, snap } from './shared.js';
import { builtBlock, countUp, funnel } from './market-charts.js';
import { firmPanel, PHONE } from './market-firm.js';
import { best, firmList, SORTS } from './market-list.js';
import { cityMap } from './market-map.js';
import { board, nicheView } from './market-niches.js';
import { AI, at, cap, ic, KINDS, mark, marketUrl, OLD, outLink, RANK, SLOW, STATES, UGLY } from './market-parts.js';
import { toolBoard, toolNote, tradeView } from './market-tools.js';
import { placesBoard } from './market-places.js';

const TABS = { firm: ['people', 'Firms'], niches: ['store', 'Niches'], tools: ['cube', 'Tools'], map: ['pin', 'Map'], places: ['globe', 'Places'], data: ['book', 'Data'] };
/** The tabs this city has: Tools only where its answer carries the research (a kept answer may be older than that). */
const tabsHere = () => Object.keys(TABS).filter((k) => k !== 'tools' || data.tools);
const SHEET = matchMedia(PHONE);                    // there a firm is a sheet over the page, and none opens by itself
/** @type {any} */ let data = null;
/** @type {any[]} */ let firms = [];
/** @type {Map<string, any>} */ let niches = new Map();
const EMPTY = { niche: '', segment: 'first', district: '', state: '', ai: '', ads: '', stale: '', room: '', hacked: '', offer: '', builder: '', ugly: '', slow: '', old: '', q: '' };
const KEYS = Object.keys(EMPTY);
/** @type {Record<string, string>} */ const st = { ...EMPTY };
let firm = '', tab = 'firm', sort = 'best', place = '';
let auto = '';                                         // the firm the stage opened by itself, not one that was picked

const fold = (text) => String(text || '').normalize('NFD').replaceAll(/[\u0300-\u036f]/g, '').toLowerCase();

// ------------------------------------------------------------------ the filters

const TESTS = {
  niche: (f, v) => f.niche === v,
  segment: (f, v) => v === 'all' || f.segment === v,
  district: (f, v) => f.district === v,
  state: (f, v) => (f.state || 'unknown') === v,
  ads: (f) => Boolean(f.ads),
  stale: (f) => Boolean(f.stale),
  room: (f) => f.room != null || Boolean(f.dead_link),   // measured, never a guess from other signs
  hacked: (f) => f.state === 'hacked',
  offer: (f) => Boolean(f.offer),
  builder: (f, v) => f.builder === v,
  ugly: (f) => f.looks != null && f.looks < UGLY,
  slow: (f) => f.speed > SLOW,
  old: (f) => f.age >= OLD,
  q: (f, v) => f.find.includes(v),
  ai: (f, v) => {
    if (v === 'any') return Boolean(f.ai);
    return v.startsWith('tool:') ? Boolean(f.ai) && fold(f.ai_why).includes(fold(v.slice(5))) : f.ai === v;
  },
};

/** The firms that fit the bar; `skip` leaves filters out, for the counts on their own chips. */
function fitting(...skip) {
  const on = KEYS.filter((k) => st[k] && !skip.includes(k)).map((k) => /** @type {[string, string]} */ ([k, k === 'q' ? fold(st[k].trim()) : st[k]]));
  return on.length ? firms.filter((f) => on.every(([k, v]) => TESTS[k](f, v))) : firms;
}
function tally(list, key) {
  const n = new Map();
  for (const f of list) n.set(f[key], (n.get(f[key]) || 0) + 1);
  return n;
}
const filtered = () => KEYS.some((k) => k !== 'segment' && st[k]);

/** A filter picked in a picture (a niche, a district, a tool), as a chip that takes it away again. @type {Record<string, [string, (v: string) => string]>} */
const PICKED = { niche: ['store', (v) => niches.get(v)?.label || v], district: ['pin', (v) => v], state: ['globe', (v) => STATES[v] || v], builder: ['wrench', (v) => v],
  ai: ['spark', (v) => (AI[v] ? `AI: ${AI[v]}` : v === 'any' ? 'AI-built' : v.replace('tool:', ''))] };

/** A filter that is only on or off: its icon, its word. What is measured (looks, speed, age) is a sort of the list. @type {[string, string, string][]} */
const FLAGS = [['room', 'calendar', 'Room for clients'], ['offer', 'cube', 'Sell them a tool'], ['hacked', 'alert', 'Hacked site'], ['ads', 'megaphone', 'Set up for ads'], ['stale', 'calendar', 'Outdated hours']];

/** Changes the filters and paints. @param {Record<string, string>} change */
function set(change) {
  Object.assign(st, change);
  if (tab !== 'firm' && !SHEET.matches && !fitting().some((f) => f.id === firm)) firm = '';   // filtered away while another tab shows
  remember();
  paint();
  if ('district' in change || !filtered()) map.focus(st.district ? fitting() : []);
}
const toggle = (key, v) => set({ [key]: st[key] === v ? EMPTY[key] : v });
/** A reason to write that counts for every kind of firm: a good website with an empty room, or with a stranger's adverts in it. */
const WIDE = ['room', 'hacked', 'offer'];
function pickWide(key) {
  const on = !st[key];
  sort = on && key === 'room' ? 'room' : 'best';
  const now = { room: '', hacked: '', offer: '', [key]: on ? '1' : '' };
  set({ ...now, segment: restKind(now) });
}
/** Opens a niche with the firms worth most in it; a niche without one shows all it has. */
const nicheKind = (id) => ['first', 'look'].find((k) => firms.some((f) => f.niche === id && f.segment === k)) || 'all';
const pickNiche = (id) => set({ niche: id, segment: nicheKind(id) });
/** The kind of firm to list after a filter changed: every kind while one that spans them all is on, else the niche's best, else the city's. */
function restKind(change) {
  const next = { ...st, ...change };
  return ['q', 'state', 'ai', 'builder', ...WIDE].some((k) => next[k]) ? 'all' : next.niche ? nicheKind(next.niche) : EMPTY.segment;
}
/** Takes one filter away. The kind it brought goes with it; a kind picked by hand stays. */
function takeAway(k) {
  const brought = k === 'niche' ? nicheKind(st.niche) : k === 'district' ? '' : 'all';
  set({ [k]: '', segment: st.segment === brought ? restKind({ [k]: '' }) : st.segment });
}
/** Typing looks through every kind; erasing it gives back the kind that was picked, unless something else changed meanwhile. */
let before = { kind: '', rest: '' };
function find(q) {
  const rest = JSON.stringify(KEYS.filter((k) => k !== 'q' && k !== 'segment').map((k) => st[k]));
  if (q && !st.q) before = { kind: st.segment, rest };
  const back = st.segment !== 'all' ? st.segment : before.kind && before.rest === rest ? before.kind : restKind({ q });
  set({ q, segment: q ? 'all' : back });
}

/** A trade on the Tools tab: its firms to offer the tool to, whatever kind they are. */
function pickTrade(id) {
  sort = 'best';
  search.value = '';
  set({ ...EMPTY, niche: id, offer: '1', segment: 'all' });   // the card counts the whole city, so nothing else may narrow the list
}

function query(id = firm) {
  const q = new URLSearchParams(KEYS.filter((k) => st[k] !== EMPTY[k]).map((k) => [k, st[k]]));
  if (at.city !== data.cities[0].slug) q.set('city', at.city);
  if (tab !== 'firm') q.set('tab', tab);
  if (tab === 'places' && place) q.set('place', place);
  if (sort !== 'best') q.set('sort', sort);
  if (id) q.set('firm', id);
  return `${location.pathname}${q.size ? `?${q}` : ''}`;
}
const remember = () => history.replaceState(history.state, '', query());
function recall() {
  const q = new URLSearchParams(location.search);
  for (const k of KEYS) st[k] = q.get(k) || EMPTY[k];
  firm = q.get('firm') || '';
  place = q.get('place') || '';
  tab = tabsHere().find((k) => k === q.get('tab')) || 'firm';
  sort = Object.hasOwn(SORTS, q.get('sort') || '') ? String(q.get('sort')) : 'best';
}

// ------------------------------------------------------------------ the bar

const search = /** @type {HTMLInputElement} */ (h('input', { type: 'search', class: 'mk-search', placeholder: 'Find a firm', 'aria-label': 'Find a firm', enterkeyhint: 'search',
  oninput: () => { clearTimeout(typing); typing = setTimeout(() => find(search.value), 120); } }));
/** @type {any} */ let typing;
const pills = h('div', { class: 'mk-pills' }), kinds = h('div', { class: 'mk-kinds', role: 'group', 'aria-label': 'Kinds of firm' });
const bar = h('div', { class: 'mk-bar', id: 'filters' }, h('label', { class: 'mk-find' }, ic('search'), search), kinds, pills);

/** How many firms one of the FLAGS would leave. */
const flagged = (k) => fitting(k, ...(WIDE.includes(k) ? ['segment', ...WIDE] : [])).filter((f) => TESTS[k](f, '1')).length;

function paintBar() {
  const flag = ([k, icon, name]) => {
    const n = data.kept?.[k] ?? flagged(k);
    return n || st[k] ? h('button', { type: 'button', class: `mk-pill${st[k] ? ' set' : ''}`, 'aria-pressed': String(Boolean(st[k])), 'data-k': `dim:${k}`, onclick: () => (WIDE.includes(k) ? pickWide(k) : toggle(k, '1')) }, ic(icon), name, h('b', null, num(n))) : null;
  };
  const picked = Object.entries(PICKED).filter(([k]) => st[k]).map(([k, [icon, word]]) => h('button', { type: 'button', class: 'mk-pill set', 'data-k': `dim:${k}`, 'aria-label': `Take away ${word(st[k])}`, onclick: () => takeAway(k) }, ic(icon), word(st[k]), ic('cross')));
  pills.replaceChildren(...[...picked, ...FLAGS.map(flag), filtered() ? h('button', { type: 'button', class: 'mk-pill clear', 'data-k': 'clear', onclick: clear }, ic('cross'), 'Clear') : null].filter((x) => x != null));
}

function clear() {
  search.value = '';
  if (st.room) sort = 'best';
  set({ ...EMPTY });
}

// ------------------------------------------------------------------ the parts under it

/** Another city opens on the tab that shows now. */
const cityHref = (slug) => `?${new URLSearchParams({ city: slug, ...(tab === 'firm' ? {} : { tab }) })}`;
function hero() {
  const n = firms.filter((f) => f.segment === 'first').length;
  return h('header', { class: 'mk-hero', id: 'hero' }, h('h1', null, n ? `${num(n)} ${n === 1 ? 'firm' : 'firms'} to write to in ${data.city}` : `The website market of ${data.city}`),
    data.cities.length > 1 ? h('nav', { class: 'mk-cities', 'aria-label': 'City' }, data.cities.map((c) => h('a', { href: cityHref(c.slug), 'data-city': c.slug, 'aria-current': c.slug === at.city ? 'page' : null, title: `${num(c.firms)} firms` }, c.city)))
      : h('p', { class: 'mk-over' }, `Data from ${dayMonth(String(data.made))}`));
}

const map = cityMap({ onFirm: (id) => show(id), nicheName: (id) => niches.get(id)?.label || 'Other', onDistrict: (name) => toggle('district', name) });
const list = firmList({ onOpen: (id) => show(id), onSort: (key) => { sort = key; remember(); list.show(fitting(), sort, mixed()); list.mark(firm); settle(true); }, href: (id) => query(id), niche: (id) => niches.get(id), agent: (id) => data.agents[id], refused: (id) => data.refused.includes(id), bar,
  empty: () => emptyState('🔎', 'No firm fits these filters.', h('button', { type: 'button', onclick: clear }, 'Clear the filters')) });
const panel = firmPanel({ onClose: () => { if (history.state?.firm) history.back(); else show(''); }, onStep: (by) => { const id = list.next(by); if (id) show(id); }, where: () => list.where(), tools: () => data.tools });

const world = placesBoard({ onPlace: (id) => { place = id; remember(); } });

/** The right side: one picture at a time, each filling the same room. */
const places = h('div', { class: 'mk-places', role: 'group', 'aria-label': 'District' }), nicheBox = h('div', { class: 'mk-view-scroll' }), toolBox = h('div', { class: 'mk-view-scroll' }), built = h('div'), funnelBox = h('div'), sources = h('div');
/** @type {Record<string, HTMLElement>} */
const views = { firm: h('div', { class: 'mk-view' }, h('p', { class: 'mk-idle' }, 'The website of the firm you pick shows here.')), niches: h('div', { class: 'mk-view' }, nicheBox), tools: h('div', { class: 'mk-view' }, toolBox), map: h('div', { class: 'mk-view mk-mapview' }, places, map.el), places: h('div', { class: 'mk-view' }, world.el), data: h('div', { class: 'mk-view' }, h('div', { class: 'mk-view-scroll mk-data' }, funnelBox, built, sources)) };
const tabs = h('div', { class: 'mk-tabs', role: 'tablist', 'aria-label': 'What to look at' });
const stage = h('section', { class: 'mk-stage', 'aria-label': 'The market' }, tabs, h('div', { class: 'mk-views' }, Object.values(views), panel.el));

/** Goes to a tab. A picked firm stays picked: the map rings it, and Firms shows it again. */
function go(to) {
  if (SHEET.matches || firm === auto) show('');
  turn(to);
  if (firm && firm !== auto) show(firm, false); else remember();
}
function turn(to) {
  const fresh = to !== tab;
  tab = to;
  tabs.replaceChildren(...tabsHere().map((k) => h('button', { type: 'button', role: 'tab', id: `tab-${k}`, 'aria-selected': String(k === tab), 'aria-controls': `view-${k}`, tabindex: k === tab ? 0 : -1, 'data-k': `tab:${k}`,
    onclick: () => { if (k !== tab) go(k); },
    onkeydown: (e) => {
      const by = { ArrowRight: 1, ArrowLeft: -1 }[e.key], keys = tabsHere();
      if (!by) return;
      e.preventDefault(); go(keys[(keys.indexOf(k) + by + keys.length) % keys.length]); $(`tab-${tab}`)?.focus();
    } }, ic(TABS[k][0]), TABS[k][1])));
  for (const [k, el] of Object.entries(views)) el.hidden = k !== tab;
  stage.dataset.tab = tab;
  for (const a of /** @type {HTMLElement[]} */ ([...(document.querySelector('.mk-cities')?.children || [])])) a.setAttribute('href', cityHref(String(a.dataset.city)));
  if (fresh && to === 'data') countUp(funnelBox);
  if (to === 'niches') paintNiches();
  if (to === 'tools') paintTools();
  if (to === 'data') paintBuilt();
  if (to === 'map') paintMap();
  if (to === 'places') void world.show(place);
  if (fresh) settle();
}

/** The map draws only while it shows: with all firms on it that takes a while. */
function paintMap(now = fitting()) {
  paintPlaces();
  map.show(now);
  map.ring(firm);
}

/** The districts over the map, each with its firms: the names on the map itself come and go with the zoom. */
function paintPlaces() {
  const n = tally(fitting('district'), 'district'), all = [...new Set(firms.map((f) => f.district).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'en', { numeric: true }));
  places.replaceChildren(...all.filter((d) => n.get(d) || st.district === d).map((d) => h('button', { type: 'button', class: `chip${st.district === d ? ' on' : ''}`, 'aria-pressed': String(st.district === d), 'data-k': `place:${d}`, onclick: () => toggle('district', d) }, d, h('b', null, num(n.get(d) || 0)))));
}

let drawn = '';
function paintNiches() {
  const n = niches.get(st.niche), money = data.currency || 'Kč', onFirm = (id) => show(id);
  nicheBox.replaceChildren(n ? nicheView(n, fitting('segment'), money, { onClose: () => takeAway('niche'), onFirm, tool: toolNote(n.id, data.tools, () => { go('tools'); pickTrade(n.id); }) }) : board([...niches.values()], fitting('segment'), money, { onPick: pickNiche, onFirm }));
  if (drawn !== st.niche) nicheBox.scrollTop = 0;
  drawn = st.niche;
}

let worked = '';
function paintTools() {
  const on = st.offer && niches.has(st.niche) && data.tools?.trades[st.niche] ? st.niche : '';
  if (data.tools) toolBox.replaceChildren(on ? tradeView(on, data.tools, niches, { onClose: () => set({ niche: '', offer: '', segment: EMPTY.segment }) }) : toolBoard(data.tools, niches, pickTrade));
  if (worked !== on) toolBox.scrollTop = 0;
  worked = on;
}

/** The websites of all kinds of firm, whatever kind the list holds. */
function paintBuilt() {
  const n = tally(fitting('builder', 'segment').filter((f) => f.state === 'works' || f.state === 'free'), 'builder'), unknown = n.get(undefined) || n.get(null) || 0, ais = fitting('ai', 'segment'), by = tally(fitting('state', 'segment'), 'state');
  n.delete(undefined);
  n.delete(null);
  built.replaceChildren(builtBlock({ builders: [...n].sort((a, b) => b[1] - a[1]), unknown, ai: data.ai, st, states: Object.keys(STATES).map((k) => /** @type {[string, number]} */ ([k, (by.get(k) || 0) + (k === 'unknown' ? by.get(null) || 0 : 0)])).filter(([, x]) => x),
    count: (k, v) => ais.filter((f) => TESTS[k](f, v)).length, onPick: (k, v) => set({ [k]: v, segment: restKind({ [k]: v }) }), whole: !filtered() }));
}

/** Which firms the list holds: the two kinds worth his time and all of them; what else there is shows under "All". */
function paintKinds() {
  const n = tally(fitting('segment'), 'segment'), total = data.kept?.all ?? fitting('segment').length;
  const kind = (k, cls) => h('button', { type: 'button', class: `${cls} k-${k}${st.segment === k ? ' on' : ''}`, 'aria-pressed': String(st.segment === k), 'data-k': `kind:${k}`, title: data.segments.find((x) => x.id === k)?.what || '', onclick: () => set({ segment: st.segment === k && cls === 'chip' ? 'all' : k }) }, mark(k), KINDS[k].label, h('b', null, num(n.get(k) || 0)));
  const main = ['first', 'look'].filter((k) => k === 'first' || st.segment === k || firms.some((f) => f.segment === k)), more = [...RANK].reverse().filter((k) => !main.includes(k)), wide = !main.includes(st.segment);
  kinds.replaceChildren(h('div', { class: 'mk-seg' }, main.map((k) => kind(k, 'mk-segb')), h('button', { type: 'button', class: `mk-segb all${wide ? ' on' : ''}`, 'aria-pressed': String(wide), 'data-k': 'kind:all', onclick: () => set({ segment: 'all' }) }, 'All', h('b', null, num(total)))),
    ...(wide ? [h('div', { class: 'mk-more' }, more.filter((k) => n.get(k) || st.segment === k).map((k) => kind(k, 'chip')))] : []));
}

function made() {
  const src = data.sources.map((x) => h('li', null, x.url ? outLink(x.url, 'out', x.label) : h('b', null, x.label), h('span', null, cap(x.what || '')), x.date ? h('small', null, dayMonth(String(x.date))) : null));
  return h('div', { class: 'mk-how' }, h('section', null, h('h3', null, ic('book'), `Where it comes from, ${dayMonth(String(data.made))}`), h('ul', { class: 'mk-sources' }, src)),
    h('section', null, h('h3', null, ic('alert'), 'What it can’t say'), h('ul', { class: 'mk-limits' }, [...LIMITS, ...data.limits].map((x) => h('li', null, x)))));
}
/** What this page itself adds or draws in its own way. */
const LIMITS = ['The funnel gets narrower with the square root of each number, so its small end stays visible.',
  '“Looks bad” is an AI’s eye on two screenshots, scored twice without knowing the first score. Where the two disagreed there is no score.',
  '“s to load” is the time until something shows, on a phone with a slow connection, the middle of three tries.',
  '“Free online” compares the coming week with the same booking calendar weeks ahead, or counts the places in classes already over. Phone bookings are not in it, and few firms have a calendar anyone can read.',
  '“Footer still says” is the year a visitor reads there. Most footers renew themselves, so a site without it can be old too.'];

// ------------------------------------------------------------------ painting

/** Every part from one list of firms; the tapped button keeps the focus. */
function paint() {
  const key = document.activeElement?.getAttribute('data-k'), now = fitting();
  if (search.value !== st.q && document.activeElement !== search) search.value = st.q;
  paintBar();
  paintKinds();
  if (tab === 'niches') paintNiches();
  if (tab === 'tools') paintTools();
  if (tab === 'data') paintBuilt();
  if (tab === 'map') paintMap(now);
  list.show(now, sort, mixed());
  list.mark(firm);
  settle();
  if (key && !document.activeElement?.getAttribute('data-k')) /** @type {HTMLElement | null} */ ($('view').querySelector(`[data-k="${CSS.escape(key)}"]`))?.focus({ preventScroll: true });
}

/** The list holds more than one kind of firm, so each row says which. */
const mixed = () => st.segment === 'all';
/** On a wide screen the stage always shows a firm of the list: the open one while it fits, else the first. */
function settle(first = false) {
  if (SHEET.matches || tab !== 'firm' || (!first && firm && list.where().at)) return;
  show(list.first(), false);
  auto = firm;
}

/** The address after a firm opened or closed: on a phone the first one opened is a step, so Back closes it. */
function write(first, open) {
  if (first) history.pushState({ firm: true }, '', query());
  else history.replaceState(open ? history.state : null, '', query());
}
/** Opens a firm ('' closes it). From another tab it is a step of its own, so Back returns to that tab. */
function show(id, push = true) {
  const f = firms.find((x) => x.id === id);
  if (!f && !firm && push) return;
  const wide = !SHEET.matches, leaves = push && Boolean(f) && wide && tab !== 'firm';
  const was = firm;
  firm = f ? id : '';
  if (push || id !== auto) auto = '';
  if (push && f && !TESTS.segment(f, st.segment)) { st.segment = 'all'; paint(); }   // a picture of another kind of firm: the list has to hold it
  if (leaves) { map.leave(); history.pushState(null, '', query()); list.mark(firm); turn('firm'); }
  if (push) write(!wide && !was && Boolean(f), !wide && Boolean(f)); else remember();
  list.mark(firm);
  if (f && (tab === 'firm' || SHEET.matches)) panel.open(f, niches.get(f.niche), data.city); else panel.close();   // it lies over the stage: never over the map
  if (tab === 'map') map.ring(firm);
}

/** Across the width where a firm turns from a tab into a sheet: none stays open over a phone, one always is on a wide screen. */
let last = '';
SHEET.addEventListener('change', () => {
  if (!data) return;
  if (SHEET.matches) { last = firm; show('', false); return; }
  document.documentElement.classList.toggle('mk-locked', Boolean(document.querySelector('.mk-map.full')));
  if (!firm && last && fitting().some((f) => f.id === last)) show(last, false); else settle();
});

function build() {
  for (const [k, el] of Object.entries(views)) { el.id = `view-${k}`; el.setAttribute('role', 'tabpanel'); el.setAttribute('aria-labelledby', `tab-${k}`); }
  const only = (change) => { search.value = ''; set({ ...EMPTY, ...change }); };
  if (data.funnel.length) funnelBox.replaceChildren(h('h3', null, 'From every firm to the ones to write to'), funnel(data.funnel, { shows: { listed: { word: 'Show all of them', go: () => only({ segment: 'all' }) }, first: { word: 'Show them in the list', go: () => only({ segment: 'first' }) } } }));
  sources.replaceChildren(made());
  $('view').replaceChildren(hero(), h('div', { class: 'mk-work' }, list.el, stage));
  const top = /** @type {HTMLElement} */ (document.querySelector('.top'));
  const under = () => document.documentElement.style.setProperty('--mk-head', `${top.offsetHeight}px`);
  new ResizeObserver(under).observe(top);
  under();
  turn(tab);
}

function nothing() {
  $('view').replaceChildren(emptyState('🗺️', 'No market map yet.', 'It shows here once the site scorer has written one into the brain.'));
}

// The whole answer is some 3 MB, too much to keep: what stays is the plain first view of the last city (the two kinds of
// firm worth his time) with the numbers of all of them, drawn at once until the whole answer is here. Any other view waits.
const KEEP = 1000;
function keep(x) {
  if (tab !== 'firm' || sort !== 'best' || st.segment !== EMPTY.segment || filtered()) return;
  const i = x.cols.indexOf('segment'), rows = x.firms.filter((row) => row[i] === 'first' || row[i] === 'look');
  if (!rows.length || rows.length > KEEP) return;
  snap.set('market', { ...x, firms: rows, kept: { all: x.firms.length, ...Object.fromEntries(FLAGS.map(([k]) => [k, flagged(k)])) } });
}
function drawKept() {
  const q = new URLSearchParams(location.search), x = snap.get('market');
  if (!x || [...q.keys()].some((k) => k !== 'city' && k !== 'firm')) return;
  if (!x.city) return nothing();
  const id = x.cols.indexOf('id');
  if (x.slug !== (q.get('city') || x.cities[0].slug) || (q.has('firm') && !x.firms.some((row) => row[id] === q.get('firm')))) return;
  try { draw(x); } catch { data = null; }   // kept by an older version of this page: the fresh answer draws it
}

/** The page from one answer, whole or kept. */
function draw(x) {
  data = x;
  at.city = x.slug;
  niches = new Map(x.niches.map((n) => [n.id, { ...n, problems: x.problems[n.id] || [] }]));
  at.year = Number(String(x.made).slice(0, 4));
  firms = best(x.firms.map((row) => {
    const f = Object.fromEntries(x.cols.map((c, i) => [c, row[i]]));
    return { ...f, segment: KINDS[f.segment] ? f.segment : 'unknown', find: fold(`${f.name} ${f.host || ''} ${f.district || ''} ${niches.get(f.niche)?.label || ''}`) };
  }));
  EMPTY.segment = ['first', 'look'].find((k) => firms.some((f) => f.segment === k)) || 'all';   // a city with nobody to write to first opens on the next best
  recall();
  if (firm && !fitting().some((f) => f.id === firm)) Object.assign(st, EMPTY, { segment: 'all' });   // a link to a firm shows it whatever kind it is
  build();
  map.setBase(null, firms);
  paint();
}

async function load() {
  drawKept();
  try {
    const x = await api(`/api/market?${new URLSearchParams({ city: new URLSearchParams(location.search).get('city') || '' })}`);
    showError(null);
    if (!x.city) { snap.set('market', { city: '' }); return nothing(); }
    draw(x);
    keep(x);
    if (x.base) void api(marketUrl('base')).then((b) => { map.setBase(b, firms); if (tab === 'map') { paintMap(); if (st.district) map.focus(fitting()); } }).catch(() => {});  // the pins stand without it
    if (firm) show(firm, false);
  } catch (e) {
    $('view').replaceChildren();
    showError(e);
  }
}

addEventListener('popstate', () => { if (!data) return; const was = tab; recall(); if (tab !== was || tab === 'places') turn(tab); paint(); show(firm, false); });   // recall set the tab, so turn settles nothing by itself
void load();
