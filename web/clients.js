// Clients: each app a client pays for. Is it up, a live diagram of how the data flows through it (every part with its
// own state), what ran in it (tap a past check and the diagram replays it), upkeep and outages.
// Reads GET /api/clients (hub/clients.py), which joins the workflow registry, the app's watch and its run log.
import { $, ago, api, clock, date, dayLong, dayMonth, dateTime, emptyState, h, isoDay, keepFresh, num, pragueToday, s, showError, snap } from './shared.js';

/** @type {any} */
let data = snap.get('clients');
let painted = '';
let chosen = '';                          // the client app on screen; '' = the first
let step = '';                            // the diagram part he tapped
/** @type {any} */
let run = null;                           // the past check being replayed; null = live
const st = { mark: 'all', sort: 'new', all: false };
const FIRST = 8;                          // past checks drawn before "Show all"
const QUIET_DAYS = 21;                    // no use this long is worth a word
const PHONE = matchMedia('(max-width: 760px)');

const ICON = {
  client: ['M4 21c0-4 3.6-7 8-7s8 3 8 7', 'M12 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8'],
  service: ['M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18', 'M3 12h18', 'M12 3a14 14 0 0 1 0 18 14 14 0 0 1 0-18'],
  job: ['M6 4h12a3 3 0 0 1 3 3v8a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3V7a3 3 0 0 1 3-3', 'M8 21h8M12 18v3M8 9l3 2-3 2M13 13h3'],
  store: ['M4 5.5c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3', 'M4 5.5v13c0 1.7 3.6 3 8 3s8-1.3 8-3v-13', 'M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3'],
  runs: ['M10 5h10M10 12h10M10 19h10', 'm3 5 1.5 1.5L7 4M3 12l1.5 1.5L7 11M3 19l1.5 1.5L7 18'],
  report: ['M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z', 'M14 2v6h6M8 13h8M8 17h5'],
  backup: ['M12 2l8 3v6c0 5.5-3.5 9.5-8 11-4.5-1.5-8-5.5-8-11V5z', 'm8.5 11.5 2.5 2.5 4.5-5'],
  cert: ['M6 11h12a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-6a2 2 0 0 1 2-2', 'M8 11V7a4 4 0 0 1 8 0v4'],
  disk: ['M5 13h14a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2', 'M5 13 7.5 5h9L19 13M7 16.5h.01M10.5 16.5h.01'],
  sort: ['M7 5v14', 'm3.5 15.500 3.500 3.500 3.500-3.500', 'M14 7h7M14 12h5M14 17h3'],
  out: ['M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5'],
};
const HEAD = {
  up: ['ok', 'is up'], down: ['bad', 'is down'], attention: ['warn', 'works, but one part needs a look'], unknown: ['quiet', 'was not checked lately'],
};
const WORD = {
  ok: ['ok', 'Works'], running: ['ok', 'Running'], bad: ['bad', 'Broken'], warn: ['warn', 'Needs a look'], missing: ['warn', 'Not found on its machine'],
  moved: ['warn', 'Moved to another machine'], asleep: ['quiet', 'Machine asleep'], unwatched: ['quiet', 'No live check'],
};
const RUN = {
  ok: ['ok', 'Checked'], failed: ['bad', 'Failed'], empty: ['quiet', 'No budget in the file'], running: ['ok', 'Running now'], cut: ['bad', 'Cut off'],
};
// each check of the watch: its picture, its name, how full its bar is (a certificate lasts 90 days, a copy may be 36 h
// old) and what its number means
/** @type {Record<string, {icon: string, name: string, fill?: (n: number) => number, means?: string}>} */
const PART = {
  site: { icon: 'service', name: 'Web address' },
  app: { icon: 'job', name: 'The app' },
  cert: { icon: 'cert', name: 'Certificate', fill: (n) => n / 90, means: 'left, renews by itself' },
  backup: { icon: 'backup', name: 'Backup of their rules', fill: (n) => 1 - n / 36, means: 'since the last copy' },
  disk: { icon: 'disk', name: 'Server disk', fill: (n) => n / 100, means: 'full' },
};
const PARTS = Object.keys(PART);
/** A watch's note starts in small letters ("certificate ends in 6 days"). @param {string} t */
const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);

