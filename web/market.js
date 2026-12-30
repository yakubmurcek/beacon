// Market (/market): who in one city could want a new website, who already has an AI-built one, which niches pay, and whom
// to approach first. Reads GET /api/market once (hub/marketmap.py; the numbers come from the brain, never from here) and
// filters in the browser. One screen to work in: the filters on top, the firms on the left all the time, and on the right
// a picture of the same firms (niches, map, funnel, what they are built with) that filters them; a firm opens over it.
// Every city the brain has a file for is a button on top; another city is another page load (?city=).
import { $, api, dayMonth, emptyState, h, num, showError } from './shared.js';
import { bestNiches, bubbles, builtBlock, byTargets, countUp, funnel, nichePanel, SOLID } from './market-charts.js';
import { firmPanel } from './market-firm.js';
import { firmList, SORTS } from './market-list.js';
import { cityMap } from './market-map.js';
import { AI, at, cap, hue, ic, KINDS, mark, marketUrl, nicheIcon, OLD, outLink, RANK, SLOW, STATES, UGLY } from './market-parts.js';

const TABS = { niches: ['store', 'Niches'], map: ['pin', 'Map'], funnel: ['funnel', 'Funnel'], built: ['wrench', 'Built with'], sources: ['book', 'Sources'] };
/** @type {any} */ let data = null;
/** @type {any[]} */ let firms = [];
/** @type {Map<string, any>} */ let niches = new Map();
const EMPTY = { niche: '', segment: '', district: '', state: '', ai: '', ads: '', stale: '', builder: '', ugly: '', slow: '', old: '', q: '' };
const KEYS = Object.keys(EMPTY);
/** @type {Record<string, string>} */ const st = { ...EMPTY };
let firm = '', open = '', tab = 'niches', sort = 'best';

const fold = (text) => String(text || '').normalize('NFD').replaceAll(/[\u0300-\u036f]/g, '').toLowerCase();

// ------------------------------------------------------------------ the filters

const TESTS = {
  niche: (f, v) => f.niche === v,
  segment: (f, v) => f.segment === v,
  district: (f, v) => f.district === v,
  state: (f, v) => (f.state || 'unknown') === v,
  ads: (f) => Boolean(f.ads),
  stale: (f) => Boolean(f.stale),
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
  district: { icon: 'pin', name: 'District', word: (v) => v,
    options: (n) => [...new Set(firms.map((f) => f.district).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'en', { numeric: true })).map((d) => ({ v: d, label: d, n: n.get(d) })) },
  state: { icon: 'globe', name: 'Website', word: (v) => STATES[v] || v, options: (n) => Object.entries(STATES).map(([v, label]) => ({ v, label, n: n.get(v) })) },
};

/** A filter that is only on or off: its icon, its word. @type {[string, string, string][]} */
const FLAGS = [['ugly', 'eye', 'Looks bad'], ['slow', 'bolt', 'Slow'], ['old', 'clock', 'Old'], ['ads', 'megaphone', 'Set up for ads'], ['stale', 'calendar', 'Outdated hours']];

/** Changes the filters and paints. @param {Record<string, string>} change */
function set(change, { keep = false } = {}) {
  Object.assign(st, change);
  if (!keep) open = '';
  remember();
  paint();
  if ('district' in change || !filtered()) map.focus(st.district ? fitting() : []);
}
const toggle = (key, v) => set({ [key]: st[key] === v ? '' : v });

function query(id = firm) {
  const q = new URLSearchParams(KEYS.filter((k) => st[k]).map((k) => [k, st[k]]));
  if (at.city !== data.cities[0].slug) q.set('city', at.city);
  if (tab !== 'niches') q.set('tab', tab);
  if (sort !== 'best') q.set('sort', sort);
  if (id) q.set('firm', id);
  return `${location.pathname}${q.size ? `?${q}` : ''}`;
}
const remember = () => history.replaceState(history.state, '', query());
function recall() {
  const q = new URLSearchParams(location.search);
  for (const k of KEYS) st[k] = q.get(k) || '';
  firm = q.get('firm') || '';
  tab = Object.hasOwn(TABS, q.get('tab') || '') ? String(q.get('tab')) : 'niches';
  sort = Object.hasOwn(SORTS, q.get('sort') || '') ? String(q.get('sort')) : 'best';
}

// ------------------------------------------------------------------ the bar

const search = /** @type {HTMLInputElement} */ (h('input', { type: 'search', class: 'mk-search', placeholder: 'Find a firm', 'aria-label': 'Find a firm', enterkeyhint: 'search',
  oninput: () => { clearTimeout(typing); typing = setTimeout(() => set({ q: search.value }, { keep: true }), 120); } }));
