// Journeys: what the agents do now, what waits on him, and how any of their tasks went, as three lanes (you, an AI, code)
// that play step by step, with real times and whose minutes they were. It opens on the task being worked on, else one
// that waits on him, else the last finished. Reads GET /api/journey and /api/journey/<id> (hub/journey.py); /journey#<id>
// opens one task. "Hide names" covers every task's name, quotes and notes, and this device remembers it.
import { $, ago, api, clock, dayShort, emptyState, h, isoDay, num, s, showError, snap, usd } from './shared.js';

/** @typedef {{id: number, who: string, kind: string, at: number, until: number | null, short: string, title: string, detail: string,
 *   chips: [string, string][], open?: boolean, question_id?: number, meters?: {label: string, used: number, of: number, unit: string}[], note: string, running?: boolean, minutes?: number}} Step */

const STEP_MS = 1700;
const BOARD_MS = 30000;
const LIST_ENDS = 4;    // the latest steps a phone shows before the fold
const LANES = [['you', 'You'], ['ai', 'AI'], ['code', 'Code']];
const WHO = { you: 'You', ai: 'AI', code: 'Code', idle: 'Nobody' };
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
  coin: ['M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18Z', 'M15 9c-.5-1-1.6-1.5-3-1.5-1.7 0-3 .8-3 2.2 0 3 6 1.6 6 4.6 0 1.4-1.3 2.2-3 2.2-1.4 0-2.5-.5-3-1.5', 'M12 6v12'],
  task: ['M5 4h14v16H5Z', 'm9 12 2 2 4-4'],
  play: ['M8 5v14l11-7Z'], pause: ['M9 6v12', 'M15 6v12'], prev: ['m14 6-6 6 6 6'], next: ['m10 6 6 6-6 6'],
  eye: ['M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z', 'M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6Z'],
  noeye: ['M4 4l16 16', 'M9 5.5A10 10 0 0 1 12 5c6 0 10 7 10 7a17 17 0 0 1-3 3.6', 'M6 7.500A17 17 0 0 0 2 12s4 7 10 7a9 9 0 0 0 4-1'],
  bug: ['M8 9a4 4 0 0 1 8 0v6a4 4 0 0 1-8 0Z', 'M4 9l4 2', 'M20 9l-4 2', 'M4 18l4-2', 'M20 18l-4-2', 'M12 11v8'],
  spark: ['M12 3l2 6 6 3-6 3-2 6-2-6-6-3 6-3Z'], search: ['M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14Z', 'm20 20-4-4'], check: ['m5 12 5 5 9-10'],
};

const HIDE = 'journey.hideNames';
function hiddenHere() { try { return localStorage.getItem(HIDE) === '1'; } catch { return false; } }
function setNames(on) {
  names = on;
  try { if (on) localStorage.removeItem(HIDE); else keepHidden(); } catch { /* blocked: for this visit only */ }
  draw();
}
/** A full storage must not bring the names back on the next load: kept answers make room, they are read again anyway. */
function keepHidden() {
  try { localStorage.setItem(HIDE, '1'); } catch {
    for (const k of Object.keys(localStorage)) if (k.startsWith('hub.snap.')) localStorage.removeItem(k);
    localStorage.setItem(HIDE, '1');
  }
}
// Back can bring this page back as it was left: hidden meanwhile in another tab means hidden here too.
addEventListener('pageshow', (e) => { if (e.persisted && names && hiddenHere()) { names = false; draw(); } });
addEventListener('storage', (e) => { if (e.key === HIDE && names === hiddenHere()) { names = !names; draw(); } });

/** @type {any} */
let board = snap.get('journey');
/** @type {any} */
let trip = null;
let at = -1;            // the step in front; -1 = the whole way
let playing = 0;        // the timer of a running replay
let names = !hiddenHere();  // read before anything is drawn, so a hidden name never flashes
let chosen = 0;         // the task the page opened on: it stays in front when the work moves on
let gone = 0;           // an address that names no task
let limitsOpen = false;
let allSteps = false;   // the phone's list shows every step, not only the first and the latest
let drawn = '';

const icon = (name) => s('svg', { viewBox: '0 0 24 24', class: 'jr-ic', 'aria-hidden': 'true' },
  (ICONS[name] || ICONS.check).map((d) => s('path', { d })));
// a task filed only to ask him something is named "Decide: …": the word says nothing the page does not
const ASKED = /^Decide:\s*/i;
const label = (t) => (names ? (ASKED.test(t.title) && t.question) || t.title.replace(ASKED, '') : `${t.kind} ${t.id}`);
const hashId = () => Number(location.hash.replace(/\D/g, '')) || 0;
const wantedId = () => hashId() || chosen || board?.open || 0;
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