/** @param {string} name */
const icon = (name, size = 18) => s('svg', { viewBox: '0 0 24 24', width: size, height: size, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.8,
  'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' }, (ICON[name] || ICON.job).map((d) => s('path', { d })));
/** @param {number} n @param {string} one @param {string} many */
const plural = (n, one, many) => `${num(n)} ${n === 1 ? one : many}`;
/** @param {number} ms */
const secs = (ms) => (ms < 1000 ? 'under 1 s' : `${num(ms / 1000, ms < 10000 ? 1 : 0)} s`);
/** @param {number} sec */
function span(sec) {
  if (sec < 5400) return plural(Math.max(1, Math.round(sec / 60)), 'minute', 'minutes');
  if (sec < 172800) return plural(Math.round(sec / 3600), 'hour', 'hours');
  return plural(Math.round(sec / 86400), 'day', 'days');
}
/** Whole calendar days between a moment and today, in the hub's time zone. @param {number} ts */
const daysSince = (ts) => Math.round((Date.parse(pragueToday()) - Date.parse(isoDay(ts))) / 86400000);
const VITAL = ['site', 'app'];
const STALE_SEC = 20 * 60;
/** An app nobody checked lately is never green, also when this page only holds an old copy (the hub is away).
 * @param {any} c */
function honest(c) {
  if (Date.now() / 1000 - (c.checked_at || 0) < STALE_SEC) return c;
  return { ...c, state: 'unknown', steps: c.steps.map((x) => (x.kind === 'client' ? x : { ...x, state: 'unwatched' })) };
}
/** @param {string} p */
const partName = (p) => PART[p]?.name || p;
const dot = () => h('i', { class: 'cl-dot', 'aria-hidden': 'true' });
const redraw = () => draw(true);

// ------------------------------------------------------------ the top: is it up, and four numbers

function hero(c) {
  const [tone, words] = HEAD[c.state] || HEAD.unknown;
  const open = c.outages.filter((o) => !o.end && VITAL.includes(o.part)).pop();  // the oldest: where it began
  let said = 'Its watch has not reported yet';
  if (c.state === 'down' && open) said = `${partName(open.part)} stopped ${ago(open.start)}`;
  else if (c.checked_at) said = `${c.state === 'unknown' ? 'Last checked' : 'Checked'} ${ago(c.checked_at)}`;
  return h('section', { class: `cl-hero s-${tone}` },
    h('span', { class: 'cl-orb', 'aria-hidden': 'true' }, h('i')),
    h('div', { class: 'cl-hello', role: 'status' }, h('h1', {}, h('span', { translate: 'no' }, c.name), ` ${words}`),
      h('p', {}, c.what, h('span', { class: 'cl-sep' }, '·'), said), c.state === 'attention' ? trouble(c) : null),
    h('div', { class: 'cl-acts' },
      c.url ? h('a', { class: 'cl-btn', href: c.url, target: '_blank', rel: 'noopener' }, icon('out', 15), 'Open the app') : null,
      c.machine ? h('a', { class: 'cl-btn', href: `/machines#/m/${encodeURIComponent(c.machine)}` }, icon('disk', 15), 'Its server') : null));
}

/** What "needs a look" (hub/clients.py verdict): a failed part, a broken step, or a last check that did not finish.
 * @returns {{ic: string, words: string, to: string, more: number} | null} */
