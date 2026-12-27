// Market (/market): who in one city could want a new website, who already has an AI-built one, which niches pay, and whom
// to approach first. Reads GET /api/market once (hub/marketmap.py; the numbers come from the brain, never from here) and
// filters in the browser: one bar on top drives the bubbles, the map, the list and the AI block, and lives in the URL.
import { $, api, dayMonth, emptyState, h, num, showError } from './shared.js';
import { aiBlock, bestNiches, bubbles, byTargets, countUp, funnel, nichePanel, SOLID } from './market-charts.js';
import { firmCard, firmDrawer } from './market-firm.js';
import { cityMap } from './market-map.js';
import { AI, cap, hue, ic, KINDS, kindOf, mark, nicheIcon, outLink, RANK, STATES } from './market-parts.js';

const FEW = 12;                                    // cards drawn before "Show more", and by each tap on it
/** @type {any} */ let data = null;
/** @type {any[]} */ let firms = [];
/** @type {Map<string, any>} */ let niches = new Map();
const EMPTY = { niche: '', segment: '', district: '', state: '', ai: '', ads: '', stale: '', q: '' };
const KEYS = Object.keys(EMPTY);
/** @type {Record<string, string>} */ const st = { ...EMPTY };
let firm = '', shown = FEW, open = '', every = false;

const fold = (text) => String(text || '').normalize('NFD').replaceAll(/[\u0300-\u036f]/g, '').toLowerCase();

// ------------------------------------------------------------------ the filters

const TESTS = {
  niche: (f, v) => f.niche === v,
  segment: (f, v) => f.segment === v,
  district: (f, v) => f.district === v,
  state: (f, v) => (f.state || 'unknown') === v,
  ads: (f) => Boolean(f.ads),
  stale: (f) => Boolean(f.stale),
  q: (f, v) => f.find.includes(v),
  ai: (f, v) => {
    if (v === 'any') return Boolean(f.ai);
    return v.startsWith('tool:') ? Boolean(f.ai) && fold(f.ai_why).includes(fold(v.slice(5))) : f.ai === v;
  },
};

/** The firms that fit the bar; `skip` leaves one filter out, for the counts on that filter's own chips. */
function fitting(skip = '') {
  const on = KEYS.filter((k) => st[k] && k !== skip).map((k) => /** @type {[string, string]} */ ([k, k === 'q' ? fold(st[k].trim()) : st[k]]));
  return on.length ? firms.filter((f) => on.every(([k, v]) => TESTS[k](f, v))) : firms;
}
function tally(list, key) {
  const n = new Map();
  for (const f of list) n.set(f[key], (n.get(f[key]) || 0) + 1);
  return n;
}
const filtered = () => KEYS.some((k) => st[k]);

const DIMS = {
  niche: { icon: 'store', name: 'Niche', word: (v) => niches.get(v)?.label || v,
    options: (n) => [...niches.values()].map((x) => ({ v: x.id, label: x.label, icon: ic(nicheIcon(x)), n: n.get(x.id) })).sort((a, b) => (b.n || 0) - (a.n || 0)) },
  segment: { icon: 'people', name: 'Who', word: (v) => kindOf(v).label, options: (n) => [...RANK].reverse().map((k) => ({ v: k, label: KINDS[k].label, icon: mark(k), n: n.get(k) })) },
  district: { icon: 'pin', name: 'District', word: (v) => v,
    options: (n) => [...new Set(firms.map((f) => f.district).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'en', { numeric: true })).map((d) => ({ v: d, label: d, n: n.get(d) })) },
  state: { icon: 'globe', name: 'Website', word: (v) => STATES[v] || v, options: (n) => Object.entries(STATES).map(([v, label]) => ({ v, label, n: n.get(v) })) },
  ai: { icon: 'spark', name: 'AI-built', word: (v) => AI[v] || (v === 'any' ? 'AI-built' : v.replace('tool:', '')),
    options: (_, list) => [['any', 'Any'], ...Object.entries(AI), ...(data.ai.tools || []).map((t) => [`tool:${t.name}`, t.name])].map(([v, label]) => ({ v, label, n: list.filter((f) => TESTS.ai(f, v)).length })) },
};

/** Changes the filters and paints. @param {Record<string, string>} change */
function set(change, { keep = false } = {}) {
  Object.assign(st, change);
  shown = FEW;
  if (!keep) open = '';
  remember();
  paint();
  if ('district' in change || !filtered()) map.focus(st.district ? fitting() : []);
}
const toggle = (key, v) => set({ [key]: st[key] === v ? '' : v });

