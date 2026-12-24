// Workflows (/map): every automation in the workflow registry as a sky of constellations, one per group (Agents, Brain,
// Apps, ...), each in its own colour. A dot is one automation, a line a real hand-off (one names the other, or a
// pipeline runs one after the other: hub/featuremap.py handoffs). From afar a constellation is one thing: pointing
// anywhere in it lights and names all of it, a tap zooms in; single stars answer only then.
// Zoomed in, its jobs list on the right, as stars or as cards in columns by what they do; tap a job: the sky gives way
// to its steps as one live line (starts, takes in, does, gives you), each step opens below the line, and the panel says
// how it is doing, what broke and its last runs (web/map-job.js). Red is only what failed: the star, the step.
// Tap the empty stage or Escape to go back one level.
// Data: GET /api/automations (the registry joined with what the machines report) and /api/machines for the logos.
import { $, ago, api, emptyState, h, keepFresh, s, snap } from './shared.js';
import { line } from './job-steps.js';
import { LOGO } from './logos.js';
import { osOf } from './machines-words.js';
import { giveIcon, ICON, icon, ROLE, STATE, UI } from './map-icons.js';
import { brokeAt, heroPart, knownWhy, loadRepairs, loadRuns, lostParts, PHASE, repairOf, runsPart, safetyPart, stepCard, stepIcon } from './map-job.js';

const CALM = matchMedia('(prefers-reduced-motion: reduce)');
const PHONE = 760;
const SKY_W = 1300, SIDE_W = 380;
let SKY_H = 430;  // as tall as the window lets it be (layout): a flat sky left half of a desktop screen empty

// where each group sits on the sky; a group the registry adds later takes the next free slot
const SLOT = { agents: [150, 200], brain: [427, 112], apps: [691, 100], home: [1151, 112], backup: [433, 318], work: [650, 300],
  watch: [928, 222], clean: [1150, 330] };
const SPARE = [[928, 392], [170, 392], [1150, 400], [691, 400]];
const TONE = { agents: 'cyan', brain: 'violet', apps: 'pink', home: 'orange', backup: 'blue', work: 'yellow', watch: 'green', clean: 'lime' };
const SPARE_TONE = ['teal', 'sky', 'rose'];
// what a group is for, said while he points at it
const SAYS = { agents: 'AI agents, and what keeps them running', brain: 'Talks, notes and chats, indexed for search',
  apps: 'Numbers and chores of the apps and games', home: 'Screens, lights, photos and power at home', backup: 'Copies of code, data and settings',
  work: 'Looks for work, events and ideas', watch: 'Notices when something breaks', clean: 'Cleanup' };
const RANK = { bad: 0, running: 1, down: 2, missing: 3, asleep: 4, unwatched: 5, ok: 6, off: 7 };

/** @type {any} */
let data = null;
/** @type {Map<string, any>} */
let boxes = new Map();
/** @type {any} */
let sky = null;            // the laid-out sky: {groups, stars, byName}
let mode = localStorage.getItem('workflows.mode') === 'cards' ? 'cards' : 'stars';
let first = true;
let pick = -1;             // the open job's step whose card shows, on the line and in the panel
let tapped = false;        // he chose that step himself: news about the job leaves it open
let shape = '';            // what the sky is drawn from: the same shape again only repaints states
let failing = false;       // the panel lists every failing job, from all groups
/** @type {{area: string|null, job: string|null}} */
let at = { area: null, job: null };
/** @type {Record<string, HTMLElement>} */
const el = {};

const word = (id) => id.charAt(0).toUpperCase() + id.slice(1);
const logo = (os, size) => s('svg', { width: size, height: size, viewBox: '0 0 24 24', 'aria-hidden': 'true' }, s('path', { d: LOGO[os] || LOGO.ubuntu, fill: 'currentColor' }));
const hash = (t) => { let x = 2166136261; for (const c of t) x = Math.imul(x ^ c.charCodeAt(0), 16777619); return (x >>> 0) / 4294967296; };
const phone = () => innerWidth < PHONE;

// ------------------------------------------------------------ layout