function worst(c) {
  const bad = c.checks.filter((k) => !k.ok && k.confirmed && !k.unread);
  if (bad.length) return { ic: PART[bad[0].part]?.icon || 'job', words: cap(bad[0].note || partName(bad[0].part)), to: '.cl-upkeep', more: bad.length - 1 };
  const steps = c.steps.filter((x) => x.state === 'bad');
  if (steps.length) return { ic: 'job', words: [steps[0].title || steps[0].label, steps[0].why].filter(Boolean).join(': '), to: '.cl-flow', more: steps.length - 1 };
  if (c.runs.error) return { ic: 'job', words: 'Its past checks could not be read', to: '.cl-history', more: 0 };
  return ['failed', 'cut'].includes(c.runs.list?.[0]?.state) ? { ic: 'job', words: 'The last check did not finish', to: '.cl-history', more: 0 } : null;
}

/** It said under the headline: one tap goes to where the page shows it. */
function trouble(c) {
  const w = worst(c);
  return w && h('button', { type: 'button', class: 'cl-why', 'data-key': 'trouble', onclick: () => $('view').querySelector(w.to)?.scrollIntoView({ block: 'center', behavior: 'smooth' }) },
    icon(w.ic, 15), w.words, w.more ? ` · ${num(w.more)} more` : '');
}

/** A row of marks with its first and last day said under it. */
const spanned = (marks, from, to) => h('div', { class: 'cl-spanned' }, marks, h('div', { class: 'cl-ends', 'aria-hidden': 'true' }, h('span', {}, from), h('span', {}, to)));

const tile = (label, value, sub, chart, tone = '') => h('div', { class: `cl-tile ${tone}` }, h('span', { class: 'cl-lab' }, label),
  h('b', {}, value), h('small', {}, sub), chart);

/** @param {{n: number, label: string, short?: string}[]} rows @param {string} words */
function bars(rows, words) {
  const top = Math.max(1, ...rows.map((r) => r.n));
  return h('div', { class: 'cl-bars', role: 'img', 'aria-label': words }, rows.map((r) =>
    h('span', { title: `${r.label}: ${num(r.n)}` }, h('i', { style: `--v:${r.n ? Math.max(0.08, r.n / top) : 0.03}` }), r.short ? h('em', {}, r.short) : null)));
}

/** Uses per calendar month of the hub's time zone, the last six. */
function months(rows, now) {
  const out = [];
  const [year, month] = isoDay(now).split('-').map(Number);
  for (let i = 5; i >= 0; i--) {
    const m = new Date(Date.UTC(year, month - 1 - i, 15));
    const key = m.toISOString().slice(0, 7);
    const at = m.getTime() / 1000;
    out.push({ n: rows.filter((r) => isoDay(r.at).slice(0, 7) === key).length, label: date(at, { month: 'long' }), short: date(at, { month: 'short' }).slice(0, 3) });
  }
  return out;
}

/** The last 12 weeks, one mark a week: lit when the app was used. */
function weeks(rows, now) {
  const WEEK = 7 * 86400;
  return h('div', { class: 'cl-days cl-weeks', role: 'img', 'aria-label': 'The last 12 weeks, lit when it was used' }, Array.from({ length: 12 }, (_, i) => {
    const from = now - (12 - i) * WEEK;
    const n = rows.filter((r) => r.at > from && r.at <= from + WEEK).length;
    return h('i', { class: n ? 'd-used' : '', title: `Week to ${dayMonth(from + WEEK)}: ${plural(n, 'check', 'checks')}` });
  }));
}

const DAY_SAID = { ok: 'no outage', down: 'was down', unwatched: 'not watched all day' };

/** How long since anyone used it. A long silence is amber: worth a word with the client. */
function usedTile(c, rows) {
  const chart = spanned(weeks(rows, data.now), '12 weeks ago', 'now');
  if (c.runs.error) return tile('Last used', '–', c.runs.error === 'not set up' ? 'not shared' : 'could not be read', chart);
  if (!rows.length) return tile('Last used', '–', 'no check yet', chart);
  const day = dayLong(rows[0].at);
  const quiet = daysSince(rows[0].at);
  if (!quiet) return tile('Last used', 'Today', day, chart);
  const silent = quiet > QUIET_DAYS;
  return tile('Last used', quiet === 1 ? 'Yesterday' : `${num(quiet)} days ago`, `${day}${silent ? ' · worth a call' : ''}`, chart, silent ? 'warn' : '');
}

