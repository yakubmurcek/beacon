// Factory (/factory): how work moves through Beacon, as one loop of six stages. Tap a stage: its own flow, left to right,
// every line saying how the hand-off happens. Tap a part: what it does, where it breaks and what is wrong with it now.
// The second view is how Beacon's pages connect, with the taps that did nothing. The words come from web/factory.json,
// every lamp, number and model live from GET /api/factory (hub/factory.py). Green: a fresh sign it works. Red: broken
// now. Hollow: nothing says either way. One task's own way through this is Journeys, every job behind it Workflows.
import { $, api, emptyState, h, keepFresh, num, s, showError, snap } from './shared.js';
import { icon, PART, UI } from './map-icons.js';
import { GROUPS, PAGES } from './nav-pages.js';

const PHONE = 760, NODE = 56, STAGE = 76;
const STATE = { ok: ['ok', 'Works'], bad: ['bad', 'Needs a look'], unknown: ['off', 'No sign either way'], you: ['you', 'You do this'] };
const WHO = { you: 'you', ai: 'ai', code: 'code' };
// where each stage sits on the loop, as shares of the stage's width and height; clockwise from the left
const SPOT = { chats: [0.1, 0.46], tasks: [0.34, 0.13], agents: [0.66, 0.13], merging: [0.9, 0.46], decisions: [0.66, 0.8], answers: [0.34, 0.8] };
const SHORT = { hook: PART.plug, api: PART.send, timer: UI.clock, channel: PART.live, github: PART.merge, tap: PART.hand, none: PART.stop };
const FACT = { ai: UI.stars, time: UI.clock, limit: PART.gate };
const GROUP_ICON = { team: PART.agent, tasks: PART.tasks, decisions: PART.cards, business: PART.up, system: PART.gear };

/** @type {any} */
let data = null;
/** @type {{view: 'work'|'pages', stage: string|null, pick: string|null}} */
let at = { view: 'work', stage: null, pick: null };
/** @type {Record<string, HTMLElement>} */
const el = {};

const phone = () => innerWidth < PHONE;
const stageOf = (id) => data.stages.find((x) => x.id === id);
const dot = (st) => h('i', { class: `au-dot s-${STATE[st][0]}`, title: STATE[st][1] });
const hand = (name) => (/** @type {Event} */ e) => { e.stopPropagation(); name(); };

// ------------------------------------------------------------ where he is: #<stage>/<part>, #pages/<page>

function readHash() {
  const [a, b] = location.hash.slice(1).split('/').map(decodeURIComponent);
  if (a === 'pages') { at = { view: 'pages', stage: null, pick: pages().some((p) => p.id === b) ? b : null }; return; }
  const st = stageOf(a);
  at = { view: 'work', stage: st ? a : null, pick: st?.cols.flat().includes(b) ? b : null };
}

/** @param {'work'|'pages'} view @param {string|null} [stage] @param {string|null} [pick] */
function go(view, stage = null, pick = null) {
  at = { view, stage, pick };
  const path = [view === 'pages' ? 'pages' : stage, pick].filter(Boolean).join('/');
  history.replaceState(null, '', location.pathname + (path ? `#${path}` : ''));
  document.body.classList.remove('au-still');
  draw();
}

function back() {
  if (at.pick) go(at.view, at.stage);
  else if (at.stage || at.view === 'pages') go('work');
}

// ------------------------------------------------------------ the page's frame