/** Every group a place, every job a dot in it: jobs of one machine sit together, hand-offs pull their ends close. */
function layout(d) {
  const groups = [];
  // the slots are drawn for a 1300 x 430 sky; a taller stage spreads them down and gives every group more room
  const tall = phone() ? 1 : Math.min(1.5, Math.max(1, ((innerHeight - 220) / Math.max(1, Math.min(innerWidth, 1440) - 128)) * (SKY_W / 430)));
  SKY_H = Math.round(430 * tall);
  let spare = 0;
  for (const a of d.areas) {
    const [cx, cy] = SLOT[a.id] || SPARE[spare % SPARE.length];
    const tone = TONE[a.id] || SPARE_TONE[spare++ % SPARE_TONE.length];
    groups.push({ ...a, cx, cy: cy * tall, tone, R: (16 + 9.5 * Math.sqrt(a.count)) * Math.min(1.2, tall) });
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
  tellApart(ns.map((n) => n.j), (j) => (j.machine ? `${j.title} · ${j.machine}` : j.title));  // the same job on two boxes
  let nth = 0;
  tellApart(ns.map((n) => n.j), (j) => `${j.title} · ${++nth}`);  // several workers of one job on one box
  g.stars = ns;
  const xs = ns.map((n) => n.x), ys = ns.map((n) => n.y);
  g.box = ns.length ? [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)] : [g.cx, g.cy, g.cx, g.cy];
  return ns;
}

/** Jobs that share a title get a longer one. */
function tellApart(jobs, name) {
  const seen = new Map();
  for (const j of jobs) seen.set(j.title, (seen.get(j.title) || 0) + 1);
  for (const j of jobs.filter((x) => seen.get(x.title) > 1)) j.title = name(j);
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
    const [d, m] = await Promise.all([api('/api/automations'), api('/api/machines').catch(() => ({ machines: [] })), loadRepairs()]);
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
  if (!redraw) { repaint(d); if (at.job) void freshRuns(at.job); return; }
  sky = layout(d);
  readHash();
  build();
  if (at.job) void freshRuns(at.job);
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
  const folds = () => /** @type {NodeListOf<HTMLDetailsElement>} */ (document.querySelectorAll('.au details, .au-sheet details'));
  const open = new Set([...folds()].filter((x) => x.open).map((x) => x.textContent?.slice(0, 20)));
  document.body.classList.add('au-still');
  show(true);
  for (const x of folds()) x.open = open.has(x.textContent?.slice(0, 20));
  panels.forEach((p, i) => { p.scrollTop = tops[i]; });
  if (host && nth >= 0) /** @type {HTMLElement|undefined} */ (host.querySelectorAll(FOCUS)[nth])?.focus({ preventScroll: true });
}
const FOCUS = 'button, a, summary, pre';
const countWords = (g) => [String(g.count), g.bad ? h('em', {}, ` · ${g.bad} failing`) : null].filter(Boolean);

function readHash() {
  const [area, job] = decodeURIComponent(location.hash.slice(1)).split('/');
  failing = area === 'failing';
  const g = sky.groups.find((x) => x.id === area);
  const next = g && job && sky.byName.get(job) ? job : null;
  if (next !== at.job) { pick = -1; tapped = false; }
  at = { area: g ? g.id : null, job: next };
}

function go(area, job) {
  if ((job || null) !== at.job) { pick = -1; tapped = false; }
  failing = false;
  at = { area: area || null, job: job || null };
  const hash = at.area ? `#${at.area}${at.job ? `/${at.job}` : ''}` : '';
  history.replaceState(null, '', location.pathname + hash);
  moved();
  // a group's name hides once its group is open, and takes the keyboard's place with it
  const lost = document.activeElement === document.body || document.activeElement?.matches('.au-group.in')
    || (el.sky?.inert && el.sky.contains(document.activeElement));
  const panel = phone() ? (at.job ? el.sheet : el.body) : el.side;
  if (lost && at.area) /** @type {HTMLElement|null} */ (panel.querySelector('.au-back, .au-x, .au-row'))?.focus({ preventScroll: true });
}

/** Draw where `at` points now, with its entrance, and read the open job's runs. */
function moved() {
  document.body.classList.remove('au-still');
  point(null);
  show();
  if (at.job) void freshRuns(at.job);
}

/** The panel with everything that fails now, from all groups; a second tap puts it away. */
function listFailing() {
  const open = !failing;
  go(null, null);
  if (!open) return;
  failing = true;
  history.replaceState(null, '', `${location.pathname}#failing`);
  moved();
}

