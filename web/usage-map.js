// Usage map (task 2496): how he uses Beacon itself. Every part of every page from /ux-map.json, how often it was on
// his screen and how often he tapped it, phone and desktop apart, and whether the collector (web/ux.js) is working.
// Read-only: nothing here changes a page. Later layers (proposals, the change history with Undo) build on this.
import { $, ago, dayMonth, emptyState, h, keepFresh, num, signedOut, snap } from './shared.js';
import { GROUPS, PAGES } from './nav-pages.js';

const st = { device: 'phone', days: 14, show: 'all', data: null };
const FIRST = { ...st };  // the choice the page opens with: its numbers are the ones kept for the next visit
const DEVICES = [['phone', '📱', 'Phone'], ['desktop', '🖥️', 'Desktop'], ['all', '🔀', 'Both']];
const RANGES = [[7, '7 days'], [14, '14 days'], [30, '30 days']];
/** @type {[string, string, (p: any) => boolean][]} */
const SHOW = [
  ['all', 'All parts', () => true],
  ['unused', 'On screen, never tapped', (p) => p.seen > 0 && !p.taps && !LOOK_ONLY.includes(p.kind)],
  ['unseen', 'Never on screen', (p) => !p.seen],
  ['used', 'Tapped', (p) => p.taps > 0],
  ['struggle', 'Struggles', (p) => p.rage + p.dead > 0],
];
const LOOK_ONLY = ['card', 'list'];  // parts there is nothing to tap on, so "never tapped" says nothing about them
const UNCOUNTED = /^\/(budget|lighthouse)/;  // Money and Lighthouse do not report their use yet
/** Folds he opened or closed by hand: the minute's refresh leaves them as they are. @type {Map<string, boolean>} */
const folds = new Map();
const kept = (key, open) => ({ open: folds.get(key) ?? open, ontoggle: (e) => folds.set(key, e.currentTarget.open) });
const pageInfo = (id) => PAGES.find((p) => p.id === id) || { id, label: id === 'shell' ? 'On every page' : id, group: '' };
const icon = (group) => {
  const g = GROUPS.find((x) => x.key === group);
  return g ? h('span', { class: 'pg-ic', 'aria-hidden': 'true', html: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${g.icon}</svg>` })
    : h('span', { class: 'pg-ic', 'aria-hidden': 'true' }, '✨');
};
const plural = (n, w) => `${num(n)} ${w}${n === 1 ? '' : 's'}`;
const mins = (ms) => ms < 60000 ? `${Math.round(ms / 1000)} s` : ms < 3600000 ? `${Math.round(ms / 60000)} min` : `${num(ms / 3600000, 1)} h`;

async function load() {
  try {
    const dev = st.device === 'all' ? '' : `&device=${st.device}`;
    const r = await fetch(`/api/ux?days=${st.days}${dev}`, { cache: 'no-store' });
    if (r.status === 401) signedOut();
    if (!r.ok) throw new Error(r.status === 401 ? 'Open this from your own device: the numbers are yours only.' : `The hub answered ${r.status}`);
    st.data = await r.json();
    $('error').hidden = true;
    if (st.device === FIRST.device && st.days === FIRST.days) snap.set('usage-map', st.data);
    render();
  } catch (e) {
    $('error').textContent = e.message;
    $('error').hidden = false;
  }
}

function chips(items, cur, pick) {
  return h('div', { class: 'filters' }, items.map(([k, ...rest]) => h('button', {
    type: 'button', class: `chip${k === cur ? ' on' : ''}`, 'aria-pressed': String(k === cur), onclick: () => pick(k),
  }, rest.map((x) => typeof x === 'string' ? h('span', null, x) : x))));
}

function health(d) {
  const x = d.health;
  const tone = x.state === 'ok' ? 'fresh' : x.state === 'quiet' ? 'stale' : 'dead';
  const said = x.state === 'ok' ? `Collecting: ${num(x.events_24h)} events in the last 24 h`
    : x.state === 'quiet' ? 'Nothing came in for over a day' : 'No events yet: open any Beacon page on your phone';
  const devs = Object.entries(x.devices_24h || {}).map(([k, n]) => `${k === 'phone' ? '📱' : '🖥️'} ${num(n)}`).join(' · ');
  // one line says whether to trust the page; how it is counted is one tap away
  return h('details', { class: 'health panel', ...kept('health', false) },
    h('summary', { class: 'hl' }, h('span', { class: `dot ${tone}` }), h('b', null, said), h('span', { class: 'how muted' }, 'How it counts')),
    h('p', { class: 'muted' }, 'Kept fresh by: your own taps and scrolling on Beacon pages (no job, nothing scheduled). ',
      x.last_at ? `Last event ${ago(x.last_at)}` : '', devs ? ` · ${devs}` : '',
      x.since ? ` · collecting since ${dayMonth(x.since)}` : ''),
    h('p', { class: 'muted small' }, 'Counts only your own device (an agent\'s screenshots and the TV wall are left out). ',
      'Money and Lighthouse pages are not covered yet. “On screen” means at least half of the part was visible, not that you read it.'));
}

function tiles(d) {
  const views = d.pages.reduce((a, p) => a + p.views, 0), ms = d.pages.reduce((a, p) => a + p.ms, 0);
  const struggles = d.pages.reduce((a, p) => a + p.rage + p.dead, 0) + d.search_misses.reduce((a, m) => a + m.n, 0);
  const unused = d.parts.filter((p) => p.seen >= 20 && !p.taps && !LOOK_ONLY.includes(p.kind)).length;
  const tile = (ic, k, v, s, cls) => h('div', { class: `tile ${cls || ''}` },
    h('div', { class: 'k' }, h('span', { class: 'ic', 'aria-hidden': 'true' }, ic), k), h('div', { class: 'v' }, v), h('div', { class: 's' }, s));
  return h('section', { class: 'tiles' },
    tile('📄', 'Pages opened', num(views), `in ${d.days} days`),
    tile('⏱️', 'Time in Beacon', mins(ms), 'while the page was in front of you'),
    tile('😤', 'Struggles', num(struggles), 'angry taps, taps that did nothing, searches that found nothing', struggles ? 'hot' : ''),
    tile('💤', 'Never tapped', num(unused), 'controls on screen 20+ times, never used'));
}

// The pages of the nav he never opened in this range: what could leave it.
function unopened(d) {
  const seen = new Set(d.pages.map((p) => pageId(p.page)));
  const left = PAGES.filter((p) => p.href && !UNCOUNTED.test(p.href) && !seen.has(p.id) && !seen.has(pageId(p.href)));
  if (!d.pages.length || !left.length) return null;
  return h('div', { class: 'never' }, h('span', { class: 'muted' }, `Never opened in ${d.days} days${st.device === 'all' ? '' : ` on the ${st.device}`}`),
    left.map((p) => h('a', { class: 'chip', href: p.href }, icon(p.group), p.label)));
}

const pageId = (path) => path.replace(/^\//, '').split(/[/#]/)[0] || 'team';

function pages(d) {
  const max = Math.max(1, ...d.pages.map((p) => p.views));
  const rows = d.pages.slice(0, 16).map((p) => {
    const info = pageInfo(pageId(p.page));
    const sub = p.page.includes('#') ? ` ${p.page.slice(p.page.indexOf('#'))}` : '';
    return h('div', { class: 'pg' },
      h('div', { class: 'pg-name' }, icon(info.group), h('a', { href: p.page }, info.label + sub)),
      h('div', { class: 'pg-bar' }, h('span', { style: `width:${Math.max(2, (p.views / max) * 100)}%` }, h('b', null, `${num(p.views)}×`))),
      h('div', { class: 'pg-meta muted' }, `${mins(p.ms)} · ${plural(p.active_days, 'day')}`,
        p.depth != null ? ` · scrolled ${p.depth}%` : '', p.quick_backs ? ` · left fast ${p.quick_backs}×` : '', p.rage ? ` · ${plural(p.rage, 'angry tap')}` : '', p.dead ? ` · ${p.dead} ${p.dead === 1 ? 'tap' : 'taps'} did nothing` : ''));
  });
  return h('section', { class: 'panel' }, h('div', { class: 'row' }, h('h2', null, 'Pages you open'),
    h('span', { class: 'muted' }, 'how often, how long, how far down')),
  rows.length ? h('div', { class: 'pgs' }, rows) : emptyState('📄', 'No page opened yet in this range.'), unopened(d));
}

function partRow(p, maxSeen) {
  const tone = !p.seen ? 'unseen' : p.taps ? 'used' : 'idle';
  const word = !p.seen ? 'never on screen' : `on screen ${num(p.seen)}×`;
  return h('div', { class: `part ${tone}` },
    h('div', { class: 'part-name' }, h('span', { class: 'part-ic', 'aria-hidden': 'true' }, !p.seen ? '🫥' : p.taps ? '👆' : '👀'),
      h('b', null, p.label || p.id)),
    h('div', { class: 'part-bar' }, h('span', { class: 'seen', style: `width:${p.seen ? Math.max(3, (p.seen / maxSeen) * 100) : 0}%` }),
      h('em', null, `${word} · tapped ${num(p.taps)}×`)),
    h('div', { class: 'part-meta muted' },
      p.share != null ? `${Math.round(p.share * 100)}% of the screen` : '',
      p.hovers ? ` · mouse rested ${p.hovers}×` : '',
      p.rage ? ` · ${plural(p.rage, 'angry tap')}` : '', p.dead ? ` · ${p.dead} ${p.dead === 1 ? 'tap' : 'taps'} did nothing` : ''));
}

// A page's parts at a glance, on its fold: tapped, only seen, never on screen. A card with nothing to tap counts only once tapped.
function split(list, matching) {
  const all = list.filter((p) => p.taps > 0 || !LOOK_ONLY.includes(p.kind));
  const tapped = all.filter((p) => p.taps > 0).length, unseen = all.filter((p) => !p.seen && !p.taps).length;
  const piece = (cls, n) => n ? h('i', { class: cls, style: `flex:${n}` }) : null;
  return [h('span', { class: 'split', 'aria-hidden': 'true' }, piece('used', tapped), piece('idle', all.length - tapped - unseen), piece('unseen', unseen)),
    h('span', { class: 'muted split-n' }, [matching == null ? '' : `${num(matching)} here · `, all.length ? `${num(tapped)} of ${num(all.length)} tapped` : 'nothing to tap',
      unseen ? ` · ${num(unseen)} never on screen` : ''].join(''))];
}

function parts(d) {
  const keep = (SHOW.find((x) => x[0] === st.show) || SHOW[0])[2];
  const counts = Object.fromEntries(SHOW.map(([k, , f]) => [k, d.parts.filter(f).length]));
  const shown = d.parts.filter(keep);
  const maxSeen = Math.max(1, ...d.parts.map((p) => p.seen));
  const byPage = new Map();
  for (const p of shown) { const k = p.page || '?'; if (!byPage.has(k)) byPage.set(k, []); byPage.get(k).push(p); }
  const order = [...byPage.keys()].sort((a, b) => (a === 'shell' ? -1 : b === 'shell' ? 1 : PAGES.findIndex((p) => p.id === a) - PAGES.findIndex((p) => p.id === b)));
  return h('section', { class: 'panel' },
    h('div', { class: 'row' }, h('h2', null, 'Every part of every page'), h('span', { class: 'muted' }, `${d.parts.length} parts mapped`)),
    h('div', { class: 'key muted' }, [['used', 'Tapped'], ['idle', 'On screen only'], ['unseen', 'Never on screen']].map(([c, w]) => h('span', null, h('i', { class: c }), w))),
    chips(SHOW.map(([k, label]) => [k, label, h('b', null, String(counts[k]))]), st.show, (k) => { st.show = k; render(); }),
    shown.length ? order.map((pg) => {
      // one folded block per page, its counts on the fold: 198 parts open at once would be a 16 000 px phone page
      const info = pageInfo(pg), list = byPage.get(pg), all = d.parts.filter((p) => (p.page || '?') === pg);
      return h('details', { class: 'pg-parts', ...kept(`${st.show}/${pg}`, st.show !== 'all' || order.length === 1) },
        h('summary', null, icon(info.group), h('b', null, info.label),
          split(all, st.show === 'all' ? null : list.length)),
        list.sort((a, b) => b.seen - a.seen).map((p) => partRow(p, maxSeen)));
    }) : emptyState('✨', d.parts.length ? 'No part fits this filter.' : 'The map of page parts is empty.'));
}

function gaps(d) {
  const blocks = [];
  if (d.search_misses.length) {
    blocks.push(h('section', { class: 'panel' }, h('div', { class: 'row' }, h('h2', null, 'Searches that found nothing'),
      h('span', { class: 'muted' }, 'what you looked for with ⌘K and did not open')),
    h('div', { class: 'cloud' }, d.search_misses.map((m) => h('span', { class: 'chip' }, `🔎 ${m.q}`, m.n > 1 ? h('b', null, ` ${m.n}×`) : null)))));
  }
  if (d.unnamed_taps.length) {
    blocks.push(h('section', { class: 'panel' }, h('div', { class: 'row' }, h('h2', null, 'Taps outside any named part'),
      h('span', { class: 'muted' }, 'parts the map does not name yet')),
    h('div', { class: 'list' }, d.unnamed_taps.slice(0, 12).map((t) => h('div', { class: 'gap' },
      h('span', { class: 'chip' }, t.page), h('span', null, t.what), h('b', null, `${t.n}×`))))));
  }
  return blocks;
}

function render() {
  const d = st.data;
  if (!d) return;
  $('view').replaceChildren(
    h('div', { class: 'head' }, h('h1', null, 'How you use Beacon'),
      h('p', { class: 'muted' }, 'How often each part was on your screen, and how often you tapped it.')),
    h('div', { class: 'pickers' }, chips(DEVICES, st.device, (k) => { st.device = k; void load(); }),
      chips(RANGES, st.days, (k) => { st.days = k; void load(); })),
    health(d), tiles(d), pages(d), parts(d), ...gaps(d));
}

st.data = snap.get('usage-map');
try { render(); } catch { st.data = null; }  // an old shape: wait for the hub
keepFresh(load, 60000);
void load();