function draw() {
  const held = document.activeElement?.getAttribute('data-k'), was = el.side?.dataset.of, top = el.side?.scrollTop || 0;
  const crumb = (label, on, to) => h('button', { type: 'button', class: `au-crumb${on ? ' cur' : ''}`, 'data-k': `crumb-${label}`, onclick: hand(to) }, on ? h('h2', {}, label) : label);
  const st = at.stage ? stageOf(at.stage) : null;
  const seg = (v, d, label) => h('button', { type: 'button', 'data-k': `view-${v}`, 'aria-pressed': String(at.view === v), onclick: hand(() => go(v)) }, icon(d, 14), label);
  const head = h('div', { class: 'au-head' },
    h('nav', { class: 'au-crumbs', 'aria-label': 'Where you are' }, crumb(at.view === 'pages' ? 'How the pages connect' : 'How work moves', !st, () => go(at.view)),
      st ? [h('span', { class: 'au-sep', 'aria-hidden': 'true' }, '›'), crumb(st.title, true, () => go('work', st.id))] : null),
    h('div', { class: 'fa-switch', role: 'group', 'aria-label': 'Show' }, seg('work', PART.again, 'Work'), seg('pages', UI.cards, 'Pages')));
  el.map = h('div', { class: at.view === 'pages' ? 'fa-pages' : 'fa-map', onclick: back });
  el.side = h('aside', { class: 'fa-side', 'aria-live': 'polite' });
  $('view').replaceChildren(h('section', { class: 'fa' }, head, h('div', { class: 'fa-body' }, el.map, el.side)));
  if (at.view === 'pages') drawPages(); else if (phone()) drawList(); else if (st) drawFlow(st); else drawRing();
  el.side.classList.toggle('sheet', phone() && !!at.pick);
  el.side.replaceChildren(...[phone() && at.pick ? h('button', { type: 'button', class: 'au-x', 'data-k': 'close', 'aria-label': 'Close', onclick: hand(back) }, icon(UI.close, 16)) : null,
    ...(at.view === 'pages' ? pagesSide() : at.pick ? partSide(at.pick) : st ? stageSide(st) : loopSide())].filter(Boolean));
  el.side.dataset.of = location.hash;
  if (was === location.hash) el.side.scrollTop = top;
  if (held) /** @type {HTMLElement|null} */ (document.querySelector(`[data-k="${CSS.escape(held)}"]`))?.focus({ preventScroll: true });
}

// ------------------------------------------------------------ drawing: nodes at a place, lines between their edges

/** @typedef {{x: number, y: number, r: number, right: number, foot: number}} Spot a node's centre, radius, right edge and the foot of its words */

/** A circle with its lamp, name and one line. @param {any} n @param {Spot} p */
function node(n, p, side = false) {
  return h('button', { type: 'button', class: `fa-node who-${WHO[n.who] || 'stage'}${side ? ' side' : ''}${p.r > 30 ? ' big' : ''}${n.lamp === 'bad' ? ' bad' : ''}`, 'data-k': n.key,
    'aria-pressed': n.pressed == null ? null : String(n.pressed), style: `left:${p.x}px;top:${p.y}px`, onclick: hand(n.tap) },
  h('span', { class: 'au-nc' }, icon(PART[n.icon], p.r > 30 ? 30 : 22), n.lamp === 'you' ? null : dot(n.lamp)),
  h('span', { class: 'fa-words' }, h('b', {}, n.title), n.sub ? h('small', {}, n.sub) : null, n.broken ? h('small', { class: 'bad' }, `${n.broken} broken`) : null));
}

/** How a hand-off happens. @param {any} e */
const tag = (e) => h('span', { class: `fa-how v-${e.via}${lit(e)}` }, icon(SHORT[e.via], 12), e.how);

/** A layer for the lines under the nodes. */
function lines(w, hh) {
  const svg = s('svg', { class: 'fa-lines', width: w, height: hh, 'aria-hidden': 'true' });
  svg.append(s('defs', {}, ['flow', 'tap', 'none'].map((k) => s('marker', { id: `fa-${k}`, class: `k-${k}`, viewBox: '0 0 8 8', refX: 7, refY: 4, markerWidth: 7, markerHeight: 7, orient: 'auto' },
    s('path', { d: 'M1 1l6 3-6 3' })))));
  return svg;
}
/** With a part picked, its own hand-offs stand out and the rest step back. */
const lit = (e) => (!at.pick || at.view !== 'work' ? '' : e.from === at.pick || e.to === at.pick ? ' lit' : ' dim');
const kindOf = (e) => (e.via === 'none' ? 'none' : e.via === 'tap' ? 'tap' : 'flow');
const wire = (d, e) => s('path', { class: `fa-line k-${kindOf(e)}${lit(e)}`, d, 'marker-end': `url(#fa-${kindOf(e)})` });

const place = (t, x, y, shift) => { t.style.cssText = `left:${x}px;top:${y}px;transform:translate(${shift},-50%)`; };

// ------------------------------------------------------------ the loop

