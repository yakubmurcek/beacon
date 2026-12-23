// Journeys: one agent task from his ask to live, as three lanes (you, an AI, plain code) that play step by step, with
// real times and whose minutes they were; above it who works now, under it the latest journeys and the guardrails.
// Reads GET /api/journey and /api/journey/<id> (hub/journey.py); /journey#<id> opens one task.
// Made to be shown on a shared screen: names, quotes and notes of every task but the example start hidden (the eye
// button shows them until the page is left).
import { $, ago, api, clock, dayShort, emptyState, h, isoDay, num, s, showError, snap } from './shared.js';

/** @typedef {{id: number, who: string, kind: string, at: number, until: number | null, short: string, title: string, detail: string,
 *   chips: [string, string][], meters?: {label: string, used: number, of: number, unit: string}[], note: string, running?: boolean, minutes?: number}} Step */

const STEP_MS = 1700;
const BOARD_MS = 30000;
const LANES = [['you', 'You'], ['ai', 'AI'], ['code', 'Plain code']];
const WHO = { you: 'You', ai: 'AI', code: 'Plain code', idle: 'Nobody' };
const KIND_ICON = { 'Bug fix': 'bug', 'New feature': 'spark', Research: 'search', Task: 'check' };
const ICONS = {
  ask: ['M21 12a8 8 0 0 1-8 8H4l2-3a8 8 0 1 1 15-5Z'],
  word: ['M21 12a8 8 0 0 1-8 8H4l2-3a8 8 0 1 1 15-5Z'],
  answer: ['M9 7 4 12l5 5', 'M4 12h10a6 6 0 0 1 6 6'],
  route: ['M6 3v6a6 6 0 0 0 6 6h6', 'm15 12 3 3-3 3', 'M6 21v-6'],
  pickup: ['M12 3v11', 'm8 10 4 4 4-4', 'M4 17v3h16v-3'],
  work: ['m14 6 4 4', 'M4 20l10-10 3-6 3 3-6 3L4 20Z'],
  ready: ['M12 3 5 6v5c0 5 3 8 7 10 4-2 7-5 7-10V6Z', 'm9 12 2 2 4-4'],
  gate_no: ['M12 3 5 6v5c0 5 3 8 7 10 4-2 7-5 7-10V6Z', 'M12 8v5', 'M12 16v.01'],
  question: ['M9 9a3 3 0 1 1 4 3c-1 .5-1 1-1 2', 'M12 17v.01', 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z'],
  merge: ['M7 7v10', 'M7 7a2 2 0 1 0 0-4 2 2 0 0 0 0 4Z', 'M7 21a2 2 0 1 0 0-4 2 2 0 0 0 0 4Z', 'M17 14a2 2 0 1 0 0-4 2 2 0 0 0 0 4Z', 'M7 7c0 4 4 5 8 5'],
  end: ['M12 3c4 2 6 6 5 11l-2 2H9l-2-2C6 9 8 5 12 3Z', 'M12 8v3', 'm9 16-2 4', 'm15 16 2 4'],
  stopped: ['M9 6v12', 'M15 6v12'],
  wait: ['M12 7v5l3 2', 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z'],
  play: ['M8 5v14l11-7Z'], pause: ['M9 6v12', 'M15 6v12'], prev: ['m14 6-6 6 6 6'], next: ['m10 6 6 6-6 6'],
  eye: ['M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z', 'M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z'],
  noeye: ['M4 4l16 16', 'M9 5.5A10 10 0 0 1 12 5c6 0 10 7 10 7a17 17 0 0 1-3 3.6', 'M6 7.500A17 17 0 0 0 2 12s4 7 10 7a9 9 0 0 0 4-1'],
  bug: ['M8 9a4 4 0 0 1 8 0v6a4 4 0 0 1-8 0Z', 'M4 9l4 2', 'M20 9l-4 2', 'M4 18l4-2', 'M20 18l-4-2', 'M12 11v8'],
  spark: ['M12 3l2 6 6 3-6 3-2 6-2-6-6-3 6-3Z'], search: ['M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14Z', 'm20 20-4-4'], check: ['m5 12 5 5 9-10'],
};

/** @type {any} */
let board = snap.get('journey');
/** @type {any} */
let trip = null;
let at = -1;            // the step in front; -1 = the whole way
let playing = 0;        // the timer of a running replay
let names = false;      // names and quotes of the other tasks, never remembered
let drawn = '';

const icon = (name) => s('svg', { viewBox: '0 0 24 24', class: 'jr-ic', 'aria-hidden': 'true' },
  (ICONS[name] || ICONS.check).map((d) => s('path', { d })));
const isOpen = (t) => names || t.example;
const wantedId = () => Number(location.hash.replace(/\D/g, '')) || board?.example || 0;
const plural = (n, one) => `${num(n)} ${one}${n === 1 ? '' : 's'}`;

/** Minutes in words: `54 min`, `1 h 25 min`, `8 days`. */
function span(min) {
  if (min < 1) return '<1 min';  // the lists give it one short column
  if (min < 60) return `${Math.round(min)} min`;
  if (min < 600) { const m = Math.floor(min % 60); return `${Math.floor(min / 60)} h${m ? ` ${m} min` : ''}`; }
  if (min < 48 * 60) return `${Math.round(min / 60)} h`;
  return `${Math.round(min / 1440)} days`;
}
const mins = (/** @type {Step} */ x) => (x.until ? (x.until - x.at) / 60 : 0);
const running = () => trip?.steps.some((x) => x.running);

// ------------------------------------------------------------------ now: workers, waiting, finished

function workersCard() {
  const busy = new Map(board.running.map((r) => [r.worker, r]));
  const cells = Array.from({ length: Math.max(board.workers, busy.size) }, (_, i) => h('i', { class: busy.has(i + 1) ? 'on' : '' }));
  return h('div', { class: 'jr-stat jr-workers' },
    h('div', { class: 'jr-lab' }, 'Workers busy'),
    h('div', { class: 'jr-row' }, h('b', {}, num(busy.size)), h('span', { class: 'muted' }, `of ${board.workers}`),
      h('span', { class: 'jr-cells', 'aria-hidden': 'true' }, cells)),
    board.running.length
      ? h('div', { class: 'jr-now' }, board.running.slice(0, 3).map((r) => h('a', { href: `#${r.id}`, class: 'jr-nowline' },
        h('i', { class: 'jr-live' }), h('span', {}, isOpen(r) ? r.title : r.kind), h('span', { class: 'muted' }, ago(r.since)))))
      : h('div', { class: 'jr-sub' }, board.queue ? `${plural(board.queue, 'task')} next in line` : 'Nothing in line, all free'));
}

function waitingCard() {
  const w = board.waiting;
  return h('a', { class: 'jr-stat', href: '/decisions' }, h('div', { class: 'jr-lab' }, 'Waiting on you'),
    h('div', { class: 'jr-row' }, h('b', { class: w.count ? 'you' : '' }, num(w.count)), h('span', { class: 'muted' }, w.count === 1 ? 'question' : 'questions'),
      h('span', { class: 'jr-dots', 'aria-hidden': 'true' }, Array.from({ length: Math.min(w.count, 30) }, () => h('i')))),
    h('div', { class: 'jr-sub' }, !w.count ? 'All answered' : w.team ? `${num(w.team)} from the team` : 'Answer in Decisions'));
}

function finishedCard() {
  const total = board.days.reduce((a, d) => a + d.n, 0), max = Math.max(1, ...board.days.map((d) => d.n));
  return h('div', { class: 'jr-stat' }, h('div', { class: 'jr-lab' }, 'Finished by the team'),
    h('div', { class: 'jr-row' }, h('b', {}, num(total)), h('span', { class: 'muted' }, 'tasks'),
      h('span', { class: 'jr-bars', 'aria-hidden': 'true' }, board.days.map((d) => h('i', { class: d.n ? '' : 'z', style: `height:${Math.max(6, 100 * d.n / max)}%` })))),
    h('div', { class: 'jr-sub' }, `Last ${board.days.length} days`));
}

// ------------------------------------------------------------------ the journey

/** Whose minutes they were, as one bar. */
function whoseBar(sum, words = true) {
  const parts = sum.parts.filter((p) => p.minutes > 0);
  const total = parts.reduce((a, p) => a + p.minutes, 0) || 1;
  return h('div', { class: 'jr-whose' },
    h('div', { class: 'jr-bar' }, parts.map((p) => h('i', { class: p.who, style: `flex-grow:${Math.max(p.minutes / total, .02)}`, title: `${WHO[p.who]} ${span(p.minutes)}` }))),
    words && h('div', { class: 'jr-key' }, parts.map((p) => h('span', { class: p.who }, h('i'), `${WHO[p.who]} `, h('b', {}, span(p.minutes))))));
}

const statusWord = (j, live) => (live ? 'Running now' : j.status === 'done' ? 'Finished' : j.status === 'dropped' ? 'Dropped' : j.parked ? 'Set aside' : 'Not finished yet');

function heroHead() {
  const open = isOpen(trip), live = running(), done = trip.status === 'done';
  return h('header', { class: 'jr-head' },
    h('div', { class: 'jr-what' },
      h('div', { class: 'jr-tags' }, h('span', { class: 'jr-kind' }, icon(KIND_ICON[trip.kind]), trip.kind),
        h('span', { class: `jr-state${live ? ' live' : done ? ' done' : ''}` }, statusWord(trip, live))),
      h('h2', {}, open ? trip.title : `Task ${trip.id}, name hidden`)),
    h('div', { class: 'jr-total' },
      h('div', { class: 'jr-row' }, h('b', {}, span(trip.sum.minutes)), h('span', { class: 'muted' }, `${done ? 'from' : 'since'} the ${trip.sum.first > 0 ? 'last ask' : 'ask'}${done ? ' to live' : ''}`)),
      whoseBar(trip.sum)));
}

function pick(i) {
  stop();
  at = i;
  place();
}

function node(/** @type {Step} */ x, i) {
  const row = LANES.findIndex(([w]) => w === x.who);
  if (x.kind === 'wait') {
    return h('button', { class: `jr-node wait ${x.who}`, 'data-i': i, style: `grid-column:${i + 2};grid-row:${row < 0 ? 2 : row + 1}`,
      onclick: () => pick(i), 'aria-label': `${x.title}, ${span(mins(x))}` },
    h('span', { class: 'jr-pill' }, span(mins(x))), h('span', { class: 'jr-name' }, x.who === 'you' ? 'Waits' : 'Idle'));
  }
  return h('button', { class: `jr-node ${x.who} k-${x.kind}${x.running ? ' live' : ''}`, 'data-i': i, style: `grid-column:${i + 2};grid-row:${row + 1}`,
    onclick: () => pick(i), 'aria-label': `${clock(x.at)} ${WHO[x.who]}: ${x.title}` },
  h('span', { class: 'jr-disc' }, icon(x.kind)), h('span', { class: 'jr-name' }, x.short));
}

/** The line through the lanes, one piece per hop so a replay can draw it piece by piece. */
function thread(steps) {
  const y = (x) => { const r = LANES.findIndex(([w]) => w === x.who); return (r < 0 ? 1 : r) * 88 + 32; };
  return s('svg', { class: 'jr-thread', viewBox: `0 0 ${steps.length * 100} 264`, preserveAspectRatio: 'none', 'aria-hidden': 'true' },
    steps.slice(1).map((x, k) => {
      const p = steps[k], x0 = k * 100 + 50, x1 = x0 + 100;
      return s('path', { class: `${x.who}${x.kind === 'wait' || p.kind === 'wait' ? ' gap' : ''}`, 'data-i': k + 1, pathLength: p.kind === 'wait' || x.kind === 'wait' ? null : '1',
        d: `M${x0} ${y(p)}C${x0 + 50} ${y(p)} ${x1 - 50} ${y(x)} ${x1} ${y(x)}` });
    }));
}

function lanes() {
  const st = trip.steps;
  const days = st.map((x, i) => (i === 0 || isoDay(x.at) !== isoDay(st[i - 1].at) ? dayShort(x.at) : ''));
  return h('div', { class: `jr-lanes${st.length > 15 ? ' long' : ''}`, style: `--n:${st.length}` },
    LANES.map(([w, label], r) => h('div', { class: `jr-lane ${w}`, style: `grid-row:${r + 1}` }, h('span', {}, label))),
    h('div', { class: 'jr-wire' }, thread(st)),
    st.map(node),
    st.map((x, i) => h('div', { class: `jr-time${days[i] ? ' day' : ''}`, 'data-i': i, style: `grid-column:${i + 2}` },
      x.kind === 'wait' ? null : clock(x.at), days[i] && h('b', {}, days[i]))));
}

/** The words under a step: never a private task's own ones while names are hidden. */
function detail(/** @type {Step} */ x) {
  const own = ['ask', 'word', 'route', 'question', 'answer'].includes(x.kind);
  if (own && !isOpen(trip)) return x.detail ? 'The words are hidden.' : '';
  return x.detail;
}

const chips = (/** @type {Step} */ x) => (x.chips.length ? h('div', { class: 'jr-chips' }, x.chips.map(([e, t]) => h('span', {}, `${e} ${t}`))) : null);

const money = (/** @type {{unit: string}} */ m) => (m.unit === '$' ? '$' : '');

/** What a run used of what it may use, `53 of 80 min`, each with its bar. */
const meters = (/** @type {Step} */ x) => (x.meters?.length ? h('dl', { class: 'jr-meters' }, x.meters.map((m) => h('div', {},
  h('dt', {}, m.label),
  h('dd', {}, h('b', {}, money(m) ? `$${m.used.toFixed(2)}` : num(m.used)), ` of ${m.unit ? '' : 'at most '}${money(m)}${m.of}${m.unit === 'min' ? ' min' : ''}`),
  h('i', { 'aria-hidden': 'true', style: `--w:${100 * m.used / m.of}%` })))) : null);

function stepWhen(/** @type {Step} */ x) {
  if (x.kind === 'wait' && isoDay(x.at) !== isoDay(x.until)) return `${dayShort(x.at)} to ${dayShort(x.until)}`;
  return x.until && mins(x) >= 1 ? `${clock(x.at)} to ${clock(x.until)}` : clock(x.at);
}

const note = (/** @type {Step} */ x) => (x.note && isOpen(trip)
  ? h('details', { class: 'jr-note' }, h('summary', {}, 'Read its note'), h('p', {}, x.note)) : null);

function card() {
  const x = trip.steps[at];
  if (!x) {
    const facts = trip.steps.slice(trip.sum.first).flatMap((k) => k.chips);
    return h('div', { class: 'jr-card rest' }, h('p', {}, 'Press Play, or tap a step.'),
      facts.length > 0 && h('div', { class: 'jr-chips' }, facts.map(([e, t]) => h('span', {}, `${e} ${t}`))));
  }
  return h('div', { class: `jr-card ${x.who}` },
    h('span', { class: 'jr-disc big' }, icon(x.kind)),
    h('div', { class: 'jr-text' }, h('div', { class: 'jr-by' }, h('b', {}, WHO[x.who]), h('span', {}, x.kind === 'wait' && isoDay(x.at) !== isoDay(x.until) ? stepWhen(x) : `${dayShort(x.at)} · ${stepWhen(x)}`)),
      h('h3', {}, x.title), detail(x) && h('p', {}, detail(x)), meters(x), chips(x), note(x)),
    mins(x) >= 1 ? h('div', { class: 'jr-took' }, h('b', {}, span(mins(x))), h('span', {}, x.kind === 'wait' ? 'waiting' : 'of work')) : null);
}

/** The phone's way: every step written out, top to bottom. */
function list() {
  let day = '';
  return h('ol', { class: 'jr-list' }, trip.steps.map((x, i) => {
    const head = isoDay(x.at) === day ? null : h('span', { class: 'jr-day' }, dayShort(x.at));
    day = isoDay(x.at);
    return h('li', { class: `${x.who}${x.kind === 'wait' ? ' wait' : ''}`, 'data-i': i }, head,
      h('span', { class: 'jr-disc' }, icon(x.kind)),
      h('div', { class: 'jr-text' }, h('div', { class: 'jr-by' }, h('b', {}, WHO[x.who]), h('span', {}, x.kind === 'wait' ? '' : clock(x.at)),
        mins(x) >= 1 && h('em', {}, span(mins(x)))),
      h('h3', {}, x.title), detail(x) && h('p', {}, detail(x)), meters(x), chips(x), note(x)));
  }));
}

function controls() {
  return h('div', { class: 'jr-ctl' },
    h('button', { class: 'jr-btn', 'aria-label': 'Step back', onclick: () => pick(Math.max(0, (at < 0 ? trip.steps.length : at) - 1)) }, icon('prev')),
    h('button', { class: 'primary jr-play', id: 'jr-play', onclick: toggle }, icon('play'), h('span', {}, 'Play')),
    h('button', { class: 'jr-btn', 'aria-label': 'Step forward', onclick: () => pick(Math.min(trip.steps.length - 1, at + 1)) }, icon('next')));
}

/** Marks what is behind, in front and still to come, and shows the front step's card. */
function place() {
  const root = $('jr-hero');
  if (!root || !trip) return;
  root.classList.toggle('going', at >= 0);
  for (const el of root.querySelectorAll('[data-i]')) {
    const i = Number(/** @type {HTMLElement} */ (el).dataset.i);
    el.classList.toggle('now', i === at);
    el.classList.toggle('later', at >= 0 && i > at);
  }
  const way = root.querySelector('.jr-lanes'), front = way?.querySelector('.jr-node.now');
  if (way && front instanceof HTMLElement && way.scrollWidth > way.clientWidth) {
    way.scrollTo({ left: front.offsetLeft - way.clientWidth / 2, behavior: 'smooth' });
  }
  $('jr-card').replaceChildren(card());
  const b = $('jr-play');
  b.replaceChildren(icon(playing ? 'pause' : 'play'), h('span', {}, playing ? 'Pause' : 'Play'));
}

function stop() {
  clearTimeout(playing);
  playing = 0;
}

function tick() {
  if (at >= trip.steps.length - 1) { stop(); place(); return; }
  at += 1;
  playing = window.setTimeout(tick, STEP_MS);
  place();
  const li = document.querySelector('.jr-list li.now');
  if (li instanceof HTMLElement && li.offsetParent) li.scrollIntoView({ block: 'center', behavior: 'smooth' });
}

function toggle() {
  if (playing) { stop(); place(); return; }
  if (at >= trip.steps.length - 1) at = -1;
  tick();
}

// ------------------------------------------------------------------ the latest journeys and the guardrails

function recentRow(j) {
  return h('a', { class: `jr-item${trip?.id === j.id ? ' on' : ''}`, href: `#${j.id}`, 'data-id': j.id },
    h('span', { class: 'jr-disc small' }, icon(KIND_ICON[j.kind])),
    h('span', { class: 'jr-iname' }, h('b', {}, isOpen(j) ? j.title : `${j.kind} ${j.id}`), h('span', { class: 'jr-track', 'aria-hidden': 'true' }, j.track.slice(0, 24).map((w) => h('i', { class: w })))),
    whoseBar(j.sum, false),
    h('span', { class: 'jr-long' }, h('b', {}, span(j.sum.parts.find((p) => p.who === 'ai').minutes)), ' AI'),
    h('span', { class: 'jr-long' }, `${span(j.sum.minutes)} in all`));
}

function hoursBar([lo, hi]) {
  const now = Number(clock(board.now).slice(0, 2));
  return h('div', { class: 'jr-hours' }, h('div', { class: 'jr-hbar', 'aria-hidden': 'true' }, Array.from({ length: 24 }, (_, i) =>
    h('i', { class: `${i >= lo && i < hi ? 'on' : ''}${i === now ? ' now' : ''}` }))), h('span', {}, `Merges only ${lo}:00 to ${hi}:00`));
}

function guard(g) {
  const max = Math.max(1, ...(g.bars || []).map((b) => b.n));
  return h('article', { class: `jr-guard${g.bad ? ' bad' : ''}` },
    h('div', { class: 'jr-gh' }, h('span', { class: 'jr-gi', 'aria-hidden': 'true' }, g.icon), h('h3', {}, g.title)),
    h('div', { class: 'jr-row' }, h('b', { class: g.value === 'Armed' ? 'ok' : '' }, g.value), h('span', { class: 'muted' }, g.unit)),
    h('p', {}, g.line),
    g.bars && h('ul', { class: 'jr-gbars' }, g.bars.slice(0, 4).map((b) => h('li', {}, h('span', {}, b.label), h('i', { style: `--w:${100 * b.n / max}%` }), h('em', {}, num(b.n))))),
    g.facts && h('div', { class: 'jr-chips' }, g.facts.map(([e, t]) => h('span', {}, `${e} ${t}`))),
    g.hours && hoursBar(g.hours),
    g.file && h('code', {}, g.file));
}

// ------------------------------------------------------------------ drawing and loading

function draw() {
  const key = JSON.stringify([board && { ...board, now: 0 }, trip, names]);
  if (key === drawn || !board) return;
  drawn = key;
  $('view').replaceChildren(...[
    h('div', { class: 'jr-top' }, h('h1', {}, 'From your ask to live'),
      h('button', { class: 'jr-btn wide', id: 'jr-eye', 'aria-pressed': String(names), 'aria-label': 'Names of other tasks', onclick: () => { names = !names; draw(); } },
        icon(names ? 'eye' : 'noeye'), h('span', {}, names ? 'Names shown' : 'Names hidden'))),
    h('section', { class: 'jr-stats', 'aria-label': 'Right now' }, workersCard(), waitingCard(), finishedCard()),
    h('section', { class: 'jr-hero', id: 'jr-hero', 'aria-label': 'The journey of one task' }, trip
      ? [heroHead(), lanes(), h('div', { class: 'jr-foot' }, controls(), h('div', { id: 'jr-card' })), list()]
      : board.example ? h('div', { class: 'jr-hold' }) : emptyState('🛰️', 'No agent has worked on a task yet', h('a', { href: '/tasks' }, 'Hand one over in Tasks'))),
    board.recent.length > 0 && h('section', { class: 'jr-recent', 'aria-label': 'Finished lately' }, h('h2', {}, 'Finished lately'), h('div', { class: 'jr-items' }, board.recent.map(recentRow))),
    h('section', { class: 'jr-guards', 'aria-label': 'Guardrails' }, h('h2', {}, 'Guardrails'),
      h('p', { class: 'muted' }, 'Read live from the files that hold them.'), h('div', { class: 'jr-ggrid' }, board.guards.map(guard))),
  ].filter(Boolean));
  place();
}

async function loadBoard() {
  board = await api('/api/journey');
  snap.set('journey', board);
}

let tries = 0;
async function loadTrip(fresh = false) {
  const id = wantedId();
  if (!id) return;
  if (fresh) { stop(); at = -1; tries = 0; trip = snap.get(`journey.${id}`); draw(); }
  const got = await api(`/api/journey/${id}`);
  if (id !== wantedId()) return;  // another one was opened meanwhile
  trip = got;
  if (got.example) snap.set(`journey.${id}`, got);
  if (got.github === 'reading' && tries++ < 10) setTimeout(() => void loadTrip().then(draw).catch(showError), 1200);
}

async function refresh(fresh = false) {
  try {
    const known = Boolean(board);  // the board names the example, so a first visit waits for it
    if (!known) await loadBoard();
    await Promise.all([known && loadBoard(), loadTrip(fresh)]);
    showError(null);
  } catch (e) { showError(e instanceof Error && e.message === 'not found' ? 'No such task.' : e); }
  draw();
}

window.addEventListener('hashchange', () => {
  void refresh(true);
  $('jr-hero')?.scrollIntoView({ block: 'start', behavior: 'smooth' });
});
document.addEventListener('keydown', (e) => {
  if (!trip || e.metaKey || e.ctrlKey || e.altKey || (e.target instanceof Element && e.target.closest('input, textarea, select, dialog'))) return;
  if (e.key === 'ArrowRight') pick(Math.min(trip.steps.length - 1, at + 1));
  else if (e.key === 'ArrowLeft') pick(Math.max(0, (at < 0 ? trip.steps.length : at) - 1));
  else if (e.key === ' ' && !(e.target instanceof HTMLButtonElement)) { e.preventDefault(); toggle(); }
});
setInterval(() => { if (!document.hidden && !playing) void refresh(); }, BOARD_MS);
draw();
void refresh(true);