function query(id = firm) {
  const q = new URLSearchParams(KEYS.filter((k) => st[k]).map((k) => [k, st[k]]));
  if (id) q.set('firm', id);
  return `${location.pathname}${q.size ? `?${q}` : ''}`;
}
const remember = () => history.replaceState(history.state, '', query());
function recall() {
  const q = new URLSearchParams(location.search);
  for (const k of KEYS) st[k] = q.get(k) || '';
  firm = q.get('firm') || '';
}

// ------------------------------------------------------------------ the bar

const search = /** @type {HTMLInputElement} */ (h('input', { type: 'search', class: 'mk-search', placeholder: 'Find a firm', 'aria-label': 'Find a firm', enterkeyhint: 'search',
  oninput: () => { clearTimeout(typing); typing = setTimeout(() => set({ q: search.value }, { keep: true }), 120); } }));
/** @type {any} */ let typing;
const pills = h('div', { class: 'mk-pills' }), drop = h('div', { class: 'mk-drop', id: 'mk-drop', hidden: true }), count = h('p', { class: 'mk-count', role: 'status' });
const bar = h('div', { class: 'mk-bar', id: 'filters' }, h('div', { class: 'mk-bar-in' }, h('label', { class: 'mk-find' }, ic('search'), search), pills, count), drop);

function paintBar(list) {
  const pill = (k) => {
    const d = DIMS[k];
    return h('button', { type: 'button', class: `mk-pill${st[k] ? ' set' : ''}${open === k ? ' open' : ''}`, 'aria-expanded': String(open === k), 'aria-controls': 'mk-drop', 'data-k': `dim:${k}`,
      onclick: () => { open = open === k ? '' : k; paintBar(fitting()); } }, ic(d.icon), st[k] ? d.word(st[k]) : d.name, ic('down'));
  };
  const flag = (k, icon, name) => h('button', { type: 'button', class: `mk-pill${st[k] ? ' set' : ''}`, 'aria-pressed': String(Boolean(st[k])), 'data-k': `dim:${k}`, onclick: () => toggle(k, '1') },
    ic(icon), name, h('b', null, num(fitting(k).filter((f) => f[k]).length)));
  pills.replaceChildren(...Object.keys(DIMS).map(pill),
    flag('ads', 'megaphone', 'Set up for ads'), ...(firms.some((f) => f.stale) ? [flag('stale', 'clock', 'Outdated hours')] : []),
    ...(filtered() ? [h('button', { type: 'button', class: 'mk-pill clear', 'data-k': 'clear', onclick: clear }, ic('cross'), 'Clear')] : []));
  count.replaceChildren(h('b', null, num(list.length)), list.length === 1 ? ' firm' : ' firms');
  drop.hidden = !open;
  if (!open) return;
  const rest = fitting(open), by = tally(rest, open), choices = DIMS[open].options(by, rest).filter((o) => o.n || o.v === st[open]);
  drop.replaceChildren(h('div', { class: 'filters', role: 'group', 'aria-label': DIMS[open].name }, choices.map((o) =>
    h('button', { type: 'button', class: `chip${st[open] === o.v ? ' on' : ''}`, 'aria-pressed': String(st[open] === o.v), 'data-k': `${open}:${o.v}`, onclick: () => toggle(open, o.v) }, o.icon || null, o.label, h('b', null, num(o.n || 0))))));
}

function clear() {
  search.value = '';
  set({ ...EMPTY });
}

// ------------------------------------------------------------------ the parts under it

const names = (list) => list.flatMap((n, i) => [i ? (i === list.length - 1 ? ' and ' : ', ') : '', h('a', { class: 'mk-name', style: hue(n), href: `?niche=${encodeURIComponent(n.id)}`, onclick: (e) => { e.preventDefault(); set({ niche: n.id }); go('niches'); } }, n.label)]);
const go = (id) => $(id)?.scrollIntoView({ block: 'start', behavior: 'smooth' });

function hero() {
  const list = [...niches.values()].sort(byTargets), top = list.filter((n) => n.first >= SOLID).slice(0, 3);
  return h('section', { class: 'mk-hero', id: 'hero' }, h('div', { class: 'mk-say' },
    h('p', { class: 'mk-over' }, ic('pin'), `${data.city} · ${dayMonth(String(data.made))}`),
    h('h1', null, top.length ? ['Start with ', ...names(top), '.'] : `The website market of ${data.city}.`),
    top.length ? h('p', { class: 'mk-line good' }, ic('check'), h('span', null, 'They can pay, and their websites let them down.')) : null,
    h('div', { class: 'mk-go' }, h('button', { type: 'button', class: 'primary', onclick: () => { set({ segment: 'first' }); go('list'); } }, 'Who to go to first', ic('down')))),
  funnel(data.funnel, tip));
}