function drawRing() {
  const w = el.map.clientWidth, hh = stageHeight(560);
  el.map.style.height = `${hh}px`;
  /** @type {Record<string, Spot>} */
  const at6 = {};
  const svg = lines(w, hh);
  el.map.append(svg);
  for (const st of data.stages) {
    const [fx, fy] = SPOT[st.id], x = Math.round(fx * w), y = Math.round(fy * (hh - 90)) + 45;
    const n = node({ ...st, key: st.id, sub: st.head, broken: broken([st]).length, tap: () => go('work', st.id) }, { x, y, r: STAGE / 2, right: 0, foot: 0 });
    el.map.append(n);
    at6[st.id] = { x, y, r: STAGE / 2 + 6, right: x + STAGE / 2 + 6, foot: y - STAGE / 2 + n.offsetHeight + 6 };
  }
  for (const e of data.ring) {
    const [d, tx, ty, shift] = arc(e, at6[e.from], at6[e.to]);
    svg.append(wire(d, e));
    const t = tag(e);
    el.map.append(t);
    place(t, tx, ty, shift);
  }
}

/** One line of the loop: [path, tag x, tag y, tag shift]. Round the outside in quarter turns; the two short cuts to
 * Decisions run inside, side by side. @param {any} e @param {Spot} a @param {Spot} b @returns {[string, number, number, string]} */
function arc(e, a, b) {
  const turn = (x1, y1, x2, y2, upright) => {  // a quarter turn, and its middle
    const [cx, cy] = upright ? [x1, y2] : [x2, y1];
    return /** @type {[string, number, number, string]} */ ([`M${x1} ${y1}Q${cx} ${cy} ${x2} ${y2}`, (x1 + 2 * cx + x2) / 4, (y1 + 2 * cy + y2) / 4, '-50%']);
  };
  const key = `${e.from}>${e.to}`;
  if (key === 'chats>tasks') return turn(a.x, a.y - a.r, b.x - b.r, b.y, true);
  if (key === 'agents>merging') return turn(a.right, a.y, b.x, b.y - b.r, false);
  if (key === 'merging>decisions') return turn(a.x, a.foot, b.right, b.y, true);
  if (key === 'answers>chats') return turn(a.x - a.r, a.y, b.x, b.foot, false);
  if (key === 'agents>decisions') { const x = a.x + 14; return [`M${x} ${a.foot}V${b.y - b.r + 3}`, x - 14, (a.foot + b.y - b.r) / 2, '0']; }
  if (key === 'chats>decisions') {
    const x = b.x - 22, y = a.y;
    return [`M${a.right} ${y}H${x - 60}Q${x} ${y} ${x} ${y + 60}V${b.y - b.r + 5}`, (a.right + x - 60) / 2, y, '-50%'];
  }
  const right = b.x > a.x, x1 = right ? a.right : a.x - a.r, x2 = right ? b.x - b.r : b.right;
  return [`M${x1} ${a.y}H${x2}`, (x1 + x2) / 2, a.y, '-50%'];
}

const stageHeight = (min) => Math.max(min, Math.min(860, innerHeight - el.map.getBoundingClientRect().top - scrollY - 32));

// ------------------------------------------------------------ one stage, left to right

function drawFlow(st) {
  const w = el.map.clientWidth, most = Math.max(...st.cols.map((c) => c.length));
  const hh = stageHeight(Math.max(540, most * 76 + 24));
  el.map.style.height = `${hh}px`;
  const svg = lines(w, hh);
  el.map.append(svg);
  /** @type {Record<string, Spot>} */
  const spots = {};
  const edge = 84, step = (w - 2 * edge) / Math.max(1, st.cols.length - 1);
  const crowd = st.cols.findIndex((c) => c.length > 4);  // its fan needs the width: the column before it moves left
  st.cols.forEach((/** @type {string[]} */ col, /** @type {number} */ ci) => {
    const dense = col.length > 4;  // many ways: names beside the circles, so a row needs less height and stays readable
    const gap = Math.min(190, (hh - 24) / col.length);
    const drawn = col.map((id, i) => {
      const p = data.parts[id], x = Math.round(edge + ci * step) - (dense ? 36 : ci > 0 && ci === crowd - 1 ? 48 : 0), y = Math.round(hh / 2 + (i - (col.length - 1) / 2) * gap) - (dense ? 0 : 22);
      const n = node({ ...p, key: id, sub: short(p), pressed: at.pick === id, tap: () => go('work', st.id, at.pick === id ? null : id) }, { x, y, r: NODE / 2, right: 0, foot: 0 }, dense);
      el.map.append(n);
      return { id, x, y, n };
    });
    const right = Math.max(...drawn.map((d) => d.x - NODE / 2 + d.n.offsetWidth));
    for (const { id, x, y, n } of drawn) {
      spots[id] = { x, y, r: NODE / 2 + 5, right: (dense ? right : x + NODE / 2) + 5, foot: y - NODE / 2 + n.offsetHeight + 4 };
    }
  });
  for (const e of st.lines) drawLine(st, e, spots, svg);
}

