// Workflows (/map): every automation in the workflow registry as a sky of constellations, one per group (Agents, Brain,
// Apps, ...), each in its own colour. A dot is one automation, a line a real hand-off (one names the other, or a
// pipeline runs one after the other: hub/featuremap.py handoffs). Tap a group: the sky zooms into it and its jobs list
// on the right, as stars or as cards in columns by what they do; tap a job: the sky gives way to its steps as one live
// line (takes in, does, gives you: hub/plainwords.py) and the panel says how it is doing, what you get and how it
// works, each step in plain words. Tap the empty stage or Escape to go back one level.
// Data: GET /api/automations (the registry joined with what the machines report) and /api/machines for the logos.
import { $, ago, api, emptyState, h, keepFresh, s, snap } from './shared.js';
import { LOGO } from './logos.js';
import { osOf } from './machines-words.js';

const CALM = matchMedia('(prefers-reduced-motion: reduce)');
const PHONE = 760;
const SKY_W = 1300, SKY_H = 430, SIDE_W = 380;

// where each group sits on the sky; a group the registry adds later takes the next free slot
const SLOT = { agents: [150, 200], brain: [427, 112], apps: [691, 100], home: [1151, 112], backup: [433, 318], work: [650, 300],
  watch: [928, 222], clean: [1150, 330] };
const SPARE = [[928, 392], [170, 392], [1150, 400], [691, 400]];
const TONE = { agents: 'cyan', brain: 'violet', apps: 'pink', home: 'orange', backup: 'blue', work: 'yellow', watch: 'green', clean: 'lime' };
const SPARE_TONE = ['teal', 'sky', 'rose'];
const ICON = {
  agents: 'M12 8V4H8M4 8h16v12H4zM2 14h2M20 14h2M9 13v2M15 13v2',
  brain: 'M12 5a3 3 0 1 0-5.997.125 4 4 0 0 0-2.526 5.77 4 4 0 0 0 .556 6.588A4 4 0 1 0 12 18zM12 5a3 3 0 1 1 5.997.125 4 4 0 0 1 2.526 5.77 4 4 0 0 1-.556 6.588A4 4 0 1 1 12 18zM12 5v13',
  work: 'M3 7h18v13H3zM8 7V4h8v3M3 13h18',
  apps: 'M7 2h10v20H7zM11 18h2',
  backup: 'M2 12h20M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11zM6 16h.01M10 16h.01',
  watch: 'M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 1 0 0-6',
  home: 'M3 10 12 3l9 7v11H3zM9 21v-6h6v6',
  clean: 'M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9zM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8z',
  other: 'M12 2a10 10 0 1 0 0 20 10 10 0 1 0 0-20',
};
const UI = {
  stars: 'M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z',
  cards: 'M3 4h7v7H3zM14 4h7v7h-7zM3 15h7v5H3zM14 15h7v5h-7z',
  close: 'M6 6l12 12M18 6L6 18',
  back: 'M15 18l-6-6 6-6',
  chev: 'M9 18l6-6-6-6',
  clock: 'M12 7v5l3 2M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18',
  steps: 'M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01',
  why: 'M9 18h6M10 22h4M12 2a7 7 0 0 0-4 12.7V17h8v-2.3A7 7 0 0 0 12 2z',
  gift: 'M21 16V8l-9-5-9 5v8l9 5zM3.3 7 12 12l8.7-5M12 22V12',
};
// a step's picture, by the name hub/plainwords.py gives it
const STEP = {
  ai: UI.stars,
  bell: 'M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 0 1-3.4 0',
  mic: 'M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3zM19 10v2a7 7 0 0 1-14 0v-2M12 19v3',
  git: 'M6 3v12M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM18 9a9 9 0 0 1-9 9',
  sync: 'M21 12a9 9 0 0 1-15 6.7L3 16M3 12a9 9 0 0 1 15-6.7L21 8M21 3v5h-5M3 21v-5h5',
  web: 'M12 2a10 10 0 1 0 0 20 10 10 0 1 0 0-20M2 12h20M12 2a15 15 0 0 1 0 20M12 2a15 15 0 0 0 0 20',
  check: 'M20 6 9 17l-5-5',
  disk: ICON.backup,
  file: 'M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6',
  clock: UI.clock,
  gear: 'M4 6h9M17 6h3M15 4v4M4 12h3M11 12h9M9 10v4M4 18h11M19 18h1M17 16v4',
};
const PHASE = { in: 'Takes in', do: 'Does', out: 'Gives you' };
// the Cards view's columns: what a job is for (hub/featuremap.py ROLE_RULES)
const ROLE = {
  collects: ['Collects', 'M12 3v12M7 10l5 5 5-5M5 21h14'],
  works: ['Does work', 'M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z'],
  serves: ['Serves you', 'M3 4h18v12H3zM8 20h8M12 16v4'],
  keeps: ['Keeps safe', 'M12 2l9 4v6c0 5-4 9-9 10-5-1-9-5-9-10V6z'],
  tells: ['Tells you', 'M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 0 1-3.4 0'],
};
// a job's state in words: [class, headline]
const STATE = {
  ok: ['ok', 'Healthy'], running: ['run', 'Working now'], bad: ['bad', 'Failing'], down: ['down', 'Its machine is off'],
  missing: ['quiet', 'Not seen running'], asleep: ['quiet', 'Its machine is asleep'], unwatched: ['quiet', 'No live check'],
  off: ['off', 'Off on purpose'],
};
const RANK = { bad: 0, running: 1, down: 2, missing: 3, asleep: 4, unwatched: 5, ok: 6, off: 7 };