const section = (id, title, ...kids) => h('section', { class: 'mk-sec', id }, h('h2', null, title), ...kids);
/** A part plays its entrance when it comes into view, once. */
const seen = new IntersectionObserver((all) => { for (const x of all) if (x.isIntersecting) { x.target.classList.add('seen'); seen.unobserve(x.target); } }, { rootMargin: '0px 0px -80px' });
const chart = h('div', { class: 'mk-chart panel' }), side = h('div', { class: 'panel mk-sidebox' }), kinds = h('div', { class: 'mk-kinds', role: 'group', 'aria-label': 'Kinds of firm' }),
  cards = h('div', { class: 'mk-listbox' }), ai = h('div');
const map = cityMap({ onFirm: (id) => show(id), nicheName: (id) => niches.get(id)?.label || 'Other' });
const drawer = firmDrawer({ onClose: () => { if (history.state?.firm) history.back(); else show(''); } });

const tipBox = h('div', { class: 'tooltip', hidden: true });
const tip = {
  show(e, title, rows) {
    tipBox.replaceChildren(h('b', null, title), ...rows.map(([v, k]) => h('div', { class: 'row' }, h('strong', null, v), h('span', null, k))));
    tipBox.hidden = false;
    const r = e.currentTarget.getBoundingClientRect(), x = e.clientX || r.right, y = e.clientY || r.bottom;
    tipBox.style.left = `${Math.max(8, Math.min(innerWidth - tipBox.offsetWidth - 8, x + 14))}px`;
    tipBox.style.top = `${Math.max(8, Math.min(innerHeight - tipBox.offsetHeight - 8, y + 14))}px`;
  },
  hide() { tipBox.hidden = true; },
};

function paintNiches() {
  const all = [...niches.values()], n = niches.get(st.niche), w = chart.clientWidth - 2 * parseFloat(getComputedStyle(chart).paddingLeft || '0');
  tip.hide();
  if (w > 0) chart.replaceChildren(bubbles({ niches: all, counts: tally(fitting('niche'), 'niche'), picked: st.niche, w: Math.round(w), onPick: (id) => toggle('niche', id), tip }));
  side.replaceChildren(n ? nichePanel(n, data.currency || 'Kč', { onShow: () => go('list'), onClose: () => set({ niche: '' }) })
    : bestNiches(all, every, data.currency || 'Kč', { onPick: (id) => set({ niche: id }), onAll: () => { every = !every; paintNiches(); } }));
}

function paintKinds() {
  const n = tally(fitting('segment'), 'segment');
  kinds.replaceChildren(...[...RANK].reverse().map((k) => h('button', { type: 'button', class: `chip k-${k}${st.segment === k ? ' on' : ''}`, 'aria-pressed': String(st.segment === k), 'data-k': `kind:${k}`,
    title: data.segments.find((x) => x.id === k)?.what || '', onclick: () => toggle('segment', k) }, mark(k), KINDS[k].label, h('b', null, num(n.get(k) || 0)))));
}

/** Best first: the kind, then the engine's own order. Then firms to leave, those not judged, and last
 * the ones that want no customers now. */
function ranked(list) {
  const place = { first: 0, look: 1, small: 2, premium: 3, skip: 4, unknown: 5 }, at = (f) => (f.wants === 'no' ? 6 : place[f.segment]);
  return [...list].sort((a, b) => at(a) - at(b) || (b.priority || 0) - (a.priority || 0) || a.name.localeCompare(b.name));
}

function paintList(list) {
  if (!list.length) {
    cards.replaceChildren(emptyState('🔎', 'No firm fits these filters.', h('button', { type: 'button', onclick: clear }, 'Clear the filters')));
    return;
  }
  const order = ranked(list), more = Math.min(FEW, order.length - shown);
  cards.replaceChildren(h('div', { class: 'mk-list' }, order.slice(0, shown).map((f, i) => firmCard(f, niches.get(f.niche), data.agents[f.id], { href: query(f.id), open: () => show(f.id), i }))),
    ...(more > 0 ? [h('button', { type: 'button', class: 'mk-more', 'data-k': 'more', onclick: () => { shown += FEW; paintList(fitting()); } }, `Show ${num(more)} more`)] : []));
}