/** A part's line under its name: its number with what it counts (`unit`, or [fine, broken]); a part without a unit
 * shows none. The full sentence is one tap away. */
function short(p) {
  if (p.n == null || !p.unit) return '';
  if (p.n === 0 && p.lamp === 'unknown') return 'quiet';
  const unit = Array.isArray(p.unit) ? p.unit[p.lamp === 'bad' ? 1 : 0] : p.unit;
  return `${p.n ? num(p.n) : 'none'} ${unit}`;
}

/** One hand-off. A fan out carries its tags by the targets, a fan in by the sources, so tags never pile up; lines into
 * one part that happen the same way share one tag. */
function drawLine(st, e, spots, svg) {
  const a = spots[e.from], b = spots[e.to];
  const into = st.lines.filter((x) => x.to === e.to), outs = st.lines.filter((x) => x.from === e.from);
  const same = into.length > 1 && into.every((x) => x.how === e.how);
  const t = !same || into[0] === e ? tag(e) : null;
  if (t) el.map.append(t);
  if (Math.abs(a.x - b.x) < 2) {  // the one below reaches up
    svg.append(wire(`M${a.x} ${a.y - a.r}V${b.foot + 4}`, e));
    if (t) place(t, a.x, (a.y - a.r + b.foot) / 2, '-50%');
    return;
  }
  const x1 = a.right, x2 = b.x - b.r, how = shape({ same, into: into.length > 1, outs: outs.length > 1 }, x2 - x1);
  const lead = Math.min((t?.offsetWidth || 100) + 22, (x2 - x1) * 0.66);
  const c1 = how === 'start' ? x1 + lead : x1, c2 = how === 'end' ? x2 - lead : how === 'middle' ? x2 : x2 - 8, m = (c1 + c2) / 2;
  svg.append(wire(`M${x1} ${a.y}H${c1}C${m} ${a.y} ${m} ${b.y} ${c2} ${b.y}H${x2}`, e));
  if (!t) return;
  /** @type {Record<string, [number, number, string]>} */
  const spot = { above: [b.x, b.y - b.r - 18, '-50%'], end: [x2 - 12, b.y, '-100%'], start: [x1 + 6, a.y, '0'], middle: [(x1 + x2) / 2, (a.y + b.y) / 2, '-50%'] };
  place(t, ...spot[how]);
}

/** Where a line's tag sits: at its end, its start, its middle, or above the circle when a shared tag has no room.
 * A line that shares both its ends has only its middle for itself. */
function shape(line, room) {
  if (line.same) return room < 180 ? 'above' : 'end';
  if (line.into === line.outs) return 'middle';
  return line.outs ? 'end' : 'start';
}

// ------------------------------------------------------------ a phone: the same loop and flows as a list

function drawList() {
  const st = at.stage ? stageOf(at.stage) : null;
  el.map.classList.add('list');
  const row = (n, how) => [how ? tag(how) : null, node(n, { x: 0, y: 0, r: NODE / 2, right: 0, foot: 0 }, true)];
  if (!st) {
    el.map.append(...data.stages.flatMap((x, i) => row({ ...x, key: x.id, sub: x.head, tap: () => go('work', x.id) }, i ? data.ring[i - 1] : null)).filter(Boolean));
    return;
  }
  el.map.append(...st.cols.flat().flatMap((id) => {
    const p = data.parts[id];
    return row({ ...p, key: id, sub: p.now, tap: () => go('work', st.id, id) }, st.lines.find((e) => e.to === id));
  }).filter(Boolean));
}