/** Read the open job's runs, then redraw the panel only if they say something new. */
async function freshRuns(name) {
  if (await loadRuns(name) && at.job === name) repaint(data);
}

/** Up one level: a job back to its group, a group back to the whole sky. */
function back() {
  if (failing) { listFailing(); return; }
  if (at.job) go(at.area, null);
  else if (at.area) go(null, null);
}

function build() {
  const intro = first && !CALM.matches;
  first = false;
  el.crumbs = h('nav', { class: 'au-crumbs', 'aria-label': 'Where you are' });
  el.legend = h('div', { class: 'au-legend' });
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
    el.stage = h('div', { class: 'au-stage', onclick: stageTap,
      onpointermove: (e) => { if (e.pointerType === 'mouse') point(groupAt(e)); }, onpointerleave: () => point(null) },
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

/** A tap on the stage: from afar the whole patch of sky a constellation covers opens it, else it goes back one level. */
function stageTap(e) {
  if (e.target.closest('button, a, .au-side, .au-cards, .au-say, .au-stepcard')) return;
  const id = groupAt(e);
  if (id) go(id, null); else back();
}

/** The constellation under the pointer while the whole sky shows, or null. */
function groupAt(e) {
  if (at.area || e.target.closest('.au-side')) return null;
  const label = e.target.closest('.au-group');
  if (label) return label.getAttribute('data-g');
  const r = el.sky.getBoundingClientRect(), k = r.width / SKY_W;
  const x = (e.clientX - r.left) / k, y = (e.clientY - r.top) / k;
  const far = (g) => Math.hypot((x - g.cx) / (g.R * 1.3 + 16), (y - g.cy) / (g.R * 0.82 + 16));
  const near = sky.groups.reduce((a, b) => (far(b) < far(a) ? b : a));
  return far(near) <= 1 ? near.id : null;
}

/** Light one whole constellation: its stars, lines and name; the rest steps back. */
function point(id) {
  if (!el.sky || el.sky.getAttribute('data-hot') === id) return;
  if (id) el.sky.setAttribute('data-hot', id); else el.sky.removeAttribute('data-hot');
  for (const x of el.sky.querySelectorAll('[data-g]')) x.classList.toggle('hot', !!id && x.getAttribute('data-g') === id);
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
      onclick: (e) => { e.stopPropagation(); go(n.g.id, at.area === n.g.id ? n.j.name : null); },
      onpointerenter: () => { if (at.area === n.g.id) hot(n.j.name); }, onpointerleave: () => hot(null) },
    h('i'), h('span', { class: 'au-name' }, n.j.title));
    wrap.append(n.el);
  }
  for (const g of sky.groups) {
    const y = Math.max(g.box[3], g.cy + g.R * 0.5) + 16;
    g.label = h('button', { type: 'button', class: `au-group t-${g.tone}`, 'data-g': g.id, style: `left:${g.cx}px;top:${y.toFixed(0)}px;--dl:${(0.5 + hash(g.id) * 0.4).toFixed(2)}s`,
      onclick: (e) => { e.stopPropagation(); go(at.area === g.id && !at.job ? null : g.id, null); },
      onfocus: () => { if (!at.area) point(g.id); }, onblur: () => point(null) },
    h('span', { class: 'au-gic' }, icon(ICON[g.id] || ICON.other, 18)),
    h('b', {}, word(g.id)),
    h('small', {}, countWords(g)), SAYS[g.id] ? h('span', { class: 'au-gsay' }, SAYS[g.id]) : null);
    wrap.append(g.label);
  }
  return wrap;
}

/** Zoomed in, pointing at a job lights it and its hand-offs. */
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
  const rail = lvl === 3;
  const cards = lvl > 0 && mode === 'cards' && !rail;
  el.sky.className = `au-sky l${lvl}${at.area ? ' zoomed' : ''}${failing ? ' failing' : ''}${cards || rail ? ' gone' : ''}`;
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
    n.el.tabIndex = n.g.id === at.area ? 0 : -1;  // from afar the group's name is the one stop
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
  const parts = [h('button', { type: 'button', class: `au-crumb${g ? '' : ' cur'}`, onclick: () => go(null, null) }, h('h1', {}, 'Workflows'))];
  if (g) parts.push(h('span', { class: 'au-sep', 'aria-hidden': 'true' }, '›'),
    h('button', { type: 'button', class: `au-crumb t-${g.tone}${j ? '' : ' cur'}`, onclick: () => go(g.id, null) }, icon(ICON[g.id] || ICON.other, 18), word(g.id)));
  if (j) parts.push(h('span', { class: 'au-sep', 'aria-hidden': 'true' }, '›'), h('span', { class: 'au-crumb cur job' }, j.title));
  el.crumbs.replaceChildren(...parts);
  el.legend.hidden = !!at.area;
  if (!at.area) counts();
}