const jump = (id) => () => $(id)?.scrollIntoView({ block: 'start', behavior: 'smooth' });

function workersCard() {
  const busy = new Set(board.running.map((r) => r.worker)), now = board.running;
  const cells = Array.from({ length: Math.max(board.workers, busy.size) }, (_, i) => h('i', { class: busy.has(i + 1) ? 'on' : '' }));
  return h('button', { type: 'button', class: 'jr-stat', onclick: jump('jr-now') }, h('span', { class: 'jr-lab' }, 'Workers busy'),
    h('span', { class: 'jr-row' }, h('b', {}, num(busy.size)), board.workers > 0 && h('span', { class: 'muted' }, `of ${board.workers}`),
      h('span', { class: 'jr-cells', 'aria-hidden': 'true' }, cells)),
    h('span', { class: 'jr-sub' }, now.length ? `${label(now.at(-1))}${now.length > 1 ? `, +${now.length - 1} more` : ''}`
      : board.queue ? `${num(board.queue)} next in line` : 'All free'));
}

function waitingCard() {
  const w = board.waiting;
  return h('a', { class: 'jr-stat', href: '/decisions' }, h('span', { class: 'jr-lab' }, 'Waiting on you'),
    h('span', { class: 'jr-row' }, h('b', { class: w.count ? 'you' : '' }, num(w.count)), h('span', { class: 'muted jr-unit' }, w.count === 1 ? 'question' : 'questions'),
      h('span', { class: 'jr-dots', 'aria-hidden': 'true' }, Array.from({ length: Math.min(w.count, 30) }, () => h('i')))),
    h('span', { class: 'jr-sub' }, w.count ? `Oldest ${ago(w.oldest)}` : 'All answered'));
}

function finishedCard() {
  const total = board.days.reduce((a, d) => a + d.n, 0), max = Math.max(1, ...board.days.map((d) => d.n));
  return h('button', { type: 'button', class: 'jr-stat', onclick: jump('jr-recent') }, h('span', { class: 'jr-lab' }, 'Finished'),
    h('span', { class: 'jr-row' }, h('b', {}, num(total)), h('span', { class: 'muted jr-unit' }, `in ${board.days.length} days`),
      h('span', { class: 'jr-bars', 'aria-hidden': 'true' }, board.days.map((d) => h('i', { class: d.n ? '' : 'z', style: `height:${Math.max(6, 100 * d.n / max)}%` })))),
    h('span', { class: 'jr-sub' }, `${num(board.days.at(-1)?.n)} today`));
}

/** A row opens its journey; the one already in front only scrolls there. */
const row = (t, cls, ...kids) => h('a', { class: `jr-item ${cls}${wantedId() === t.id ? ' on' : ''}`, href: `#${t.id}`, 'data-id': t.id,
  'aria-current': wantedId() === t.id ? 'true' : null, onclick: () => { if (hashId() === t.id) jump('jr-hero')(); } }, ...kids);