// ------------------------------------------------------------ the panel beside the map

const cap = (text) => h('div', { class: 'au-cap' }, text);
const more = (href, d, text) => h('a', { class: 'au-more', href }, icon(d, 14), text, icon(UI.chev, 14));

/** Parts as rows: the lamp, the name and what is going on. */
const partRows = (ids) => h('ul', { class: 'au-list' }, ids.map(([stage, id]) => {
  const p = data.parts[id];
  return h('li', {}, h('button', { type: 'button', class: 'au-row', 'data-k': `row-${id}`, onclick: hand(() => go('work', stage, id)) }, dot(p.lamp),
    h('span', {}, h('b', {}, p.title), h('small', { class: p.lamp === 'bad' ? 'bad' : null }, p.now)), icon(UI.chev, 14, 'au-go')));
}));

/** The broken parts of these stages, each once: a part drawn in two flows is one problem. */
function broken(stages) {
  const seen = new Set();
  return stages.flatMap((st) => st.cols.flat().map((id) => [st.id, id])).filter(([, id]) => {
    const p = data.parts[id];
    if (p.lamp !== 'bad' || seen.has(p.reads)) return false;
    seen.add(p.reads);
    return true;
  });
}

function loopSide() {
  const bad = broken(data.stages), dark = data.stages.filter((x) => x.lamp === 'unknown').length;
  return [
    h('div', { class: 'au-sh' }, h('div', {}, h('h3', {}, bad.length ? `${bad.length} broken now` : dark ? 'Nothing seen broken' : 'Nothing is broken'), h('p', {}, bad.length ? 'Tap one to see where it sits.' : 'Tap a stage to look inside.'))),
    bad.length ? partRows(bad) : null,
    dark ? h('p', { class: 'fa-calm' }, dot('unknown'), `${dark} of ${data.stages.length} stages with no sign either way`) : null,
    h('div', { class: 'fa-links' }, more('/journey', PART.again, 'Follow one task in Journeys'), more('/map', PART.gear, 'Every job in Workflows')),
  ];
}

function stageSide(st) {
  const bad = broken([st]), quiet = st.unknown;
  return [
    h('div', { class: 'au-sh' }, h('div', {}, h('h3', {}, st.title), h('p', {}, st.say))),
    bad.length ? h('div', { class: 'au-sec' }, cap('Broken now'), partRows(bad)) : h('p', { class: 'fa-calm' }, dot(st.lamp), st.lamp === 'ok' ? 'Nothing is broken here' : 'No live sign from here'),
    quiet ? h('p', { class: 'fa-calm' }, dot('unknown'), `${quiet} ${quiet === 1 ? 'part' : 'parts'} with no sign either way`) : null,
    h('p', { class: 'au-hint' }, 'Tap any part to see what it does.'),
  ];
}

function partSide(id) {
  const p = data.parts[id], [cls, word] = STATE[p.lamp], where = p.place;
  const at2 = where.kind === 'machine' ? PART.server : where.kind === 'github' ? PART.merge : where.kind === 'you' ? PART.you : PART.server;
  return [
    h('button', { type: 'button', class: 'au-back', 'data-k': 'back', onclick: hand(back) }, icon(UI.back, 14), stageOf(at.stage).title),
    h('div', { class: 'au-sh' }, h('div', {}, h('h3', {}, p.title))),
    h('div', { class: `au-hero s-${cls}` }, h('div', { class: 'au-ht' }, p.lamp === 'you' ? icon(PART.you, 16) : dot(p.lamp), h('b', {}, word)), h('p', {}, p.now)),
    h('div', { class: 'fa-facts' },
      where.href ? h('a', { href: where.href, translate: 'no' }, icon(at2, 14), where.name) : h('span', {}, icon(at2, 14), where.name),
      p.who === 'code' ? h('span', {}, icon(PART.gear, 14), 'No AI') : null,
      p.facts.map(([k, text]) => h('span', { class: k === 'ai' ? 'ai' : null }, icon(FACT[k], 14), text))),
    h('div', { class: 'au-sec' }, cap('What it does'), p.what.map((t) => h('p', { class: 'fa-say' }, t))),
    p.breaks.length ? h('div', { class: 'au-sec' }, cap('Where it breaks'), p.breaks.map((t) => h('p', { class: 'fa-say brk' }, icon(PART.crack, 16), h('span', {}, t)))) : null,
    p.link ? more(p.link[1], PART.open, p.link[0]) : null,
  ];
}