/** The whole sky in one line: how many run by themselves and how they do. It is also what the marks mean. */
function counts() {
  const n = (...st) => data.jobs.filter((j) => st.includes(j.state)).length;
  const bad = n('bad'), blind = n('missing', 'unwatched'), away = n('down', 'asleep'), off = n('off');
  const on = new Set(data.jobs.map((j) => j.machine).filter(Boolean)).size;
  el.legend.replaceChildren(...[
    h('span', { class: 'au-total' }, h('b', {}, String(data.jobs.length)), ` jobs on ${on} machine${on === 1 ? '' : 's'}`),
    h('span', {}, h('i', { class: 'lg-ok' }), `${n('ok')} healthy`),
    n('running') ? h('span', {}, h('i', { class: 'lg-run' }), `${n('running')} working now`) : null,
    bad ? h('button', { type: 'button', class: 'au-badbtn', 'aria-pressed': String(failing), onclick: listFailing }, h('i', { class: 'lg-bad' }), `${bad} failing`, icon(UI.chev, 12)) : null,
    blind ? h('span', {}, h('i', { class: 'lg-dim' }), `${blind} not watched`) : null,
    ...(phone() ? [away + off ? h('span', {}, h('i', { class: 'lg-quiet' }), `${away + off} off`) : null]  // two rows on a phone, not three
      : [away ? h('span', {}, h('i', { class: 'lg-dim' }), `${away} machine off`) : null,
        off ? h('span', {}, h('i', { class: 'lg-quiet' }), `${off} switched off`) : null])].filter(Boolean));
}

/** Move the sky so the whole sky, the group or the job sits in the room left of the side panel. */
function fit(instant) {
  const sw = el.stage.clientWidth, sh = el.stage.clientHeight;
  if (!sw) return;
  const room = at.area || failing ? sw - SIDE_W - 24 : sw;
  let k, fx, fy;
  if (!at.area) {
    k = Math.min(room / SKY_W, sh / SKY_H) * 0.97;
    fx = SKY_W / 2; fy = SKY_H / 2;
  } else {
    const g = sky.groups.find((x) => x.id === at.area);
    const [x0, y0, x1, y1] = g.box;
    // names keep their size on screen, so their room is counted there: 150 px beside the dots, 130 px for the switch and the group's name
    k = Math.min(5, (room - 300) / Math.max(1, x1 - x0), (sh - 130) / Math.max(1, y1 - y0));
    fx = (x0 + x1) / 2 + 20 / k; fy = (y0 + y1) / 2 + 10 / k;
    const n = at.job && sky.byName.get(at.job);
    if (n) { k = Math.min(5, k * 1.35); fx = fx * 0.4 + n.x * 0.6; fy = fy * 0.4 + n.y * 0.6; }
  }
  const tx = room / 2 - fx * k, ty = sh / 2 - fy * k;
  el.sky.classList.toggle('still', !!instant);
  el.sky.style.transform = `translate(${tx.toFixed(1)}px,${ty.toFixed(1)}px) scale(${k.toFixed(3)})`;
  el.sky.style.setProperty('--ik', (1 / k).toFixed(4));
  declutter(k);
}

/** Zoomed in, a job's name shows right, left, under or over its dot, unless it would sit on another dot or name: the
 * chosen, failing and linked go first. */