function upTile(c) {
  const pct = c.uptime.pct;
  const month = h('div', { class: 'cl-days', role: 'img', 'aria-label': 'The last 30 days, one mark a day' }, c.uptime.days.map((d) =>
    h('i', { class: `d-${d.state}`, title: `${dayMonth(d.start)}: ${DAY_SAID[d.state]}` })));
  return tile('Up', pct == null ? '–' : `${num(pct, 2, 0)} %`, c.since ? `watched since ${dayMonth(c.since)}` : 'no history yet', spanned(month, '30 days ago', 'today'), pct != null && pct < 99.5 ? 'warn' : '');
}

function tiles(c) {
  const rows = c.runs.list || [];
  const good = rows.filter((r) => r.state === 'ok');
  const found = good.reduce((n, r) => n + (r.findings || 0), 0);
  const recent = good.slice(0, 12).reverse().map((r) => ({ n: r.findings || 0, label: dayMonth(r.at) }));
  return h('section', { class: 'cl-tiles', 'aria-label': 'In numbers' }, upTile(c), usedTile(c, rows),
    tile('Checks run', c.runs.error ? '–' : num(c.runs.total), 'our own tests included', bars(months(rows, data.now), 'Checks run a month')),
    tile('Mistakes found', c.runs.error ? '–' : num(found), `in ${plural(good.length, 'check', 'checks')}`, recent.length > 1 ? spanned(bars(recent, 'Mistakes in the last 12 checks'), recent[0].label, recent[recent.length - 1].label) : bars(recent, 'Mistakes in the last 12 checks')));
}

// ------------------------------------------------------------ the diagram

/** Each step a place: the main path in lane 0, everything beside it in the next free lane. `at` counts along the flow.
 * @param {any[]} steps @returns {Map<string, {at: number, lane: number}>} */
export function place(steps) {
  const by = new Map(steps.map((x) => [x.id, x]));
  /** @type {Map<string, {at: number, lane: number}>} */
  const pos = new Map();
  for (let id = steps[0]?.id, i = 0; id && by.has(id) && !pos.has(id); i++) {
    pos.set(id, { at: i, lane: 0 });
    id = by.get(id).next[0];
  }
  const put = (id, at) => {
    let lane = 1;
    while ([...pos.values()].some((p) => p.at === at && p.lane === lane)) lane++;
    pos.set(id, { at, lane });
  };
  const places = (ids) => ids.map((id) => pos.get(id)?.at).filter((at) => at !== undefined);
  // a side step sits right after what feeds it, or right before what it feeds; a chain of them needs a few rounds
  for (let round = 0; round < steps.length; round++) {
    for (const x of steps.filter((y) => !pos.has(y.id))) {
      const parents = places(steps.filter((p) => p.next.includes(x.id)).map((p) => p.id));
      const kids = places(x.next);
      if (parents.length) put(x.id, Math.max(...parents) + 1);
      else if (kids.length) put(x.id, Math.max(0, Math.min(...kids) - 1));
    }
  }
  for (const x of steps) if (!pos.has(x.id)) put(x.id, 0);
  return pos;
}

function iconOf(x) {
  if (x.part === 'runs' || x.part === 'backup') return x.part;
  return x.kind === 'client' && !x.next.length ? 'report' : x.kind;
}

const BROKE = ['failed', 'cut', 'empty'];

/** What the checks themselves did in the replayed run. */
function checksInRun() {
  if (BROKE.includes(run.state)) return ['bad', RUN[run.state][1]];
  return ['ok', run.state === 'running' ? RUN.running[1] : `${plural(run.findings, 'mistake', 'mistakes')} in ${secs(run.ms)}`];
}