/** @type {any} */ let typing;
const pills = h('div', { class: 'mk-pills' }), kinds = h('div', { class: 'mk-kinds', role: 'group', 'aria-label': 'Kinds of firm' }), drop = h('div', { class: 'mk-drop', id: 'mk-drop', hidden: true });
const bar = h('div', { class: 'mk-bar', id: 'filters' }, h('div', { class: 'mk-bar-in' }, h('label', { class: 'mk-find' }, ic('search'), search), pills), kinds, drop);

function paintBar() {
  const pill = (k) => {
    const d = DIMS[k];
    return h('button', { type: 'button', class: `mk-pill${st[k] ? ' set' : ''}${open === k ? ' open' : ''}`, 'aria-expanded': String(open === k), 'aria-controls': 'mk-drop', 'data-k': `dim:${k}`,
      onclick: () => { open = open === k ? '' : k; paintBar(); } }, ic(d.icon), st[k] ? d.word(st[k]) : d.name, ic('down'));
  };
  const flag = ([k, icon, name]) => {
    const n = fitting(k).filter((f) => TESTS[k](f, '1')).length;
    return n || st[k] ? h('button', { type: 'button', class: `mk-pill${st[k] ? ' set' : ''}`, 'aria-pressed': String(Boolean(st[k])), 'data-k': `dim:${k}`, onclick: () => toggle(k, '1') }, ic(icon), name, h('b', null, num(n))) : null;
  };
  const picked = [st.builder ? ['builder', 'wrench', st.builder] : null, st.ai ? ['ai', 'spark', AI[st.ai] ? `AI: ${AI[st.ai]}` : st.ai.replace('tool:', '')] : null].filter((x) => x != null);
  pills.replaceChildren(...[...Object.keys(DIMS).map(pill), ...FLAGS.map(flag), ...picked.map(([k, icon, word]) => h('button', { type: 'button', class: 'mk-pill set', 'data-k': `dim:${k}`, onclick: () => set({ [k]: '' }) }, ic(icon), word, ic('cross'))),
    filtered() ? h('button', { type: 'button', class: 'mk-pill clear', 'data-k': 'clear', onclick: clear }, ic('cross'), 'Clear') : null].filter((x) => x != null));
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

const names = (list) => list.flatMap((n, i) => [i ? (i === list.length - 1 ? ' and ' : ', ') : '', h('a', { class: 'mk-name', style: hue(n), href: `?niche=${encodeURIComponent(n.id)}`, onclick: (e) => { e.preventDefault(); show(''); set({ niche: n.id }); } }, n.label)]);

function hero() {
  const top = [...niches.values()].sort(byTargets).filter((n) => n.first >= SOLID).slice(0, 3);
  return h('header', { class: 'mk-hero', id: 'hero' }, h('h1', null, top.length ? ['Start with ', ...names(top)] : `The website market of ${data.city}`),
    data.cities.length > 1 ? h('nav', { class: 'mk-cities', 'aria-label': 'City' }, data.cities.map((c) => h('a', { href: `?${new URLSearchParams({ city: c.slug, ...(tab === 'niches' ? {} : { tab }) })}`, 'aria-current': c.slug === at.city ? 'page' : null }, c.city, h('b', null, num(c.firms)))))
      : h('p', { class: 'mk-over' }, ic('pin'), `${data.city} · ${dayMonth(String(data.made))}`));
}

const map = cityMap({ onFirm: (id) => show(id), nicheName: (id) => niches.get(id)?.label || 'Other', onDistrict: (name) => toggle('district', name) });
const list = firmList({ onOpen: (id) => show(id), onSort: (key) => { sort = key; remember(); list.show(fitting(), sort); list.mark(firm); }, href: (id) => query(id), niche: (id) => niches.get(id), agent: (id) => data.agents[id],
  empty: () => emptyState('🔎', 'No firm fits these filters.', h('button', { type: 'button', onclick: clear }, 'Clear the filters')) });
const panel = firmPanel({ onClose: () => { if (history.state?.firm) history.back(); else show(''); }, onStep: (by) => { const id = list.next(by); if (id) show(id); }, where: () => list.where() });

/** The right side: one picture at a time, each filling the same room. */
const chart = h('div', { class: 'mk-chart' }), strip = h('div'), nicheBox = h('div', { class: 'mk-nichebox', hidden: true }), built = h('div', { class: 'mk-view-scroll' }), funnelBox = h('div', { class: 'mk-view-scroll' }), sources = h('div', { class: 'mk-view-scroll' });
/** @type {Record<string, HTMLElement>} */
const views = { niches: h('div', { class: 'mk-view mk-niches' }, chart, strip, nicheBox), map: h('div', { class: 'mk-view' }, map.el), funnel: h('div', { class: 'mk-view' }, funnelBox), built: h('div', { class: 'mk-view' }, built), sources: h('div', { class: 'mk-view' }, sources) };
const tabs = h('div', { class: 'mk-tabs', role: 'tablist', 'aria-label': 'Picture of the market' });

function turn(to) {
  const fresh = to !== tab;
  tab = to;
  tabs.replaceChildren(...Object.entries(TABS).map(([k, [icon, word]]) => h('button', { type: 'button', role: 'tab', id: `tab-${k}`, 'aria-selected': String(k === tab), 'aria-controls': `view-${k}`, tabindex: k === tab ? 0 : -1, 'data-k': `tab:${k}`,
    onclick: () => { show(''); turn(k); remember(); },
    onkeydown: (e) => {
      const by = { ArrowRight: 1, ArrowLeft: -1 }[e.key], keys = Object.keys(TABS);
      if (!by) return;
      e.preventDefault(); show(''); turn(keys[(keys.indexOf(k) + by + keys.length) % keys.length]); remember(); $(`tab-${tab}`)?.focus();
    } }, ic(icon), word)));
  for (const [k, el] of Object.entries(views)) el.hidden = k !== tab;
  if (fresh && to === 'funnel') countUp(funnelBox);
  if (to === 'niches') paintNiches();
  if (to === 'built') paintBuilt();
}

const tipBox = h('div', { class: 'tooltip mk-tip', hidden: true });
const tip = {
  show(e, title, rows, note = '') {
    tipBox.replaceChildren(h('b', null, title), ...rows.map(([v, k]) => h('div', { class: 'row' }, h('strong', null, v), h('span', null, k))), ...(note ? [h('p', { class: 'mk-tipnote' }, note)] : []));
    tipBox.hidden = false;
    const r = e.currentTarget.getBoundingClientRect(), x = e.clientX || r.right, y = e.clientY || r.bottom;
    tipBox.style.left = `${Math.max(8, Math.min(innerWidth - tipBox.offsetWidth - 8, x + 14))}px`;
    tipBox.style.top = `${Math.max(8, Math.min(innerHeight - tipBox.offsetHeight - 8, y + 14))}px`;
  },
  hide() { tipBox.hidden = true; },
};

function paintNiches() {
  const all = [...niches.values()], n = niches.get(st.niche), w = chart.clientWidth, hgt = chart.clientHeight, money = data.currency || 'Kč', pick = (id) => toggle('niche', id);
  tip.hide();
  strip.replaceChildren(bestNiches(all, st.niche, money, pick));
  if (w > 0 && hgt > 0) chart.replaceChildren(bubbles({ niches: all, counts: tally(fitting('niche'), 'niche'), picked: st.niche, w, hgt, currency: money, onPick: pick, tip }));
  nicheBox.hidden = !n;
  nicheBox.replaceChildren(...(n ? [nichePanel(n, money, { onClose: () => set({ niche: '' }) })] : []));
}

function paintBuilt() {
  const rest = fitting('builder'), n = tally(rest.filter((f) => f.state === 'works' || f.state === 'free'), 'builder'), unknown = n.get(undefined) || n.get(null) || 0, ais = fitting('ai');
  n.delete(undefined);
  n.delete(null);
  built.replaceChildren(builtBlock({ builders: [...n].sort((a, b) => b[1] - a[1]), unknown, ai: data.ai, st, count: (k, v) => ais.filter((f) => TESTS[k](f, v)).length, onPick: (k, v) => set({ [k]: v }), whole: !filtered() }));
}

function paintKinds() {
  const n = tally(fitting('segment'), 'segment');
  kinds.replaceChildren(...[...RANK].reverse().map((k) => h('button', { type: 'button', class: `chip k-${k}${st.segment === k ? ' on' : ''}`, 'aria-pressed': String(st.segment === k), 'data-k': `kind:${k}`,
    title: data.segments.find((x) => x.id === k)?.what || '', onclick: () => toggle('segment', k) }, mark(k), KINDS[k].label, h('b', null, num(n.get(k) || 0)))));
}

function made() {
  const src = data.sources.map((x) => h('li', null, x.url ? outLink(x.url, 'out', x.label) : h('b', null, x.label), h('span', null, cap(x.what || '')), x.date ? h('small', null, dayMonth(String(x.date))) : null));
  return h('div', { class: 'mk-how' }, h('section', null, h('h3', null, ic('book'), 'Where it comes from'), h('ul', { class: 'mk-sources' }, src)),
    h('section', null, h('h3', null, ic('alert'), 'What it can’t say'), h('ul', { class: 'mk-limits' }, [...LIMITS, ...data.limits].map((x) => h('li', null, x)))));
}
/** What this page itself adds or draws in its own way. */
const LIMITS = ['The funnel gets narrower with the square root of each number, so its small end stays visible.',
  'Niches that lie close together are drawn further apart: more money is always further right, but not to scale.',
  '“Looks” is an AI’s eye on two screenshots, scored twice without knowing the first score. Where the two disagreed there is no score.',
  '“To load” is the time until something shows, on a phone with a slow connection, the middle of three tries.',
  '“Untouched” is the year in the site’s footer. Most footers renew themselves, so a site without it can be old too.'];

// ------------------------------------------------------------------ painting

/** Every part from one list of firms; the tapped button keeps the focus. */
function paint() {
  const key = document.activeElement?.getAttribute('data-k'), now = fitting();
  if (search.value !== st.q && document.activeElement !== search) search.value = st.q;
  paintBar();
  paintKinds();
  if (tab === 'niches') paintNiches();
  if (tab === 'built') paintBuilt();
  map.show(now);
  list.show(now, sort);
  list.mark(firm);
  if (key && !document.activeElement?.getAttribute('data-k')) /** @type {HTMLElement | null} */ ($('view').querySelector(`[data-k="${CSS.escape(key)}"]`))?.focus({ preventScroll: true });
}

/** Opens a firm over the picture ('' closes it). The phone's back button closes it too. */
function show(id, push = true) {
  const f = firms.find((x) => x.id === id);
  if (!f && !firm && push) return;
  firm = f ? id : '';
  if (push && f) history[history.state?.firm ? 'replaceState' : 'pushState']({ firm: true }, '', query()); else if (push) history.replaceState(null, '', query()); else remember();
  list.mark(firm);
  if (f) panel.open(f, niches.get(f.niche), data.city); else panel.close();
  map.ring(firm, { right: panel.width() });
}

function build() {
  for (const [k, el] of Object.entries(views)) { el.id = `view-${k}`; el.setAttribute('role', 'tabpanel'); el.setAttribute('aria-labelledby', `tab-${k}`); }
  const only = (change) => { search.value = ''; set({ ...EMPTY, ...change }); };
  funnelBox.replaceChildren(funnel(data.funnel, { shows: { listed: { word: 'Show all of them', go: () => only({}) }, first: { word: 'Show them in the list', go: () => only({ segment: 'first' }) } } }));
  sources.replaceChildren(made());
  $('view').replaceChildren(hero(), bar, h('div', { class: 'mk-work' }, list.el, h('section', { class: 'mk-stage', 'aria-label': 'Picture of the market' }, tabs, h('div', { class: 'mk-views' }, Object.values(views)), panel.el)));
  document.body.append(tipBox);
  const top = /** @type {HTMLElement} */ (document.querySelector('.top'));
  const under = () => document.documentElement.style.setProperty('--mk-head', `${top.offsetHeight}px`);
  new ResizeObserver(under).observe(top);
  under();
  turn(tab);
  let was = '';
  new ResizeObserver(() => { const now = `${chart.clientWidth}x${chart.clientHeight}`; if (now !== was) { was = now; if (tab === 'niches') paintNiches(); } }).observe(chart);
}

function nothing() {
  $('view').replaceChildren(emptyState('🗺️', 'No market map yet.', 'It shows here once the site scorer has written one into the brain.'));
}

async function load() {
  try {
    const x = await api(`/api/market?${new URLSearchParams({ city: new URLSearchParams(location.search).get('city') || '' })}`);
    showError(null);
    if (!x.city) return nothing();
    data = x;
    at.city = x.slug;
    niches = new Map(x.niches.map((n) => [n.id, n]));
    firms = x.firms.map((row) => {
      const f = Object.fromEntries(x.cols.map((c, i) => [c, row[i]]));
      return { ...f, segment: KINDS[f.segment] ? f.segment : 'unknown', find: fold(`${f.name} ${f.host || ''} ${f.district || ''} ${niches.get(f.niche)?.label || ''}`) };
    });
    recall();
    build();
    map.setBase(null, firms);
    paint();
    if (x.base) void api(marketUrl('base')).then((b) => { map.setBase(b, firms); map.show(fitting()); if (st.district) map.focus(fitting()); }).catch(() => {});  // the pins stand without it
    if (firm) show(firm, false);
  } catch (e) {
    $('view').replaceChildren();
    showError(e);
  }
}

addEventListener('popstate', () => { if (!data) return; const was = tab; recall(); if (tab !== was) turn(tab); paint(); show(firm, false); });
document.addEventListener('pointerdown', (e) => { if (open && !bar.contains(/** @type {Node} */ (e.target))) { open = ''; paintBar(); } });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && open) { open = ''; paintBar(); } });
void load();