function declutter(k) {
  if (!at.area) return;
  const g = sky.groups.find((x) => x.id === at.area);
  const order = g.stars.slice().sort((a, b) => Number(b.j.name === at.job) - Number(a.j.name === at.job) || (a.j.state === 'bad' ? -1 : 0) - (b.j.state === 'bad' ? -1 : 0) || b.deg - a.deg);
  const placed = [];
  const dots = g.stars.map((n) => ({ n, x: n.x * k - 5, y: n.y * k - 5, w: 10, h: 10 }));
  const clash = (p, q) => p.x < q.x + q.w && q.x < p.x + p.w && p.y < q.y + q.h && q.y < p.y + p.h;
  for (const n of order) {
    const w = n.j.title.length * 6.6, x = n.x * k, y = n.y * k;
    const spots = [[x + 9, y - 8], [x - 9 - w, y - 8], [x - w / 2, y + 9], [x - w / 2, y - 25]].map(([sx, sy]) => ({ x: sx, y: sy, w, h: 16 }));
    const side = spots.findIndex((p) => !placed.some((q) => clash(p, q)) && !dots.some((d) => d.n !== n && clash(p, d)));
    n.el.classList.toggle('mute', side < 0);
    for (const [i, c] of ['left', 'under', 'over'].entries()) n.el.classList.toggle(c, side === i + 1);
    if (side >= 0) placed.push(spots[side]);
  }
}

// ------------------------------------------------------------ the side panel: a group's jobs, or one job

function side(lvl) {
  if (lvl === 0 && !failing) { el.side.hidden = true; return; }
  const flip = el.side.classList.contains('k-a') ? 'k-b' : 'k-a';
  el.side.hidden = false;
  el.side.className = `au-side ${flip}`;
  el.side.replaceChildren(...(lvl === 3 ? jobPanel(sky.byName.get(at.job).j) : failing ? failingPanel() : groupPanel(at.area)).filter(Boolean));
}

function groupPanel(id) {
  const g = sky.groups.find((x) => x.id === id);
  const jobs = g.stars.map((n) => n.j).sort((a, b) => (RANK[a.state] ?? 9) - (RANK[b.state] ?? 9)
    || (a.state === 'bad' ? (b.last_run || 0) - (a.last_run || 0) : 0) || a.title.localeCompare(b.title));
  const n = (st) => jobs.filter((j) => j.state === st).length;
  const sum = [[n('bad'), 'failing', 'bad'], [n('running'), 'working now', 'run'], [n('ok'), 'healthy', 'ok'], [n('down'), 'machine off', 'down'],
    [n('asleep'), 'machine asleep', 'quiet'], [n('missing') + n('unwatched'), 'not watched', 'quiet'], [n('off'), 'switched off', 'down']].filter(([c]) => c);
  return [
    h('div', { class: `au-sh t-${g.tone} rise`, style: '--d:0s' }, h('span', { class: 'au-gic big' }, icon(ICON[g.id] || ICON.other, 22)),
      h('div', {}, h('h3', {}, word(g.id)), h('p', {}, SAYS[g.id] || `${g.count} jobs`))),
    sum.length ? h('div', { class: 'au-sum rise', style: '--d:.06s' }, sum.map(([c, w, cls]) => h('span', { class: `s-${cls}` }, h('i'), `${c} ${w}`))) : null,
    jobRows(jobs),
  ];
}

/** Everything that fails now, the newest failure first. */
function failingPanel() {
  const jobs = sky.stars.map((n) => n.j).filter((j) => j.state === 'bad').sort((a, b) => (b.last_run || 0) - (a.last_run || 0));
  return [h('div', { class: 'au-sh rise', style: '--d:0s' }, h('div', {}, h('h3', {}, `${jobs.length} failing`), h('p', {}, 'Newest first. Tap one for its runs.'))),
    jobRows(jobs)];
}

const jobRows = (jobs) => h('ul', { class: 'au-list' }, jobs.map((j, i) => h('li', { class: 'rise', style: `--d:${Math.min(0.5, 0.1 + i * 0.025).toFixed(3)}s` },
  h('button', { type: 'button', class: 'au-row', onclick: () => go(j.area, j.name), onpointerenter: () => hot(j.name), onpointerleave: () => hot(null) },
    h('i', { class: `au-dot s-${(STATE[j.state] || STATE.missing)[0]}` }),
    h('span', {}, h('b', {}, j.title), h('small', { class: j.state === 'bad' ? 'bad' : null }, rowWords(j))),
    j.last_run ? h('time', {}, ago(j.last_run)) : null, icon(UI.chev, 14, 'au-go')))));

/** The second line of a job's row: what it gives you, or why it does not right now. */
function rowWords(j) {
  if (j.state === 'bad') {  // what broke, else what he misses: the red dot already says that it failed
    const lost = lostParts(j);
    return repairOf(j)?.words || knownWhy(j) || (lost.length ? `Nothing new: ${lost.join(', ')}` : 'Failed, no reason given');
  }
  if (j.state === 'down') return 'Its machine is off';
  if (j.state === 'off') return 'Off on purpose';
  if (j.state === 'running') return 'Working now';
  return j.gives[0] || roleWords(j);
}