/** What a part did in the check being replayed: [tone, words], or null when that check never got there. */
function inRun(x, pos, steps) {
  const p = pos.get(x.id);
  const checks = steps.find((y) => y.part === 'runs');
  if (x === checks) return checksInRun();
  const end = checks ? pos.get(checks.id).at : 99;
  const broke = BROKE.includes(run.state);
  const done = run.state === 'ok';
  if (p.lane && checks?.next.includes(x.id)) return run.archived ? ['ok', 'Kept'] : null;
  if (p.lane) return p.at < end && !broke ? ['ok', 'Used'] : null;
  if (p.at > end) return done ? ['ok', `${num(run.findings + run.suspected + run.unverifiable)} lines to read`] : null;
  if (p.at === 0) return ['ok', done ? plural(run.items, 'item', 'items') : 'File sent'];
  return ['ok', broke ? 'Reached' : 'Passed'];
}

/** A part's [tone, words] right now, or in the replayed check. */
function said(x, pos, steps) {
  if (run) return inRun(x, pos, steps) || ['off', ''];
  if (x.kind === 'client') return ['plain', x.next.length ? 'Sends a file' : 'Gets the answer'];
  return WORD[x.state] || WORD.unwatched;
}

function node(x, pos, steps) {
  const p = pos.get(x.id);
  const [tone, words] = said(x, pos, steps);
  const name = x.title || x.label;
  return h('button', { type: 'button', 'data-key': `part-${x.id}`, class: `cl-node s-${tone}${run ? ' replay' : ''}`, 'data-id': x.id, 'aria-pressed': String(step === x.id),
    'aria-label': words ? `${name}: ${words}` : name, style: `--at:${p.at + 1};--lane:${p.lane + 1}`, onclick: () => { step = step === x.id ? '' : x.id; redraw(); } },
  h('span', { class: 'cl-ic' }, icon(iconOf(x), 20)),
  h('span', { class: 'cl-nt' }, h('b', {}, name), words ? h('small', {}, dot(), words) : null));
}

/** The lines between the parts, drawn once they have their places: sideways on a desktop, down on a phone. */
function wire(board, steps, pos) {
  board.querySelector('svg.cl-lines')?.remove();
  const box = board.getBoundingClientRect();
  if (!box.width) return;
  const svg = s('svg', { class: 'cl-lines', width: box.width, height: box.height, 'aria-hidden': 'true' });
  const rects = new Map([...board.querySelectorAll('[data-id]')].map((el) => [el.dataset.id, el.getBoundingClientRect()]));
  const curve = (p, q) => {
    if (PHONE.matches) {
      const [ax, ay, bx, by] = [p.left + p.width / 2 - box.left, p.bottom - box.top, q.left + q.width / 2 - box.left, q.top - box.top];
      return `M${ax},${ay} C${ax},${(ay + by) / 2} ${bx},${(ay + by) / 2} ${bx},${by}`;
    }
    const [ax, ay, bx, by] = [p.right - box.left, p.top + p.height / 2 - box.top, q.left - box.left, q.top + q.height / 2 - box.top];
    return `M${ax},${ay} C${(ax + bx) / 2},${ay} ${(ax + bx) / 2},${by} ${bx},${by}`;
  };
  for (const a of steps) {
    for (const b of steps.filter((x) => a.next.includes(x.id))) {
      const d = curve(rects.get(a.id), rects.get(b.id));
      const off = Boolean(run) && !(inRun(a, pos, steps) && inRun(b, pos, steps));
      const broken = !run && (a.state === 'bad' || b.state === 'bad');
      svg.append(s('path', { d, class: `cl-line${off ? ' off' : ''}${broken ? ' bad' : ''}` }));
      if (!off && !broken) svg.append(s('path', { d, class: 'cl-pulse', pathLength: 100, style: `--at:${pos.get(a.id).at}` }));
    }
  }
  board.prepend(svg);
}

/** When a part last ran, for the parts where that is a real moment (a service only says when it started). */
function lastRan(x) {
  if (!x.last_run) return '';
  if (x.part === 'runs') return ` · last check ${ago(x.last_run)}`;
  return x.part === 'backup' ? ` · ran ${ago(x.last_run)}` : '';
}