function paintAi() {
  const rest = fitting('ai');
  ai.replaceChildren(aiBlock({ ai: data.ai, value: st.ai, count: (v) => rest.filter((f) => TESTS.ai(f, v)).length, onPick: (v) => { set({ ai: v }); if (v) go('map'); }, whole: !KEYS.some((k) => k !== 'ai' && st[k]) }));
}

function made() {
  const src = data.sources.map((x) => h('li', null, x.url ? outLink(x.url, 'out', x.label) : h('b', null, x.label), h('span', null, cap(x.what || '')), x.date ? h('small', null, dayMonth(String(x.date))) : null));
  return h('details', { class: 'mk-how', id: 'how' }, h('summary', null, ic('right'), 'How this was made'), h('div', { class: 'mk-how-in' },
    h('section', null, h('h3', null, ic('book'), 'Sources'), h('ul', { class: 'mk-sources' }, src)),
    h('section', null, h('h3', null, ic('alert'), 'What it can’t say'), h('ul', { class: 'mk-limits' }, ['The funnel gets narrower with the square root of each number, so its small end stays visible.', ...data.limits].map((x) => h('li', null, x))))));
}

// ------------------------------------------------------------------ painting

/** Every part from one list of firms; the tapped button keeps the focus. */
function paint() {
  const key = document.activeElement?.getAttribute('data-k'), list = fitting();
  if (search.value !== st.q && document.activeElement !== search) search.value = st.q;
  paintBar(list);
  paintNiches();
  paintKinds();
  map.show(list);
  paintList(list);
  paintAi();
  if (key && !document.activeElement?.getAttribute('data-k')) /** @type {HTMLElement | null} */ ($('view').querySelector(`[data-k="${CSS.escape(key)}"]`))?.focus({ preventScroll: true });
}

/** Opens a firm's panel ('' closes it). The phone's back button closes it too. */
function show(id, push = true) {
  const f = firms.find((x) => x.id === id);
  firm = f ? id : '';
  if (push && f) history[history.state?.firm ? 'replaceState' : 'pushState']({ firm: true }, '', query()); else remember();
  map.ring(firm);
  if (f) drawer.open(f, niches.get(f.niche), data.city); else drawer.close();
}

function build() {
  $('view').replaceChildren(hero(), bar,
    section('niches', 'Which niche to sell to', h('div', { class: 'mk-two' }, chart, side)),
    section('map', 'Where they are', kinds, map.el),
    section('list', 'Who to approach', cards),
    section('ai', 'Already built with AI', ai), made());
  for (const x of $('view').querySelectorAll('.mk-sec')) seen.observe(x);
  countUp($('funnel'));
  document.body.append(drawer.el, tipBox);
  const top = /** @type {HTMLElement} */ (document.querySelector('.top'));  // the bar sticks under the header where that one sticks
  const under = () => document.documentElement.style.setProperty('--mk-top', getComputedStyle(top).position === 'sticky' ? `${top.offsetHeight}px` : '0px');
  new ResizeObserver(under).observe(top);
  let wide = 0;
  new ResizeObserver(() => { if (chart.clientWidth !== wide) { wide = chart.clientWidth; paintNiches(); } }).observe(chart);
}

function nothing() {
  $('view').replaceChildren(emptyState('🗺️', 'No market map yet.', 'It shows here once the site scorer has written one into the brain.'));
}

async function load() {
  try {
    const x = await api('/api/market');
    showError(null);
    if (!x.city) return nothing();
    data = x;
    niches = new Map(x.niches.map((n) => [n.id, n]));
    firms = x.firms.map((row) => {
      const f = Object.fromEntries(x.cols.map((c, i) => [c, row[i]]));
      return { ...f, segment: KINDS[f.segment] ? f.segment : 'unknown', find: fold(`${f.name} ${f.host || ''} ${f.district || ''} ${niches.get(f.niche)?.label || ''}`) };
    });
    recall();
    build();
    map.setBase(null, firms);
    paint();
    if (x.base) void api('/api/market/base').then((b) => { map.setBase(b, firms); map.show(fitting()); if (st.district) map.focus(fitting()); }).catch(() => {});  // the pins stand without it
    if (firm) show(firm, false);
  } catch (e) {
    $('view').replaceChildren();
    showError(e);
  }
}

addEventListener('popstate', () => { if (!data) return; recall(); paint(); show(firm, false); });
document.addEventListener('pointerdown', (e) => { if (open && !bar.contains(/** @type {Node} */ (e.target))) { open = ''; paintBar(fitting()); } });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && open) { open = ''; paintBar(fitting()); } });
void load();