/** @type {any} */
let data = null;
/** @type {Map<string, any>} */
let boxes = new Map();
/** @type {any} */
let sky = null;            // the laid-out sky: {groups, stars, byName}
let mode = localStorage.getItem('workflows.mode') === 'cards' ? 'cards' : 'stars';
let first = true;
let pick = 0;              // the open job's step he tapped, on the line and in the panel
let shape = '';            // what the sky is drawn from: the same shape again only repaints states
/** @type {{area: string|null, job: string|null}} */
let at = { area: null, job: null };
/** @type {Record<string, HTMLElement>} */
const el = {};

const word = (id) => id.charAt(0).toUpperCase() + id.slice(1);
const icon = (d, size = 16, cls = '') => s('svg', { width: size, height: size, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor',
  'stroke-width': 1.9, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true', class: cls || null }, s('path', { d }));
const logo = (os, size) => s('svg', { width: size, height: size, viewBox: '0 0 24 24', 'aria-hidden': 'true' }, s('path', { d: LOGO[os] || LOGO.ubuntu, fill: 'currentColor' }));
const hash = (t) => { let x = 2166136261; for (const c of t) x = Math.imul(x ^ c.charCodeAt(0), 16777619); return (x >>> 0) / 4294967296; };
const phone = () => innerWidth < PHONE;

// ------------------------------------------------------------ layout

/** Every group a place, every job a dot in it: jobs of one machine sit together, hand-offs pull their ends close. */
function layout(d) {
  const groups = [];
  let spare = 0;
  for (const a of d.areas) {
    const [cx, cy] = SLOT[a.id] || SPARE[spare % SPARE.length];
    const tone = TONE[a.id] || SPARE_TONE[spare++ % SPARE_TONE.length];
    groups.push({ ...a, cx, cy, tone, R: 16 + 9.5 * Math.sqrt(a.count) });
  }
  const byName = new Map();
  const stars = [];
  const deg = new Map();
  for (const [a, b] of d.handoffs) { deg.set(a, (deg.get(a) || 0) + 1); deg.set(b, (deg.get(b) || 0) + 1); }
  for (const g of groups) {
    const ns = placeGroup(g, d.jobs.filter((j) => j.area === g.id), d.handoffs, deg);
    for (const n of ns) { stars.push(n); byName.set(n.j.name, n); }
  }
  return { groups, stars, byName };
}

/** A group's dots: a first guess around its centre by machine, then a few hundred nudges apart and along hand-offs. */
function placeGroup(g, list, handoffs, deg) {
  const jobs = list.slice().sort((a, b) => a.name.localeCompare(b.name));
  const machines = [...new Set(jobs.map((j) => j.machine || ''))].sort((a, b) => a.localeCompare(b));
  const turn = hash(g.id) * Math.PI * 2;
  const ns = jobs.map((j) => {
    const mi = machines.indexOf(j.machine || '');
    const ang = turn + (mi / Math.max(1, machines.length)) * Math.PI * 2 + (hash(j.name) - 0.5) * 1.6;
    const r = g.R * (0.25 + 0.65 * Math.sqrt(hash(`${j.name}.r`)));
    return { j, g, x: g.cx + Math.cos(ang) * r * 1.3, y: g.cy + Math.sin(ang) * r * 0.8, deg: deg.get(j.name) || 0 };
  });
  const index = new Map(ns.map((n) => [n.j.name, n]));
  const springs = handoffs.filter(([a, b]) => index.has(a) && index.has(b)).map(([a, b]) => [index.get(a), index.get(b)]);
  for (let it = 0; it < 220; it++) relax(g, ns, springs);
  const seen = new Map();
  for (const n of ns) seen.set(n.j.title, (seen.get(n.j.title) || 0) + 1);
  for (const n of ns) if (seen.get(n.j.title) > 1 && n.j.machine) n.j.title = `${n.j.title} · ${n.j.machine}`;  // the same job on two boxes
  g.stars = ns;
  const xs = ns.map((n) => n.x), ys = ns.map((n) => n.y);
  g.box = ns.length ? [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)] : [g.cx, g.cy, g.cx, g.cy];
  return ns;
}

/** One nudge: dots closer than 30 push apart, hand-offs pull to 24, everything drifts in and stays in its oval. */
function relax(g, ns, springs) {
  for (let i = 0; i < ns.length; i++) {
    for (let k = i + 1; k < ns.length; k++) push(ns[i], ns[k]);
  }
  for (const [a, b] of springs) {
    const dx = b.x - a.x, dy = b.y - a.y, dd = Math.hypot(dx, dy) || 0.01, f = ((dd - 24) / dd) * 0.06;
    a.x += dx * f; a.y += dy * f; b.x -= dx * f; b.y -= dy * f;
  }
  for (const n of ns) {
    n.x += (g.cx - n.x) * 0.006; n.y += (g.cy - n.y) * 0.006;
    const e = Math.hypot((n.x - g.cx) / (g.R * 1.3), (n.y - g.cy) / (g.R * 0.82));
    if (e > 1) { n.x = g.cx + (n.x - g.cx) / e; n.y = g.cy + (n.y - g.cy) / e; }
  }
}

function push(a, b) {
  const dx = b.x - a.x, dy = b.y - a.y, dd = Math.hypot(dx, dy) || 0.01;
  if (dd >= 30) return;
  const f = ((30 - dd) / dd) * 0.08;
  a.x -= dx * f; a.y -= dy * f; b.x += dx * f; b.y += dy * f;
}

// ------------------------------------------------------------ the page

async function load() {
  try {
    const [d, m] = await Promise.all([api('/api/automations'), api('/api/machines').catch(() => ({ machines: [] }))]);
    if (d.error && !(d.jobs || []).length) throw new Error(d.error);
    take(d, m);
    snap.set('workflows', [d, { machines: m.machines }]);
  } catch (e) {
    if (!data) $('view').replaceChildren(emptyState('🛰️', String(/** @type {any} */ (e).message || e)));
  }
}

/** Draw the jobs and boxes: the last visit's at once, then the hub's. */
function take(d, m) {
  boxes = new Map((m.machines || []).map((x) => [x.machine, x]));
  if (!(d.jobs || []).length) {  // no registry set: say so, not an empty sky
    data = d;
    sky = null;
    $('view').replaceChildren(emptyState('🛰️', 'No workflow registry is set, so there is nothing to draw.',
      'Point the setting ', h('code', {}, 'workflows.registry'), ' at the registry file and the sky fills in.'));
    return;
  }
  const now = JSON.stringify([d.jobs.map((j) => [j.name, j.title, j.area, j.machine]), d.handoffs]);
  const redraw = !sky || now !== shape;
  data = d;
  shape = now;
  if (!redraw) { repaint(d); return; }
  sky = layout(d);
  readHash();
  build();
}

/** The minute's refresh: new states on the same sky, without moving what he is reading (scroll, focus, no entrance). */
function repaint(d) {
  for (const j of d.jobs) {
    const old = sky.byName.get(j.name).j;
    Object.assign(old, j, { title: old.title });  // the shown title may carry its machine
  }
  for (const a of d.areas) {
    const g = sky.groups.find((x) => x.id === a.id);
    if (!g) continue;
    Object.assign(g, a);
    g.label?.querySelector('small')?.replaceChildren(...countWords(g));
  }
  const panels = [el.side, el.sheet, el.cards].filter(Boolean);
  const tops = panels.map((p) => p.scrollTop);
  const active = document.activeElement;
  const host = [...panels, el.body, el.crumbs].find((p) => p?.contains(active));
  const nth = host ? [...host.querySelectorAll(FOCUS)].indexOf(/** @type {Element} */ (active)) : -1;
  const open = !!document.querySelector('.au-tech[open]');
  document.body.classList.add('au-still');
  show(true);
  if (open) document.querySelector('.au-tech')?.setAttribute('open', '');
  panels.forEach((p, i) => { p.scrollTop = tops[i]; });
  if (host && nth >= 0) /** @type {HTMLElement|undefined} */ (host.querySelectorAll(FOCUS)[nth])?.focus({ preventScroll: true });
}
const FOCUS = 'button, a, summary';
const countWords = (g) => [String(g.count), g.bad ? h('em', {}, ` · ${g.bad} broken`) : null].filter(Boolean);

function readHash() {
  const [area, job] = decodeURIComponent(location.hash.slice(1)).split('/');
  const g = sky.groups.find((x) => x.id === area);
  const next = g && job && sky.byName.get(job) ? job : null;
  if (next !== at.job) pick = 0;
  at = { area: g ? g.id : null, job: next };
}

function go(area, job) {
  if ((job || null) !== at.job) pick = 0;
  at = { area: area || null, job: job || null };
  const hash = at.area ? `#${at.area}${at.job ? `/${at.job}` : ''}` : '';
  history.replaceState(null, '', location.pathname + hash);
  document.body.classList.remove('au-still');
  show();
  const lost = document.activeElement === document.body || (el.sky?.inert && el.sky.contains(document.activeElement));
  const panel = phone() ? (at.job ? el.sheet : el.body) : el.side;
  if (lost && at.area) /** @type {HTMLElement|null} */ (panel.querySelector('.au-back, .au-x, .au-row'))?.focus({ preventScroll: true });
}

/** Up one level: a job back to its group, a group back to the whole sky. */
function back() {
  if (at.job) go(at.area, null);
  else if (at.area) go(null, null);
}

function build() {
  const intro = first && !CALM.matches;
  first = false;
  el.crumbs = h('nav', { class: 'au-crumbs', 'aria-label': 'Where you are' });
  el.legend = h('div', { class: 'au-legend' },
    h('span', {}, h('i', { class: 'lg-run' }), 'Working now'),
    h('span', {}, h('i', { class: 'lg-bad' }), 'Broken'),
    h('span', {}, h('i', { class: 'lg-line' }), 'Hands work to'));
  el.head = h('div', { class: 'au-head' }, el.crumbs, el.legend);
  if (phone()) {
    el.body = h('div', { class: 'au-phone' });
    el.sheet = el.sheet || h('aside', { class: 'au-sheet', hidden: true });
    document.body.append(el.sheet);
    $('view').replaceChildren(h('section', { class: `au${intro ? ' intro' : ''}` }, el.head, el.body));
  } else {
    el.sky = drawSky();
    el.cards = h('div', { class: 'au-cards', hidden: true });
    el.rail = h('div', { class: 'au-rail', hidden: true });
    el.switch = h('div', { class: 'au-switch', role: 'group', 'aria-label': 'Show as' },
      h('button', { type: 'button', 'data-m': 'stars', onclick: (e) => { e.stopPropagation(); setMode('stars'); } }, icon(UI.stars, 14), 'Stars'),
      h('button', { type: 'button', 'data-m': 'cards', onclick: (e) => { e.stopPropagation(); setMode('cards'); } }, icon(UI.cards, 14), 'Cards'));
    el.side = h('aside', { class: 'au-side', hidden: true, 'aria-live': 'polite' });
    el.stage = h('div', { class: 'au-stage', onclick: (e) => { if (!e.target.closest('button, a, .au-side, .au-cards, .au-say')) back(); } },
      el.sky, el.cards, el.rail, el.switch, el.side);
    $('view').replaceChildren(h('section', { class: `au${intro ? ' intro' : ''}` }, el.head, el.stage));
    if (intro) setTimeout(() => document.querySelector('.au')?.classList.remove('intro'), 2400);
  }
  show(true);
}

function setMode(m) {
  mode = m;
  localStorage.setItem('workflows.mode', m);
  document.body.classList.remove('au-still');
  show();
}

/** Draw the whole sky once: nebulae, the hand-off lines, the dots and each group's name. */
function drawSky() {
  const svg = s('svg', { class: 'au-lines', width: SKY_W, height: SKY_H, viewBox: `0 0 ${SKY_W} ${SKY_H}`, 'aria-hidden': 'true' });
  const wrap = h('div', { class: 'au-sky', style: `width:${SKY_W}px;height:${SKY_H}px` });
  for (const g of sky.groups) {
    wrap.append(h('span', { class: `au-neb t-${g.tone}`, 'data-g': g.id, style: `left:${g.cx}px;top:${g.cy}px;--r:${(g.R * 2.6).toFixed(0)}px` }));
  }
  data.handoffs.forEach(([a, b], i) => {
    const A = sky.byName.get(a), B = sky.byName.get(b);
    if (!A || !B) return;
    const cross = A.g !== B.g;
    const d = `M${A.x.toFixed(1)} ${A.y.toFixed(1)} L${B.x.toFixed(1)} ${B.y.toFixed(1)}`;
    svg.append(s('path', { d, class: `au-ln${cross ? ' cross' : ` t-${A.g.tone}`}`, pathLength: 1, 'data-a': a, 'data-b': b,
      'data-g': cross ? '' : A.g.id, style: `animation-delay:${(0.9 + i * 0.03).toFixed(2)}s` }));
  });
  wrap.append(svg);
  for (const n of sky.stars) {
    const dist = Math.hypot(n.x - n.g.cx, n.y - n.g.cy) / n.g.R;
    n.el = h('button', { type: 'button', class: `au-star t-${n.g.tone}${n.deg >= 3 ? ' big' : ''}`, 'data-g': n.g.id, 'data-id': n.j.name,
      style: `left:${n.x.toFixed(1)}px;top:${n.y.toFixed(1)}px;--dl:${(0.2 + dist * 0.5 + hash(n.j.name) * 0.3).toFixed(2)}s`,
      'aria-label': n.j.title,
      onclick: (e) => { e.stopPropagation(); if (!at.area || at.area !== n.g.id) go(n.g.id, null); else go(n.g.id, n.j.name); },
      onpointerenter: () => hot(n.j.name), onpointerleave: () => hot(null) },
    h('i'), h('span', { class: 'au-name' }, n.j.title));
    wrap.append(n.el);
  }
  for (const g of sky.groups) {
    const y = Math.max(g.box[3], g.cy + g.R * 0.5) + 16;
    g.label = h('button', { type: 'button', class: `au-group t-${g.tone}`, 'data-g': g.id, style: `left:${g.cx}px;top:${y.toFixed(0)}px;--dl:${(0.5 + hash(g.id) * 0.4).toFixed(2)}s`,
      onclick: (e) => { e.stopPropagation(); go(at.area === g.id && !at.job ? null : g.id, null); },
      onpointerenter: () => wrap.setAttribute('data-hot', g.id), onpointerleave: () => wrap.removeAttribute('data-hot') },
    h('span', { class: 'au-gic' }, icon(ICON[g.id] || ICON.other, 18)),
    h('b', {}, word(g.id)),
    h('small', {}, countWords(g)));
    wrap.append(g.label);
  }
  return wrap;
}

/** Hovering a job lights it and its hand-offs. */
function hot(name) {
  if (!el.sky) return;
  el.sky.classList.toggle('hovering', !!name);
  for (const p of el.sky.querySelectorAll('.au-ln')) p.classList.toggle('lit', !!name && (p.getAttribute('data-a') === name || p.getAttribute('data-b') === name));
  for (const n of sky.stars) n.el.classList.toggle('lit', n.j.name === name);
}

/** Paint the state of every dot and line, then move to where `at` points. */
function show(fresh = false) {
  crumbs();
  if (phone()) { showPhone(); return; }
  const lvl = at.job ? 3 : at.area ? 1 : 0;
  const rail = lvl === 3 && line(sky.byName.get(at.job).j).length > 1;  // a job with no steps keeps its place in the sky
  const cards = lvl > 0 && mode === 'cards' && !rail;
  el.sky.className = `au-sky l${lvl}${at.area ? ' zoomed' : ''}${cards || rail ? ' gone' : ''}`;
  el.sky.inert = !!(cards || rail);  // hidden dots are no tab stops
  paintSky();
  el.switch.hidden = lvl === 0 || rail;
  el.rail.hidden = !rail;
  if (rail) drawRail(sky.byName.get(at.job).j);
  for (const b of el.switch.querySelectorAll('button')) b.setAttribute('aria-pressed', String(b.getAttribute('data-m') === mode));
  el.cards.hidden = !cards;
  if (cards) drawCards();
  side(lvl);
  fit(fresh);
}

/** Which dots, lines and names belong to the open group and job. */
function paintSky() {
  for (const n of sky.stars) {
    const st = STATE[n.j.state] || STATE.missing;
    n.el.className = `au-star t-${n.g.tone} s-${st[0]}${n.deg >= 3 ? ' big' : ''}${n.g.id === at.area ? ' in' : ''}${n.j.name === at.job ? ' on' : ''}`;
  }
  for (const p of el.sky.querySelectorAll('.au-ln')) {
    const g = p.getAttribute('data-g');
    p.classList.toggle('in', !!at.area && (g === at.area || [p.getAttribute('data-a'), p.getAttribute('data-b')].some((x) => sky.byName.get(x)?.g.id === at.area)));
    p.classList.toggle('on', !!at.job && (p.getAttribute('data-a') === at.job || p.getAttribute('data-b') === at.job));
  }
  for (const g of sky.groups) g.label.classList.toggle('in', g.id === at.area);
  for (const nb of el.sky.querySelectorAll('.au-neb')) nb.classList.toggle('in', nb.getAttribute('data-g') === at.area);
}

function crumbs() {
  const g = at.area && sky.groups.find((x) => x.id === at.area);
  const j = at.job && sky.byName.get(at.job)?.j;
  const parts = [h('button', { type: 'button', class: `au-crumb${g ? '' : ' cur'}`, onclick: () => go(null, null) }, h('h2', {}, 'Automations'))];
  if (g) parts.push(h('span', { class: 'au-sep', 'aria-hidden': 'true' }, '›'),
    h('button', { type: 'button', class: `au-crumb t-${g.tone}${j ? '' : ' cur'}`, onclick: () => go(g.id, null) }, icon(ICON[g.id] || ICON.other, 18), word(g.id)));
  if (j) parts.push(h('span', { class: 'au-sep', 'aria-hidden': 'true' }, '›'), h('span', { class: 'au-crumb cur job' }, j.title));
  el.crumbs.replaceChildren(...parts);
  el.legend.hidden = !!j;
}

/** Move the sky so the whole sky, the group or the job sits in the room left of the side panel. */
function fit(instant) {
  const sw = el.stage.clientWidth, sh = el.stage.clientHeight;
  if (!sw) return;
  const room = at.area ? sw - SIDE_W - 24 : sw;
  let k, fx, fy;
  if (!at.area) {
    k = Math.min(sw / SKY_W, sh / SKY_H) * 0.97;
    fx = SKY_W / 2; fy = SKY_H / 2;
  } else {
    const g = sky.groups.find((x) => x.id === at.area);
    const [x0, y0, x1, y1] = g.box;
    const bw = x1 - x0 + 170, bh = y1 - y0 + 110;  // room for the names right of the dots and the group's name below
    k = Math.min(4.2, (room * 0.86) / bw, (sh * 0.8) / bh);
    fx = (x0 + x1) / 2 + 40; fy = (y0 + y1) / 2 + 16;
    const n = at.job && sky.byName.get(at.job);
    if (n) { k = Math.min(5, k * 1.35); fx = fx * 0.4 + n.x * 0.6; fy = fy * 0.4 + n.y * 0.6; }
  }
  const tx = room / 2 - fx * k, ty = sh / 2 - fy * k;
  el.sky.classList.toggle('still', !!instant);
  el.sky.style.transform = `translate(${tx.toFixed(1)}px,${ty.toFixed(1)}px) scale(${k.toFixed(3)})`;
  el.sky.style.setProperty('--ik', (1 / k).toFixed(4));
  declutter(k);
}

/** Zoomed in, a job's name shows unless it would sit on a name already placed: the chosen, broken and linked go first. */
function declutter(k) {
  if (!at.area) return;
  const g = sky.groups.find((x) => x.id === at.area);
  const order = g.stars.slice().sort((a, b) => Number(b.j.name === at.job) - Number(a.j.name === at.job) || (a.j.state === 'bad' ? -1 : 0) - (b.j.state === 'bad' ? -1 : 0) || b.deg - a.deg);
  const placed = [];
  for (const n of order) {
    const x = n.x * k + 9, y = n.y * k - 8, w = n.j.title.length * 6.4, hh = 16;
    const free = !placed.some((p) => x < p.x + p.w && p.x < x + w && y < p.y + p.h && p.y < y + hh);
    n.el.classList.toggle('mute', !free);
    if (free) placed.push({ x, y, w, h: hh });
  }
}

// ------------------------------------------------------------ the side panel: a group's jobs, or one job

function side(lvl) {
  if (lvl === 0) { el.side.hidden = true; return; }
  const flip = el.side.classList.contains('k-a') ? 'k-b' : 'k-a';
  el.side.hidden = false;
  el.side.className = `au-side ${flip}`;
  el.side.replaceChildren(...(lvl === 3 ? jobPanel(sky.byName.get(at.job).j) : groupPanel(at.area)).filter(Boolean));
}

function groupPanel(id) {
  const g = sky.groups.find((x) => x.id === id);
  const jobs = g.stars.map((n) => n.j).sort((a, b) => (RANK[a.state] ?? 9) - (RANK[b.state] ?? 9) || a.title.localeCompare(b.title));
  const n = (st) => jobs.filter((j) => j.state === st).length;
  const sum = [[n('bad'), 'broken', 'bad'], [n('running'), 'working now', 'run'], [n('ok'), 'healthy', 'ok'], [n('down'), 'machine off', 'down']].filter(([c]) => c);
  return [
    h('div', { class: `au-sh t-${g.tone} rise`, style: '--d:0s' }, h('span', { class: 'au-gic big' }, icon(ICON[g.id] || ICON.other, 22)),
      h('div', {}, h('h3', {}, word(g.id)), h('p', {}, `${g.count} automations`))),
    sum.length ? h('div', { class: 'au-sum rise', style: '--d:.06s' }, sum.map(([c, w, cls]) => h('span', { class: `s-${cls}` }, h('i'), `${c} ${w}`))) : null,
    h('ul', { class: 'au-list' }, jobs.map((j, i) => h('li', { class: 'rise', style: `--d:${Math.min(0.5, 0.1 + i * 0.025).toFixed(3)}s` },
      h('button', { type: 'button', class: 'au-row', onclick: () => go(id, j.name), onpointerenter: () => hot(j.name), onpointerleave: () => hot(null) },
        h('i', { class: `au-dot s-${(STATE[j.state] || STATE.missing)[0]}` }),
        h('span', {}, h('b', {}, j.title), h('small', { class: j.state === 'bad' ? 'bad' : null }, rowWords(j))),
        j.last_run ? h('time', {}, ago(j.last_run)) : null, icon(UI.chev, 14, 'au-go'))))),
  ];
}

/** The second line of a job's row: what it gives you, or why it does not right now. */
function rowWords(j) {
  if (j.state === 'bad') return 'Last run failed';
  if (j.state === 'down') return 'Its machine is off';
  if (j.state === 'off') return 'Off on purpose';
  if (j.state === 'running') return 'Working now';
  return j.gives[0] || roleWords(j);
}

/** A job as one line of steps: what it takes in, what it does, what it gives you. */
function line(j) {
  if (!j.steps.length || !j.gives.length) return j.steps;
  return [...j.steps, { t: j.gives[0], s: j.gives.slice(1).join(' · '), icon: 'gift', phase: 'out', ext: false }];
}
const stepIcon = (st, size) => icon(st.phase === 'out' ? UI.gift : STEP[st.icon] || STEP.gear, size);
/** The phase's name on its first step only. */
const phaseOf = (seq, i) => (i === 0 || seq[i - 1].phase !== seq[i].phase ? PHASE[seq[i].phase] : null);

/** Tap a step: it lights on the line and opens in the panel, both ways, without moving the panel. */
function pickStep(i) {
  pick = i;
  for (const b of document.querySelectorAll('.au-step, .au-node')) b.setAttribute('aria-pressed', String(Number(b.getAttribute('data-i')) === i));
}

/** The middle of the stage: why the job exists, then its steps as one line with work moving along it. */
function drawRail(j) {
  const seq = line(j), st = STATE[j.state] || STATE.missing;
  if (el.rail.dataset.job === j.name && el.rail.dataset.state === j.state) { pickStep(pick); return; }  // a refresh keeps it still
  Object.assign(el.rail.dataset, { job: j.name, state: j.state });
  el.rail.className = `au-rail s-${st[0]} t-${sky.byName.get(j.name).g.tone}`;
  el.rail.replaceChildren(
    h('p', { class: 'au-say' }, j.why || j.what || j.title),
    h('div', { class: 'au-line', style: `--n:${seq.length}` }, h('span', { class: 'au-wire', 'aria-hidden': 'true' }, h('i'), h('i')),
      seq.map((x, i) => h('button', { type: 'button', class: `au-node f-${x.phase}${x.ext ? ' ext' : ''}`, 'data-i': i, 'aria-pressed': String(i === pick),
        style: `--d:${(0.1 + i * 0.08).toFixed(2)}s`, onclick: () => pickStep(i) },
      phaseOf(seq, i) ? h('span', { class: 'au-ph' }, phaseOf(seq, i)) : null, h('span', { class: 'au-nc' }, stepIcon(x, 20)), h('b', {}, x.t)))));
}

/** The day as 24 hours: when it last ran, when it runs next, and now. */
function dayStrip(j) {
  const now = new Date(), hour = (t) => new Date(t * 1000).getHours();
  const last = j.last_run && Date.now() / 1000 - j.last_run < 86400 ? hour(j.last_run) : -1;
  const next = j.next_run && j.next_run > Date.now() / 1000 && j.next_run - Date.now() / 1000 < 86400 ? hour(j.next_run) : -1;
  if (last < 0 && next < 0) return null;
  const says = [last >= 0 ? `last ran at ${last}:00` : '', next >= 0 ? `runs next at ${next}:00` : ''].filter(Boolean).join(', ');
  return h('div', { role: 'img', 'aria-label': `Its day: ${says}` },
    h('div', { class: 'au-day' }, Array.from({ length: 24 }, (_, i) => h('i', { class: [i === last && 'last', i === next && 'next', i === now.getHours() && 'now'].filter(Boolean).join(' ') || null }))),
    h('div', { class: 'au-hours' }, ['00', '06', '12', '18', '24'].map((x) => h('span', {}, x))));
}

const giveIcon = (t) => icon(/phone|alarm/i.test(t) ? STEP.bell : /Beacon|site|page|app|wall/i.test(t) ? ROLE.serves[1] : /copy|snapshot|GitHub/i.test(t) ? ROLE.keeps[1]
  : /log|report|transcript/i.test(t) ? STEP.file : STEP.check, 16);

/** How it is doing: the state in words, why it fails, its day. */
function heroPart(j) {
  const st = STATE[j.state] || STATE.missing;
  return h('div', { class: `au-hero s-${st[0]} rise`, style: '--d:.06s' },
    h('div', { class: 'au-ht' }, h('span', { class: 'au-pulse' }, h('i')), h('b', {}, st[1]), h('small', {}, j.last_run ? ago(j.last_run) : 'No run seen yet')),
    j.fail && ['bad', 'down', 'missing'].includes(j.state) ? h('p', {}, j.fail) : null,
    dayStrip(j));
}

/** When it runs next and where. */
function factsPart(j) {
  const box = j.machine ? boxes.get(j.machine) : null;
  const next = j.next_run && j.next_run > Date.now() / 1000 ? inWords(j.next_run) : null;
  return h('div', { class: 'au-facts rise', style: '--d:.12s' },
    h('div', {}, h('span', { class: 'au-cap' }, 'Next run'), h('b', {}, next || '–'), h('small', {}, j.state === 'off' ? 'Switched off' : j.when || 'When asked')),
    h('div', {}, h('span', { class: 'au-cap' }, 'Runs on'), j.machine
      ? h('a', { class: 'au-mach', href: `/machines#/m/${encodeURIComponent(j.machine)}`, translate: 'no' }, logo(box ? osOf(box) : 'ubuntu', 16), j.machine)
      : h('b', {}, 'Any machine')));
}

/** Its steps as a list, the same ones as on the line. */
function stepsPart(seq) {
  return seq.length ? h('div', { class: 'au-how rise', style: '--d:.2s' }, h('div', { class: 'au-cap' }, 'How it works'),
    seq.map((x, i) => h('button', { type: 'button', class: `au-step f-${x.phase}`, 'data-i': i, 'aria-pressed': String(i === pick), onclick: () => pickStep(i) },
      h('span', { class: 'au-sc' }, stepIcon(x, 16)),
      h('span', { class: 'au-st' }, phaseOf(seq, i) ? h('small', {}, phaseOf(seq, i)) : null, h('b', {}, x.t), x.s ? h('em', {}, x.s) : null),
      x.ext ? h('span', { class: 'au-online' }, 'online') : null))) : null;
}

/** The registry's own words, folded: what the plain ones above were made from. */
function techPart(j) {
  return h('details', { class: 'au-tech rise', style: '--d:.36s' }, h('summary', {}, 'Technical details'),
    h('dl', {}, [['Name', j.name], ['Trigger', j.raw.trigger], ['Parts', j.raw.parts.join('\n')], ['Outputs', j.raw.outputs]].filter(([, v]) => v)
      .flatMap(([k, v]) => [h('dt', {}, k), h('dd', { translate: 'no' }, v)])));
}

function jobPanel(j) {
  const to = data.handoffs.filter(([a]) => a === j.name).map(([, b]) => sky.byName.get(b)).filter(Boolean);
  const from = data.handoffs.filter(([, b]) => b === j.name).map(([a]) => sky.byName.get(a)).filter(Boolean);
  const seq = line(j);
  const links = (label, ns) => ns.length ? h('div', { class: 'au-sec rise', style: '--d:.3s' }, h('div', { class: 'au-cap' }, label),
    h('div', { class: 'au-chips' }, ns.map((n) => h('button', { type: 'button', class: `au-chip t-${n.g.tone}`, onclick: () => go(n.g.id, n.j.name) },
      h('i', { class: `au-dot s-${(STATE[n.j.state] || STATE.missing)[0]}` }), n.j.title)))) : null;
  return [
    h('button', { type: 'button', class: 'au-back', onclick: () => go(at.area, null) }, icon(UI.back, 14), `All ${word(at.area || '')}`),
    h('div', { class: 'au-jh rise au-job', style: '--d:0s' }, h('h3', {}, j.title), h('p', {}, roleWords(j))),
    heroPart(j),
    factsPart(j),
    j.gives.length ? h('div', { class: 'au-get rise', style: '--d:.16s' }, h('div', { class: 'au-cap' }, 'You get'),
      j.gives.map((t) => h('span', {}, giveIcon(t), t))) : null,
    h('div', { class: 'au-sec rise', style: '--d:.18s' }, h('div', { class: 'au-cap' }, 'What it does'),
      h('p', { class: 'au-what' }, j.what || 'The registry has no words for it yet.')),
    stepsPart(seq),
    links('Hands work to', to),
    links('Gets work from', from),
    j.why && (phone() || seq.length < 2) ? h('div', { class: 'au-why rise', style: '--d:.32s' }, icon(UI.why, 16), h('span', {}, j.why)) : null,
    j.flow ? h('a', { class: 'au-more rise', style: '--d:.34s', href: `/machines#/flow/${encodeURIComponent(j.flow)}` }, icon(UI.steps, 14), 'The whole flow', icon(UI.chev, 14)) : null,
    techPart(j),
  ];
}

const roleWords = (j) => `${(ROLE[j.role] || ROLE.works)[0]} · ${word(j.area)}`;
const inWords = (t) => { const m = Math.round((t - Date.now() / 1000) / 60); return m < 60 ? `in ${Math.max(1, m)} min` : m < 1440 ? `in ${Math.round(m / 60)} h` : `in ${Math.round(m / 1440)} d`; };

// ------------------------------------------------------------ Cards: a group in columns by what its jobs are for

function cardColumns(id) {
  const g = sky.groups.find((x) => x.id === id);
  return Object.keys(ROLE).map((r) => [r, g.stars.map((n) => n.j).filter((j) => (j.role || 'works') === r)
    .sort((a, b) => (RANK[a.state] ?? 9) - (RANK[b.state] ?? 9) || a.title.localeCompare(b.title))]).filter(([, js]) => js.length);
}

function drawCards() {
  const cols = cardColumns(at.area);
  const used = cols.length;
  const CW = used > 4 ? 168 : used > 3 ? 184 : 210, GAP = used > 4 ? 30 : 40, RH = 54, TOP = 40;
  const pos = new Map();
  const W = used * (CW + GAP) - GAP, H = TOP + Math.max(...cols.map(([, js]) => js.length)) * RH;
  const box = h('div', { class: 'au-cin', style: `width:${W}px;height:${H}px` });
  const svg = s('svg', { class: 'au-clines', width: W, height: H, 'aria-hidden': 'true' });
  box.append(svg);
  cols.forEach(([r, js], ci) => {
    const [name, d] = ROLE[r];
    const col = h('div', { class: 'au-col', style: `left:${ci * (CW + GAP)}px;width:${CW}px` },
      h('div', { class: 'au-ch' }, icon(d, 14), name, h('span', {}, String(js.length))));
    js.forEach((j, ri) => {
      pos.set(j.name, [ci, ri]);
      const st = STATE[j.state] || STATE.missing;
      col.append(h('button', { type: 'button', class: `au-card s-${st[0]}${j.name === at.job ? ' on' : ''}`, style: `--d:${Math.min(0.6, ci * 0.06 + ri * 0.03).toFixed(2)}s`,
        onclick: (e) => { e.stopPropagation(); go(at.area, j.name); } },
      h('i', { class: `au-dot s-${st[0]}` }), h('b', {}, j.title), h('small', {}, cardWhen(j))));
    });
    box.append(col);
  });
  const dots = [];
  for (const [a, b] of data.handoffs) {
    const A = pos.get(a), B = pos.get(b);
    if (!A || !B || A[0] === B[0]) continue;
    const [p, q] = A[0] < B[0] ? [A, B] : [B, A];
    const x1 = p[0] * (CW + GAP) + CW, y1 = TOP + p[1] * RH + 22, x2 = q[0] * (CW + GAP), y2 = TOP + q[1] * RH + 22, mx = (x1 + x2) / 2;
    const d = `M${x1} ${y1} C${mx} ${y1} ${mx} ${y2} ${x2} ${y2}`;
    svg.append(s('path', { d }));
    if (!CALM.matches) dots.push(h('span', { class: 'au-cdot', style: `offset-path:path('${d}');animation-delay:${(dots.length * 0.37).toFixed(2)}s` }));
  }
  box.append(...dots);
  el.cards.replaceChildren(box);
}

const cardWhen = (j) => (j.state === 'bad' ? 'Failing' : j.state === 'down' ? 'Machine off' : j.state === 'running' ? 'Working now'
  : j.last_run ? ago(j.last_run) : (STATE[j.state] || STATE.missing)[1]);

// ------------------------------------------------------------ a phone: tiles, a list, a sheet

function showPhone() {
  const lvl = at.job ? 3 : at.area ? 1 : 0;
  el.body.replaceChildren(...(lvl === 0 ? [h('div', { class: 'au-tiles' }, sky.groups.map((g, i) => tile(g, i)))] : phoneGroup()));
  phoneSheet(lvl === 3);
}

/** A group on a phone: its little constellation, the List / Cards switch, then its jobs. */
function phoneGroup() {
  const head = h('div', { class: 'au-switch ph', role: 'group', 'aria-label': 'Show as' },
    ...['stars', 'cards'].map((m) => h('button', { type: 'button', 'aria-pressed': String(mode === m), onclick: () => setMode(m) },
      icon(m === 'stars' ? UI.stars : UI.cards, 14), m === 'stars' ? 'List' : 'Cards')));
  const g = sky.groups.find((x) => x.id === at.area);
  const dot = (j) => (STATE[j.state] || STATE.missing)[0];
  const body = mode === 'cards'
    ? h('div', { class: 'au-pcards' }, cardColumns(at.area).map(([r, js]) => h('section', {},
      h('div', { class: 'au-ch' }, icon(ROLE[r][1], 14), ROLE[r][0], h('span', {}, String(js.length))),
      js.map((j) => h('button', { type: 'button', class: `au-card s-${dot(j)}`, onclick: () => go(at.area, j.name) },
        h('i', { class: `au-dot s-${dot(j)}` }), h('b', {}, j.title), h('small', {}, cardWhen(j)))))))
    : h('div', { class: 'au-side ph' }, groupPanel(at.area).slice(1));
  return [h('div', { class: 'au-ptop' }, tileArt(g, 300, 150)), head, body];
}

/** A job on a phone: a sheet from below; closing it slides it away. */
function phoneSheet(open) {
  if (open) {
    el.sheet.hidden = false;
    el.sheet.classList.remove('out');
    el.sheet.replaceChildren(h('button', { type: 'button', class: 'au-x', 'aria-label': 'Close', onclick: () => go(at.area, null) }, icon(UI.close, 16)),
      ...jobPanel(sky.byName.get(at.job).j).slice(1).filter(Boolean));
    el.sheet.scrollTop = 0;
  } else if (!el.sheet.hidden) {
    el.sheet.classList.add('out');
    setTimeout(() => { if (!at.job) el.sheet.hidden = true; }, CALM.matches ? 0 : 300);
  }
}

function tile(g, i) {
  return h('button', { type: 'button', class: `au-tile t-${g.tone}`, style: `--d:${(i * 0.05).toFixed(2)}s`, onclick: () => go(g.id, null) },
    tileArt(g, 150, 84),
    h('span', { class: 'au-tl' }, h('span', { class: 'au-gic' }, icon(ICON[g.id] || ICON.other, 16)), h('b', {}, word(g.id)),
      h('small', {}, String(g.count), g.bad ? h('em', {}, ` · ${g.bad} broken`) : null)));
}

/** A group's own stars and lines, small. */
function tileArt(g, w, hh) {
  const [x0, y0, x1, y1] = g.box;
  const k = Math.min((w - 16) / Math.max(1, x1 - x0), (hh - 16) / Math.max(1, y1 - y0));
  const X = (x) => (w - (x1 - x0) * k) / 2 + (x - x0) * k, Y = (y) => (hh - (y1 - y0) * k) / 2 + (y - y0) * k;
  const names = new Set(g.stars.map((n) => n.j.name));
  return s('svg', { class: `au-art t-${g.tone}`, width: w, height: hh, viewBox: `0 0 ${w} ${hh}`, 'aria-hidden': 'true' },
    ...data.handoffs.filter(([a, b]) => names.has(a) && names.has(b)).map(([a, b]) => {
      const A = sky.byName.get(a), B = sky.byName.get(b);
      return s('line', { x1: X(A.x).toFixed(1), y1: Y(A.y).toFixed(1), x2: X(B.x).toFixed(1), y2: Y(B.y).toFixed(1) });
    }),
    ...g.stars.map((n) => s('circle', { cx: X(n.x).toFixed(1), cy: Y(n.y).toFixed(1), r: n.deg >= 3 ? 3.2 : 2.2, class: `s-${(STATE[n.j.state] || STATE.missing)[0]}` })));
}

// ------------------------------------------------------------ wiring

let wasPhone = phone();
addEventListener('resize', () => {
  if (!sky) return;
  if (phone() !== wasPhone) { wasPhone = phone(); build(); return; }
  if (!phone()) fit(true);
});
addEventListener('hashchange', () => { if (sky) { readHash(); show(); } });
addEventListener('keydown', (e) => { if (e.key === 'Escape' && sky) back(); });
const kept = snap.get('workflows');
try { if (kept) take(kept[0], kept[1]); } catch { data = null; sky = null; }  // an old shape: wait for the hub
keepFresh(load, 60000);
void load();