function detail(x) {
  const [tone, words] = WORD[x.state] || WORD.unwatched;
  const why = x.state !== 'ok' && x.why ? ` · ${x.why}` : '';
  return h('div', { class: 'cl-detail' },
    h('p', { class: 'cl-what' }, x.label),
    x.kind === 'client' ? null : h('p', { class: `cl-is s-${tone}` }, dot(), words, lastRan(x), why),
    x.breaks ? h('p', { class: 'cl-breaks' }, h('b', {}, 'If it breaks:'), ' ', x.breaks) : null,
    x.job && x.machine ? h('a', { class: 'cl-link', href: `/machines#/m/${encodeURIComponent(x.machine)}` }, 'See its job on the server') : null);
}

function diagram(c) {
  if (!c.steps.length) {
    return h('section', { class: 'panel cl-flow' }, emptyState('🧭', 'No diagram yet.', 'It is the workflow this client’s settings name (clients.pipeline).'));
  }
  const pos = place(c.steps);
  const cols = Math.max(...[...pos.values()].map((p) => p.at)) + 1;
  const board = h('div', { class: 'cl-board', style: `--cols:${cols}` }, c.steps.map((x) => node(x, pos, c.steps)));
  new ResizeObserver(() => { if (board.isConnected) wire(board, c.steps, pos); }).observe(board);
  const picked = c.steps.find((x) => x.id === step) || (run ? null : c.steps.find((x) => x.state === 'bad'));
  const head = run
    ? [h('h2', {}, 'One check, replayed'), h('span', { class: 'cl-now' }, `${dateTime(run.at)} · `, h('span', { translate: 'no' }, run.file)),
      h('button', { type: 'button', class: 'cl-btn', onclick: () => { run = null; redraw(); } }, 'Back to live')]
    : [h('h2', {}, 'How it flows'), h('span', { class: 'cl-now' }, 'Live. Tap a part to see what happens if it breaks.')];
  return h('section', { class: `panel cl-flow${run ? ' replaying' : ''}`, 'aria-label': 'How the data flows' }, h('div', { class: 'cl-ph' }, head), board,
    run?.error ? h('p', { class: 'cl-err' }, h('b', {}, 'What went wrong:'), ' ', h('span', { translate: 'no' }, run.error)) : null,
    picked ? detail(picked) : null);
}

// ------------------------------------------------------------ past checks

/** @type {[string, string, (r: any) => boolean][]} */
/** Nothing found and nothing left for a person to look at. */
const clean = (r) => r.state === 'ok' && !r.findings && !r.suspected && !r.unverifiable;
/** @type {[string, string, (r: any) => boolean][]} */
const MARKS = [['all', 'All', () => true], ['found', 'Found mistakes', (r) => r.state === 'ok' && r.findings > 0],
  ['clean', 'Clean', clean], ['failed', 'Did not finish', (r) => !['ok', 'running'].includes(r.state)]];