// ------------------------------------------------------------ how the pages connect

/** Beacon's pages with where their taps lead: pages that share an address are one; another app's page has no `code`. */
function pages() {
  /** @type {any[]} */
  const out = [];
  for (const p of PAGES) {
    const path = p.href.split('#')[0], twin = out.find((x) => x.path === path);
    if (twin) { twin.label += ` · ${p.label}`; continue; }
    const code = data.pages.find((x) => x.path === path), dead = data.taps?.pages[path] || [];
    const n = dead.reduce((a, x) => a + x.n, 0);
    out.push({ ...p, path, code, dead, n, lamp: n ? 'bad' : data.taps?.measured.includes(path) ? 'ok' : 'unknown' });
  }
  return out;
}
const nowhere = (p) => p.code && !p.code.to.length && !p.code.every && !p.code.data;

function drawPages() {
  const all = pages(), pick = all.find((p) => p.id === at.pick);
  const pill = (p) => h('button', { type: 'button', class: `fa-page${pick && !near(pick, p) ? ' far' : ''}`, 'data-k': p.id, 'data-p': p.path, 'aria-pressed': String(pick === p),
    onpointerenter: () => { if (!pick && !phone()) pageLines(all, p); }, onpointerleave: () => { if (!pick && !phone()) pageLines(all, null); },
    onclick: hand(() => go('pages', null, pick === p ? null : p.id)) }, dot(p.lamp), h('b', {}, p.label), p.n ? h('em', {}, num(p.n)) : nowhere(p) ? icon(PART.stop, 14, 'fa-end') : null);
  el.map.append(h('div', { class: 'fa-cols' }, GROUPS.map((g) => h('section', {}, h('div', { class: 'au-ch' }, icon(GROUP_ICON[g.key], 14), g.label),
    all.filter((p) => p.group === g.key).map(pill)))));
  if (!phone()) pageLines(all, pick);
}

/** The links between the pages: all of them faint, or only those of the page he picked or points at. */
function pageLines(all, pick) {
  const box = el.map.getBoundingClientRect(), svg = lines(box.width, el.map.scrollHeight);
  el.map.querySelector('.fa-lines')?.remove();
  el.map.prepend(svg);
  const spot = (path) => {
    const r = el.map.querySelector(`[data-p="${path}"]`)?.getBoundingClientRect();
    return r && { l: r.left - box.left, r: r.right - box.left, y: r.top - box.top + r.height / 2 };
  };
  const links = all.flatMap((p) => (p.code?.to || []).map((to) => [p.path, to])).filter((x) => !pick || x.includes(pick.path));
  for (const [from, to] of links) {
    const a = spot(from), b = spot(to);
    if (!a || !b) continue;
    const look = !pick ? 'faint' : pick.path === from ? 'out' : 'in';
    svg.append(s('path', { class: `fa-line k-flow ${look}`, d: bend(a, b), 'marker-end': pick ? 'url(#fa-flow)' : null }));
  }
}

/** From one page to another: round the right side within a column, else across the gap between them. */
function bend(a, b) {
  if (Math.abs(a.l - b.l) < 4) return `M${a.r} ${a.y}C${a.r + 26} ${a.y} ${b.r + 26} ${b.y} ${b.r + 2} ${b.y}`;
  const [x1, x2] = a.l < b.l ? [a.r, b.l - 2] : [a.l, b.r + 2], m = (x1 + x2) / 2;
  return `M${x1} ${a.y}C${m} ${a.y} ${m} ${b.y} ${x2} ${b.y}`;
}

const near = (a, b) => a === b || a.code?.every || a.code?.to.includes(b.path) || b.code?.to.includes(a.path);