/** The phase's name on its first step only. */
const phaseOf = (seq, i) => (i === 0 || seq[i - 1].phase !== seq[i].phase ? PHASE[seq[i].phase] : null);

/** Tap a step: it lights on the line and its card opens, without moving the panel. */
function pickStep(i) {
  pick = i;
  const j = sky.byName.get(at.job).j, seq = line(j);
  for (const b of document.querySelectorAll('.au-step, .au-node')) b.setAttribute('aria-pressed', String(Number(b.getAttribute('data-i')) === i));
  for (const old of document.querySelectorAll('.au-stepcard')) {
    const card = stepCard(j, seq, i, tapStep), row = document.querySelector(`.au-step[data-i="${i}"]`);
    if (row) { old.remove(); row.after(card); } else old.replaceWith(card);  // on a phone the card opens right under its step
  }
}

/** @param {number} i */
function tapStep(i) { tapped = true; pickStep(i); }

/** The step whose card is open: his own, else the one that broke (known once its runs are read), else the first. */
const startStep = (j, seq) => (tapped && pick >= 0 && pick < seq.length ? pick : Math.max(0, brokeAt(j, seq)));

/** The middle of the stage: why the job exists, its steps as one line with work moving along it, the tapped step below. */
function drawRail(j) {
  const seq = line(j), st = STATE[j.state] || STATE.missing, broke = brokeAt(j, seq);
  pick = startStep(j, seq);
  const key = `${j.name} ${j.state} ${broke}`;
  if (el.rail.dataset.key === key) { pickStep(pick); return; }  // a refresh keeps it still
  el.rail.dataset.key = key;
  el.rail.className = `au-rail s-${st[0]} t-${sky.byName.get(j.name).g.tone}`;
  el.rail.replaceChildren(...[
    h('p', { class: 'au-say' }, j.why || j.what || j.title),
    h('div', { class: 'au-line', style: `--n:${seq.length}` }, h('span', { class: 'au-wire', 'aria-hidden': 'true' }, h('i'), h('i')),
      seq.map((x, i) => h('button', { type: 'button', class: `au-node f-${x.phase}${x.ext ? ' ext' : ''}${i === broke ? ' broke' : ''}`, 'data-i': i, 'aria-pressed': String(i === pick),
        style: `--d:${(0.1 + i * 0.08).toFixed(2)}s`, onclick: () => tapStep(i) },
      phaseOf(seq, i) ? h('span', { class: 'au-ph' }, phaseOf(seq, i)) : null, h('span', { class: 'au-nc' }, stepIcon(x, 20)), h('b', {}, x.t),
      i === broke ? h('em', {}, 'Stopped here') : null))),
    j.state === 'bad' && broke < 0 ? h('p', { class: 'au-lost' }, h('i', { class: 'au-dot s-bad' }), 'The last run failed. Its error does not say at which step.') : null,
    stepCard(j, seq, pick, tapStep)].filter(Boolean));
}

/** When it runs next and where. */
function factsPart(j) {
  const box = j.machine ? boxes.get(j.machine) : null;
  const next = j.next_run && j.next_run > Date.now() / 1000 ? inWords(j.next_run) : null;
  return h('div', { class: 'au-facts rise', style: '--d:.14s' },
    h('div', {}, h('span', { class: 'au-cap' }, next ? 'Next run' : 'Runs'), h('b', {}, j.state === 'off' ? 'Switched off' : next || j.when || 'When asked'),
      next ? h('small', {}, j.when) : null),
    h('div', {}, h('span', { class: 'au-cap' }, 'Runs on'), j.machine
      ? h('a', { class: 'au-mach', href: `/machines#/m/${encodeURIComponent(j.machine)}`, translate: 'no' }, logo(box ? osOf(box) : 'ubuntu', 16), j.machine)
      : h('b', {}, 'Any machine')));
}