function replay(r) {
  run = run?.id === r.id ? null : r;
  step = '';
  redraw();
  if (run) $('view').querySelector('.cl-flow')?.scrollIntoView({ block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
}

function runRow(r, top) {
  const [tone, word] = RUN[r.state];
  const ok = r.state === 'ok';
  const share = Math.max(r.findings ? 0.04 : 0, (r.findings || 0) / top);
  return h('li', {}, h('button', { type: 'button', 'data-key': `run-${r.id}`, class: `cl-run s-${tone}`, 'aria-pressed': String(run?.id === r.id), onclick: () => replay(r) },
    h('span', { class: 'cl-date' }, h('b', {}, date(r.at, { day: 'numeric' })), h('small', {}, date(r.at, { month: 'short' }))),
    h('span', { class: 'cl-rt' }, h('b', { translate: 'no' }, r.file), h('small', {}, ok ? `${clock(r.at)} · ${plural(r.items, 'item', 'items')} in ${secs(r.ms)}` : `${clock(r.at)} · ${word}`)),
    clean(r) ? h('span', { class: 'cl-tag' }, '✓ Clean') : ok ? h('span', { class: 'cl-found' }, h('b', {}, num(r.findings)), h('small', {}, r.findings === 1 ? 'mistake' : 'mistakes'),
      h('span', { class: 'cl-share', 'aria-hidden': 'true' }, h('i', { style: `width:${share * 100}%` })))
      : h('span', { class: 'cl-tag' }, r.state === 'empty' ? 'Empty' : word)));
}

function history(c) {
  if (c.runs.error) {
    return h('section', { class: 'panel cl-history', 'aria-label': 'Past checks' }, h('div', { class: 'cl-ph' }, h('h2', {}, 'Past checks')),
      c.runs.error === 'not set up' ? emptyState('📄', 'This app does not share its past checks.', 'They show once its settings name a command (runs).')
        : emptyState('⚠️', 'Its past checks could not be read.', 'The app’s run log gave no answer: its data needs a look.'));
  }
  const all = c.runs.list;
  const fits = (MARKS.find((m) => m[0] === st.mark) || MARKS[0])[2];
  const newest = (a, b) => b.at - a.at;
  const rows = all.filter(fits).sort(st.sort === 'most' ? (a, b) => (b.findings || 0) - (a.findings || 0) || newest(a, b) : newest);
  const top = Math.max(1, ...all.map((r) => r.findings || 0));
  return h('section', { class: 'panel cl-history', 'aria-label': 'Past checks' },
    h('div', { class: 'cl-ph' }, h('h2', {}, 'Past checks'), h('span', { class: 'cl-now' }, 'Tap one to replay it above.')),
    h('div', { class: 'cl-chips' }, MARKS.map(([id, label, test]) => h('button', { type: 'button', class: 'chip', 'data-key': `mark-${id}`, 'aria-pressed': String(st.mark === id),
      onclick: () => { st.mark = id; st.all = false; redraw(); } }, label, h('b', {}, num(all.filter(test).length)))),
    h('button', { type: 'button', class: 'chip cl-sort', 'data-key': 'sort', onclick: () => { st.sort = st.sort === 'new' ? 'most' : 'new'; redraw(); } }, icon('sort', 14), st.sort === 'new' ? 'Newest first' : 'Most mistakes first')),
    rows.length ? h('ol', { class: 'cl-runs' }, rows.slice(0, st.all ? rows.length : FIRST).map((r) => runRow(r, top))) : emptyState('🔎', 'None like that.'),
    rows.length > FIRST && !st.all ? h('button', { type: 'button', class: 'cl-btn cl-more', onclick: () => { st.all = true; redraw(); } }, `Show all ${num(rows.length)}`) : null);
}

// ------------------------------------------------------------ upkeep and outages

/** @param {number|null} share */
const meter = (share) => (share == null ? dot() : h('span', { class: 'cl-meter', 'aria-hidden': 'true' }, h('i', { style: `width:${share * 100}%` })));
const line = (tone, ic, name, words, share) => h('li', { class: `s-${tone}` }, h('span', { class: 'cl-ic' }, icon(ic)),
  h('span', { class: 'cl-ct' }, h('b', {}, name), h('small', {}, cap(words))), meter(share));

/** @param {{part: string, ok: boolean, confirmed: boolean, unread: boolean, value: string, note: string}} k @param {boolean} stale */
function checkRow(k, stale) {
  /** @type {{icon: string, name: string, fill?: (n: number) => number, means?: string}} */
  const p = PART[k.part] || { icon: 'job', name: k.part };
  const n = Number.parseFloat(k.value);
  const share = p.fill && Number.isFinite(n) ? Math.min(1, Math.max(0.02, p.fill(n))) : null;
  if (stale || k.unread) return line('quiet', p.icon, p.name, stale ? 'Not checked lately' : k.note, null);
  if (k.ok) return line('ok', p.icon, p.name, k.value ? `${k.value} ${p.means || ''}` : 'Answers', share);
  return k.confirmed ? line('bad', p.icon, p.name, k.note, share) : line('warn', p.icon, p.name, 'One bad answer, checking again', share);
}

function upkeep(c) {
  const checks = c.checks.slice().sort((a, b) => Number(a.ok) - Number(b.ok) || PARTS.indexOf(a.part) - PARTS.indexOf(b.part));
  const rules = c.runs.rules;
  return h('section', { class: 'panel cl-upkeep', 'aria-label': 'Upkeep' }, h('div', { class: 'cl-ph' }, h('h2', {}, 'Upkeep')),
    checks.length ? h('ul', { class: 'cl-checks' }, checks.map((k) => checkRow(k, c.state === 'unknown')),
      rules?.total ? line('ok', 'store', 'Their own rules', `${num(rules.active)} of ${num(rules.total)} switched on`, rules.active / rules.total) : null)
      : emptyState('🛠️', 'No checks have come in yet.', 'The app’s watch writes them.'));
}

function outages(c) {
  const rows = c.outages.slice(0, 6);
  const none = c.since ? `None since ${dayMonth(c.since)}, when this log starts.` : 'This log has not started yet.';
  return h('section', { class: 'panel cl-outages', 'aria-label': 'Outages' }, h('div', { class: 'cl-ph' }, h('h2', {}, 'Outages')),
    rows.length ? h('ol', {}, rows.map((o) => h('li', { class: o.end ? '' : 's-bad' }, dot(), h('span', { class: 'cl-ct' }, h('b', {}, partName(o.part)),
      h('small', {}, `${dateTime(o.start)} · ${o.end ? `back after ${span(o.end - o.start)}` : `down for ${span(data.now - o.start)}`}`)))))
      : h('p', { class: 'cl-none' }, none));
}

// ------------------------------------------------------------ the page

function page() {
  const apps = data.clients;
  if (!apps.length) {
    return h('section', { class: 'panel cl-none-yet' }, emptyState('🤝', 'No client app here yet.', 'Each one is a block under “clients” in Beacon’s settings.'));
  }
  const c = honest(apps.find((x) => x.id === chosen) || apps[0]);
  const pick = apps.length < 2 ? null : h('div', { class: 'cl-chips cl-pick' }, apps.map((x) => h('button', { type: 'button', class: 'chip', 'aria-pressed': String(x.id === c.id), translate: 'no',
    onclick: () => { chosen = x.id; run = null; step = ''; redraw(); } }, x.name)));
  return h('div', { class: 'cl' }, pick, hero(c), tiles(c), diagram(c),
    h('div', { class: 'cl-split' }, history(c), h('div', { class: 'cl-side' }, upkeep(c), outages(c))));
}

/** Draws only when something changed or a minute passed ("Checked 3 min ago"). A replay he is watching keeps playing while
 * the rest of the page stays live, and the button he was on keeps the keyboard. */
function draw(force = false) {
  if (!data) return;
  const now = JSON.stringify({ ...data, now: Math.floor(Date.now() / 60000) });
  if (!force && now === painted) return;
  painted = now;
  const view = $('view');
  const key = /** @type {HTMLElement|null} */ (document.activeElement)?.dataset?.key;
  const playing = run && !force ? view.querySelector('.cl-flow') : null;
  const next = page();
  if (playing) next.querySelector('.cl-flow')?.replaceWith(playing);
  view.replaceChildren(next);
  if (key) /** @type {HTMLElement|null} */ (view.querySelector(`[data-key="${CSS.escape(key)}"]`))?.focus({ preventScroll: true });
}

async function load() {
  try {
    data = await api('/api/clients');
    snap.set('clients', data);
    showError(null);
  } catch (e) {
    showError(e);
  }
  draw();
}

/** Judge what is on screen first (an answer can take long, or never come), then ask again. */
function look() {
  draw();
  void load();
}
keepFresh(look, 30000);
look();