function pagesSide() {
  const all = pages(), p = all.find((x) => x.id === at.pick);
  if (p) return pageSide(all, p);
  const dead = all.filter((x) => x.n).sort((a, b) => b.n - a.n), ends = all.filter(nowhere);
  const rows = (list, say) => h('ul', { class: 'au-list' }, list.map((x) => h('li', {}, h('button', { type: 'button', class: 'au-row', 'data-k': `row-${x.id}`, onclick: hand(() => go('pages', null, x.id)) },
    dot(x.lamp), h('span', {}, h('b', {}, x.label), h('small', {}, say(x))), icon(UI.chev, 14, 'au-go')))));
  return [
    h('div', { class: 'au-sh' }, h('div', {}, h('h3', {}, 'Dead ends'), h('p', {}, 'Tap a page to see where it leads.'))),
    data.taps ? h('div', { class: 'au-sec' }, cap(`Your taps that did nothing, ${data.taps.days} days`), dead.length ? rows(dead, (x) => `${x.n} ${x.n === 1 ? 'tap' : 'taps'} did nothing`) : h('p', { class: 'fa-calm' }, dot('ok'), 'None')) : null,
    ends.length ? h('div', { class: 'au-sec' }, cap('Lead to no other page'), rows(ends, () => 'Only the menu leads out')) : null,
    more('/usage-map', PART.hand, 'How you use each page'),
  ];
}

function pageSide(all, p) {
  const chip = (path) => { const x = all.find((y) => y.path === path); return x && h('button', { type: 'button', class: 'au-chip', 'data-k': `chip-${x.id}`, onclick: hand(() => go('pages', null, x.id)) }, dot(x.lamp), x.label); };
  const list = (label, paths) => (paths.length ? h('div', { class: 'au-sec' }, cap(label), h('div', { class: 'au-chips' }, paths.map(chip))) : null);
  const from = all.filter((x) => x.code?.to.includes(p.path)).map((x) => x.path);
  return [
    h('button', { type: 'button', class: 'au-back', 'data-k': 'back', onclick: hand(back) }, icon(UI.back, 14), 'All pages'),
    h('div', { class: 'au-sh' }, h('div', {}, h('h3', {}, p.label))),
    p.dead.length ? h('div', { class: 'au-sec' }, cap('Did nothing when tapped'), p.dead.slice(0, 8).map((x) => h('p', { class: 'fa-say brk' }, icon(PART.stop, 16), h('span', {}, x.label || x.what || 'Somewhere on the page', h('b', {}, ` ${x.n}×`))))) : null,
    p.code ? list('Its taps lead to', p.code.to) : h('p', { class: 'fa-calm' }, dot('unknown'), 'Another app, so its links are not known here'),
    p.code?.every ? h('p', { class: 'fa-calm' }, icon(UI.cards, 14), 'It lists every page') : null,
    p.code?.data ? h('p', { class: 'fa-calm' }, icon(PART.open, 14), 'Some links depend on what it shows') : null,
    nowhere(p) ? h('p', { class: 'fa-calm' }, icon(PART.stop, 14), 'Only the menu leads out of it') : null,
    list('You get here from', from),
    from.length ? null : h('p', { class: 'fa-calm' }, icon(PART.stop, 14), p.hidden ? 'Only search or a full page list opens it' : 'Only the menu opens it'),
    more(p.href, PART.open, 'Open the page'),
  ];
}

// ------------------------------------------------------------ wiring

function take(d) {
  data = d;
  readHash();
  draw();
}

/** The same answer again: nothing to draw, so what he reads stays where it is. */
const same = (d) => !!data && JSON.stringify({ ...d, read_at: 0 }) === JSON.stringify({ ...data, read_at: 0 });

async function load() {
  try {
    const d = await api('/api/factory');
    snap.set('factory', { ...d, taps: null });  // his own taps stay out of the browser's copy
    document.body.classList.toggle('au-still', !!data);
    if (!same(d)) take(d);
    showError(null);
  } catch (e) {
    if (data) showError(e);
    else $('view').replaceChildren(emptyState('🏭', String(/** @type {any} */ (e).message || e)));
  }
}

let width = innerWidth;
addEventListener('resize', () => { if (data && innerWidth !== width) { width = innerWidth; document.body.classList.add('au-still'); draw(); } });
addEventListener('hashchange', () => { if (data) { readHash(); draw(); } });
addEventListener('keydown', (e) => { if (e.key === 'Escape' && !e.defaultPrevented && data) back(); });
const kept = snap.get('factory');
try { if (kept) take(kept); } catch { data = null; }  // an old shape: wait for the hub
keepFresh(load, 60000);
void load();