/** On a phone: its steps as a list, the tapped one opens under itself. */
function stepsPart(j) {
  const seq = line(j), broke = brokeAt(j, seq);
  pick = startStep(j, seq);
  return h('div', { class: 'au-how rise', style: '--d:.2s' }, h('div', { class: 'au-cap' }, 'How it works'),
    seq.flatMap((x, i) => [h('button', { type: 'button', class: `au-step f-${x.phase}${i === broke ? ' broke' : ''}`, 'data-i': i, 'aria-pressed': String(i === pick), onclick: () => tapStep(i) },
      h('span', { class: 'au-sc' }, stepIcon(x, 16)),
      h('span', { class: 'au-st' }, phaseOf(seq, i) ? h('small', {}, phaseOf(seq, i)) : null, h('b', {}, x.t), i === broke ? h('em', {}, 'Stopped here') : null),
      icon(UI.chev, 14, 'au-go')), i === pick ? stepCard(j, seq, i, tapStep) : null]));
}

/** The registry's own words, folded: what the plain ones above were made from. */
function techPart(j) {
  return h('details', { class: 'au-tech rise', style: '--d:.36s' }, h('summary', {}, 'Technical details'),
    h('dl', {}, [['Name', j.name], ['Trigger', j.raw.trigger], ['Parts', j.raw.parts.join('\n')], ['Outputs', j.raw.outputs], ['Set up in', j.code]].filter(([, v]) => v)
      .flatMap(([k, v]) => [h('dt', {}, k), h('dd', { translate: 'no' }, v)])));
}

function jobPanel(j) {
  const to = data.handoffs.filter(([a]) => a === j.name).map(([, b]) => sky.byName.get(b)).filter(Boolean);
  const from = data.handoffs.filter(([, b]) => b === j.name).map(([a]) => sky.byName.get(a)).filter(Boolean);
  const links = (label, ns) => ns.length ? h('div', { class: 'au-sec rise', style: '--d:.3s' }, h('div', { class: 'au-cap' }, label),
    h('div', { class: 'au-chips' }, ns.map((n) => h('button', { type: 'button', class: `au-chip t-${n.g.tone}`, onclick: () => go(n.g.id, n.j.name) },
      h('i', { class: `au-dot s-${(STATE[n.j.state] || STATE.missing)[0]}` }), n.j.title)))) : null;
  return [
    h('button', { type: 'button', class: 'au-back', onclick: () => go(at.area, null) }, icon(UI.back, 14), `All ${word(at.area || '')}`),
    h('div', { class: 'au-jh rise au-job', style: '--d:0s' }, h('h3', {}, j.title), h('p', {}, j.what || roleWords(j))),
    heroPart(j, to.map((n) => n.j.title)),
    runsPart(j),
    safetyPart(j),
    factsPart(j),
    j.gives.length ? h('div', { class: 'au-get rise', style: '--d:.16s' }, h('div', { class: 'au-cap' }, 'You get'),
      j.gives.map((t) => h('span', {}, giveIcon(t), t))) : null,
    phone() ? stepsPart(j) : null,
    links('Hands work to', to),
    links('Gets work from', from),
    j.why && phone() ? h('div', { class: 'au-why rise', style: '--d:.32s' }, icon(UI.why, 16), h('span', {}, j.why)) : null,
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
  el.body.replaceChildren(...(failing ? [h('div', { class: 'au-side ph' }, failingPanel())] : lvl === 0 ? [h('div', { class: 'au-tiles' }, sky.groups.map((g, i) => tile(g, i)))] : phoneGroup()));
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
      h('small', {}, String(g.count), g.bad ? h('em', {}, ` · ${g.bad} failing`) : null)));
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
    ...g.stars.map((n) => s('circle', { cx: X(n.x).toFixed(1), cy: Y(n.y).toFixed(1), r: n.j.state === 'bad' ? 4 : n.deg >= 3 ? 3.4 : 2.6, class: `s-${(STATE[n.j.state] || STATE.missing)[0]}` })));
}

// ------------------------------------------------------------ wiring

let wasPhone = phone();
addEventListener('resize', () => {
  if (!sky) return;
  if (phone() !== wasPhone) { wasPhone = phone(); sky = layout(data); build(); return; }
  if (!phone()) fit(true);
});
addEventListener('hashchange', () => { if (sky) { readHash(); moved(); } });
addEventListener('keydown', (e) => { if (e.key === 'Escape' && sky) back(); });
const kept = snap.get('workflows');
try { if (kept) take(kept[0], kept[1]); } catch { data = null; sky = null; }  // an old shape: wait for the hub
keepFresh(load, 60000);
void load();