function nowSection() {
  const since = (t) => span((board.now - t.since) / 60);
  const rows = [
    ...board.running.map((t) => row(t, 'now ai live', h('span', { class: 'jr-disc small' }, icon('work')),
      h('span', { class: 'jr-iname' }, h('b', {}, label(t)), h('span', { class: 'jr-sub' }, `Worker ${t.worker}`)),
      h('span', { class: 'jr-long' }, h('b', {}, since(t)), h('span', {}, ' at work')))),
    ...(board.waits || []).map((t) => row(t, 'now you', h('span', { class: 'jr-disc small' }, icon('question')),
      h('span', { class: 'jr-iname' }, h('b', {}, label(t)), names && !ASKED.test(t.title) && h('span', { class: 'jr-sub' }, t.question)),
      h('span', { class: 'jr-long' }, h('b', {}, since(t)), h('span', {}, ' waiting')))),
  ];
  const more = (board.waits_all || 0) - (board.waits || []).length;
  return h('section', { class: 'jr-recent', id: 'jr-now', 'aria-label': 'Now' }, h('h2', {}, 'Now'),
    rows.length ? h('div', { class: 'jr-items jr-nows' }, rows, more > 0 && h('a', { class: 'jr-more', href: '/decisions' }, `${more} more waiting for you`))
      : h('p', { class: 'jr-quiet' }, icon('check'), 'No agent at work, no task waits for you'));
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

const asksNow = () => trip.steps.findLast((x) => x.kind === 'question' && x.open);

function status() {
  if (running()) return ['live', 'Running now'];
  if (trip.status === 'done') return ['done', 'Finished'];
  if (trip.status === 'dropped') return ['', 'Dropped'];
  if (asksNow()) return ['waits', 'Waiting on you'];
  return ['', trip.parked ? 'Set aside' : 'Not finished yet'];
}

/** What he may want next to the name: the card to answer, the task, the change itself, and what it cost. */
function facts() {
  const link = (cls, href, ic, text, out) => h('a', { class: `jr-link ${cls}`, href, ...(out ? { target: '_blank', rel: 'noopener' } : {}) }, icon(ic), text);
  const open = asksNow();
  return h('div', { class: 'jr-facts' },
    open && link('answer', `/decisions?new=${open.question_id}`, 'answer', 'Answer'),
    link('', `/tasks#/task/${trip.id}`, 'task', 'Open task'),
    names && trip.prs.map((url) => link('', url, 'merge', `Change ${url.split('/').pop()}`, true)),  // its address names the project
    trip.sum.usd > 0 && h('span', { class: 'jr-fact', title: 'The AI work at list prices' }, icon('coin'), `${usd(trip.sum.usd)} API value`));
}

function heroHead() {
  const done = trip.status === 'done', [cls, word] = status();
  return h('header', { class: 'jr-head' },
    h('div', { class: 'jr-what' },
      h('div', { class: 'jr-tags' }, h('span', { class: 'jr-kind' }, icon(KIND_ICON[trip.kind]), trip.kind),
        h('span', { class: `jr-state ${cls}` }, word)),
      h('h2', {}, label(trip)), facts()),
    h('div', { class: 'jr-total' },
      h('div', { class: 'jr-row' }, h('b', {}, span(trip.sum.minutes)), h('span', { class: 'muted' }, `${done ? 'from' : 'since'} ${trip.sum.first > 0 ? 'your last ask' : trip.steps[0].who === 'you' ? 'your ask' : 'the start'}`)),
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

/** The words under a step: never the task's own ones while names are hidden. */
function detail(/** @type {Step} */ x) {
  const own = ['ask', 'word', 'route', 'question', 'answer'].includes(x.kind);
  if (own && !names) return x.detail ? 'Words hidden' : '';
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

const note = (/** @type {Step} */ x) => (x.note && names
  ? h('details', { class: 'jr-note' }, h('summary', {}, 'Read its note'), h('p', {}, x.note)) : null);

/** The step the card tells about: the one he picked, else where the task stands (its open question, else the last step). */
const front = () => trip.steps[at] || asksNow() || trip.steps.findLast((x) => x.kind !== 'wait') || trip.steps[0];

function card() {
  const x = front();
  return h('div', { class: `jr-card ${x.who}` },
    h('span', { class: 'jr-disc big' }, icon(x.kind)),
    h('div', { class: 'jr-text' }, h('div', { class: 'jr-by' }, h('b', {}, WHO[x.who]), h('span', {}, x.kind === 'wait' && isoDay(x.at) !== isoDay(x.until) ? stepWhen(x) : `${dayShort(x.at)} · ${stepWhen(x)}`)),
      h('h3', {}, x.title), detail(x) && h('p', {}, detail(x)), meters(x), chips(x), note(x)),
    mins(x) >= 1 ? h('div', { class: 'jr-took' }, h('b', {}, span(mins(x))), h('span', {}, x.kind === 'wait' ? 'waiting' : 'of work')) : null);
}

/** The phone's way: every step written out, top to bottom. */
function list() {
  let day = '';
  const n = trip.steps.length, hidden = n > LIST_ENDS + 3 ? n - LIST_ENDS - 1 : 0;  // the first one, then the latest
  const folded = hidden > 0 && !allSteps;
  const ol = h('ol', { class: `jr-list${allSteps || !hidden ? ' all' : ''}` }, trip.steps.map((x, i) => {
    // the first step after the fold says its day again: the step that said it is folded away
    const again = folded && i === hidden + 1 && isoDay(x.at) === day && day !== isoDay(trip.steps[0].at);
    const head = isoDay(x.at) === day && !again ? null : h('span', { class: `jr-day${again ? ' again' : ''}` }, dayShort(x.at));
    day = isoDay(x.at);
    return h('li', { class: `${x.who}${x.kind === 'wait' ? ' wait' : ''}${i > 0 && i <= hidden ? ' mid' : ''}`, 'data-i': i }, head,
      h('span', { class: 'jr-disc' }, icon(x.kind)),
      h('div', { class: 'jr-text' }, h('div', { class: 'jr-by' }, h('b', {}, WHO[x.who]), h('span', {}, x.kind === 'wait' ? '' : clock(x.at)),
        mins(x) >= 1 && h('em', {}, span(mins(x)))),
      h('h3', {}, x.title), detail(x) && h('p', {}, detail(x)), meters(x), chips(x), note(x)));
  }));
  if (hidden) ol.children[0].after(h('li', { class: 'jr-fold' }, h('button', { type: 'button', onclick: () => { allSteps = true; ol.classList.add('all'); } }, `Show ${hidden} steps in between`)));
  return ol;
}

const stepBack = () => pick(Math.max(0, (at < 0 ? trip.steps.length - 1 : at) - 1));
const stepOn = () => pick(Math.min(trip.steps.length - 1, at + 1));

function controls() {
  return h('div', { class: 'jr-ctl' },
    h('button', { class: 'jr-btn', 'aria-label': 'Step back', onclick: stepBack }, icon('prev')),
    h('button', { class: 'jr-btn jr-play', id: 'jr-play', onclick: toggle }),
    h('button', { class: 'jr-btn', 'aria-label': 'Step forward', onclick: stepOn }, icon('next')));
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
  const way = root.querySelector('.jr-lanes'), ahead = way?.querySelector('.jr-node.now');
  if (way && ahead instanceof HTMLElement && way.scrollWidth > way.clientWidth) {
    way.scrollTo({ left: ahead.offsetLeft - way.clientWidth / 2, behavior: 'smooth' });
  }
  if (way && at < 0) way.scrollLeft = way.scrollWidth;  // a long one opens where the task stands now
  $('jr-card').replaceChildren(card());
  const b = $('jr-play');
  b.replaceChildren(icon(playing ? 'pause' : 'play'));
  b.setAttribute('aria-label', playing ? 'Pause' : 'Play');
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

// ------------------------------------------------------------------ the latest journeys and the limits

/** How the work went, in words: how many steps and how often it needed him after his ask. @param {string[]} track */
function stepsOf(track) {
  const again = track.slice(1).filter((w) => w === 'you').length;
  return plural(track.length, 'step') + (again ? ` · you stepped in ${again === 1 ? 'once' : `${again} times`}` : '');
}

function recentRow(j) {
  return row(j, '',
    h('span', { class: 'jr-disc small' }, icon(KIND_ICON[j.kind])),
    h('span', { class: 'jr-iname' }, h('b', {}, label(j)), h('span', { class: 'jr-sub' }, stepsOf(j.track))),
    whoseBar(j.sum, false),
    h('span', { class: 'jr-long' }, h('b', {}, span(j.sum.parts.find((p) => p.who === 'ai').minutes)), ' AI'),
    h('span', { class: 'jr-long' }, `${span(j.sum.minutes)} in all`));
}

function hoursBar([lo, hi]) {
  const now = Number(clock(board.now).slice(0, 2));
  return h('div', { class: 'jr-hours' }, h('div', { class: 'jr-hbar', 'aria-hidden': 'true' }, Array.from({ length: 24 }, (_, i) =>
    h('i', { class: `${i >= lo && i < hi ? 'on' : ''}${i === now ? ' now' : ''}` }))), h('span', {}, `Merges ${lo}:00 to ${hi}:00`));
}

function guard(g) {
  const max = Math.max(1, ...(g.bars || []).map((b) => b.n));
  return h('article', { class: `jr-guard${g.bad ? ' bad' : ''}`, title: g.file || null },
    h('div', { class: 'jr-gh' }, h('span', { class: 'jr-gi', 'aria-hidden': 'true' }, g.icon), h('h3', {}, g.title)),
    h('div', { class: 'jr-row' }, h('b', { class: g.value === 'Armed' ? 'ok' : '' }, g.value), h('span', { class: 'muted' }, g.unit)),
    g.bars && h('ul', { class: 'jr-gbars' }, g.bars.slice(0, 4).map((b) => h('li', {}, h('span', {}, b.label), h('i', { style: `--w:${100 * b.n / max}%` }), h('em', {}, num(b.n))))),
    g.facts && h('div', { class: 'jr-chips' }, g.facts.map(([e, t]) => h('span', {}, `${e} ${t}`))),
    g.hours && hoursBar(g.hours));
}

// ------------------------------------------------------------------ drawing and loading

function hero() {
  if (trip) return [heroHead(), lanes(), h('div', { class: 'jr-foot' }, controls(), h('div', { id: 'jr-card' })), list()];
  if (gone && gone === hashId()) return emptyState('🔎', 'No such task', h('a', { href: '/tasks' }, 'All tasks'));
  if (wantedId()) return h('div', { class: 'jr-hold' });
  return emptyState('🛰️', 'No agent has worked on a task yet', h('a', { href: '/tasks' }, 'Hand one over in Tasks'));
}

function draw() {
  const key = JSON.stringify([board && { ...board, now: Math.floor(board.now / 60) }, trip, names, gone, wantedId()]);
  if (key === drawn || !board) return;
  drawn = key;
  const over = board.guards.filter((g) => g.bad).length, unread = board.guards.filter((g) => g.value === 'Not reported').length;
  $('view').replaceChildren(...[
    h('div', { class: 'jr-top' }, h('h1', {}, 'Journeys'),
      h('button', { class: 'jr-btn wide', id: 'jr-eye', onclick: () => setNames(!names) }, icon(names ? 'noeye' : 'eye'), h('span', {}, names ? 'Hide names' : 'Show names'))),
    h('section', { class: 'jr-stats', 'aria-label': 'Right now' }, workersCard(), waitingCard(), finishedCard()),
    nowSection(),
    h('section', { class: 'jr-hero', id: 'jr-hero', 'aria-label': 'The journey of one task' }, hero()),
    h('section', { class: 'jr-recent', id: 'jr-recent', 'aria-label': 'Finished lately' }, h('div', { class: 'jr-rhead' }, h('h2', {}, 'Finished lately'),
      h('div', { class: 'jr-key' }, Object.entries(WHO).map(([w, name]) => h('span', { class: w }, h('i'), name)))),
      board.recent.length ? h('div', { class: 'jr-items' }, board.recent.map(recentRow)) : h('p', { class: 'jr-quiet' }, icon('wait'), 'Nothing finished in the last 30 days')),
    h('details', { class: 'jr-limits folded', open: limitsOpen ? '' : null, ontoggle: (e) => { limitsOpen = e.currentTarget.open; } }, h('summary', {}, icon('ready'), 'Limits', h('span', { class: `jr-lsum${over ? ' bad' : unread ? ' unread' : ''}` }, over ? `${num(over)} of ${num(board.guards.length)} need a look` : unread ? `${num(unread)} of ${num(board.guards.length)} not reported` : `all ${num(board.guards.length)} hold`)),
      h('div', { class: 'jr-ggrid' }, board.guards.map(guard))),
  ]);
  place();
}

async function loadBoard() {
  board = await api('/api/journey');
  snap.set('journey', board);
}

let tries = 0;
async function loadTrip(fresh = false) {
  const id = wantedId();
  if (!hashId()) chosen = id;
  if (!id) return;
  if (fresh && trip?.id !== id) { stop(); at = -1; tries = 0; trip = null; allSteps = false; draw(); }
  let got;
  try { got = await api(`/api/journey/${id}`); } catch (e) {
    if (id !== wantedId()) return;
    if (!(e instanceof Error && e.message === 'not found')) throw e;
    trip = null;
    gone = id;
    return;
  }
  if (id !== wantedId()) return;  // another one was opened meanwhile
  trip = got;
  snap.set('journey.trip', got);
  if (got.github === 'reading' && tries++ < 10) setTimeout(() => void loadTrip().then(draw).catch(showError), 1200);
}

let fromHub = false;  // the board is this visit's, not the one kept from the last
async function refresh(fresh = false) {
  try {
    if (!fromHub && !hashId()) {  // which task to open is the board's word, so it comes first
      await loadBoard();
      await loadTrip(fresh);
    } else await Promise.all([loadBoard(), loadTrip(fresh)]);
    fromHub = true;
    showError(null);
  } catch (e) { showError(e); }
  draw();
}

window.addEventListener('hashchange', () => {
  void refresh(true);
  jump('jr-hero')();
});
window.addEventListener('storage', (e) => { if (e.key === HIDE) { names = !hiddenHere(); draw(); } });  // hidden in another tab: here too
document.addEventListener('keydown', (e) => {
  if (!trip || e.metaKey || e.ctrlKey || e.altKey || (e.target instanceof Element && e.target.closest('input, textarea, select, dialog'))) return;
  if (e.key === 'ArrowRight') stepOn();
  else if (e.key === 'ArrowLeft') stepBack();
  else if (e.key === ' ' && !(e.target instanceof Element && e.target.closest('button, a, summary'))) { e.preventDefault(); toggle(); }
});
setInterval(() => { if (!document.hidden && !playing) void refresh(); }, BOARD_MS);
const kept = /** @type {any} */ (snap.get('journey.trip'));
if (kept?.id === wantedId()) trip = kept;
draw();
void refresh(true);
