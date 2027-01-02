// ⌘K: the door to the second brain, opened from any page (⌘K / Ctrl+K, "/", or the header's "Search or ask").
// hub.js loads this module when the page is idle, so it opens at once. Empty, it shows everything Beacon knows as
// one constellation (/api/brain, hub/find.py: notes, research, his calls, leads, decisions, tasks, workflows and
// machines, each kind a coloured cluster round a glowing core), with recent things, the pages that live only here
// and questions to ask. Typing lights the matching stars and lists the matches beside them, grouped and ranked:
// pages and actions first (the old ⌘K jumps), then each kind, with /api/find adding tasks, decisions and notes
// that match deeper in their text; the last rows are the deeper searches (Tasks, Knowledge, ask Labs), so a miss
// is never a dead end. A question (ending in "?") is offered to Labs first. ↑↓ move, ↵ opens, ⌘/Ctrl+↵ opens a new
// tab, Tab steps through the kinds (on an empty box it lists a kind's newest), Esc clears and then closes. The sky
// stops drawing when the box closes and stands still for reduced motion.
import { ASK_STARTERS, h, num, s } from './shared.js';
import { GROUPS, PAGES } from './nav-pages.js';
import { pname, projectColor, shortTitle } from './names.js';

const RECENT = 'hub.recent';
const RECENT_MAX = 6;
// words he might type for a page that its label doesn't contain (EN and CZ)
const ALIASES = {
  team: 'home results agents výsledky', week: 'týden done', buildlog: 'changes shipped commits', tasks: 'todo úkoly backlog',
  decisions: 'questions asks cards rozhodnutí otázky', inbox: 'notifications pings alerts upozornění',
  outreach: 'leads sales clients klienti', money: 'budget spending finance peníze', knowledge: 'brain notes mail calls znalosti',
  usage: 'tokens cost limits sessions spotřeba', ai: 'models jobs cost', machines: 'servers boxes jobs stroje',
  power: 'electricity watts elektřina', labs: 'ask chart question', rank: 'leaderboard score', 'usage-map': 'my use clicks taps heatmap features parts tracking', today: 'lighthouse', wall: 'tv lighthouse',
  demos: 'mockups samples websites ukázky weby',
  map: 'workflows constellations features jobs', research: 'reports studies',
};
const PEN = { stroke: 'currentColor', 'stroke-width': '2', fill: 'none', 'stroke-linecap': 'round', 'stroke-linejoin': 'round' };
/** @type {Record<string, string>} */
const ICON = {
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  task: '<path d="M5 12.5 10 17l9-10"/>',
  decision: GROUPS.find((g) => g.key === 'decisions')?.icon || '',
  note: '<path d="M5 4h10l4 4v12H5z"/><path d="M14 4v5h5M8 13h8M8 17h5"/>',
  research: '<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z"/><path d="M4 19V5M9 7h6"/>',
  voice: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
  lead: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 4-6 8-6s8 2 8 6"/>',
  workflow: '<path d="m12 3 2.6 5.6 6 .7-4.5 4.1 1.2 6L12 16.4 6.7 19.4l1.2-6L3.4 9.3l6-.7z"/>',
  machine: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
  page: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  pen: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
  labs: '<path d="M9 3h6"/><path d="M10 3v6L4.5 18.5A1.7 1.7 0 0 0 6 21h12a1.7 1.7 0 0 0 1.5-2.5L14 9V3"/><path d="M7 15h10"/>',
  ask: '<path d="M12 3l2 6.2L20.5 11 14 13l-2 6.5-2-6.5L3.5 11 10 9.2z"/>',
  recent: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
};
// the icons are the hub's own fixed shapes (nav.py's ICONS and the ones above), never text from data
const icon = (svg) => s('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' }, s('g', { ...PEN, html: svg }));

// the brain's kinds, in their places round the core (clockwise from the top)
const KINDS = ['note', 'research', 'voice', 'lead', 'decision', 'task', 'workflow', 'machine'];
/** kind -> [group name, one thing, its colour token, what its button says] @type {Record<string, string[]>} */
const KIND = {
  note: ['Notes', 'Note', '--violet', 'Open note'], research: ['Research', 'Research', '--orange', 'Open research'],
  voice: ['Your words', 'Your words', '--magenta', 'Open call'], lead: ['Leads', 'Lead', '--green', 'Open lead'],
  decision: ['Decisions', 'Decision', '--yellow', 'Open decision'], task: ['Tasks', 'Task', '--cyan', 'Open task'],
  workflow: ['Workflows', 'Workflow', '--pink', 'See its flow'], machine: ['Machines', 'Machine', '--blue', 'Open machine'],
  page: ['Pages', 'Page', '--muted', 'Go there'], action: ['Actions', 'Action', '--accent', 'Do it'],
  ask: ['Ask Beacon', 'Ask', '--accent', 'Ask Labs'], more: ['Search deeper', 'Search', '--faint', 'Search'],
};
/** @type {Record<string, string>} */
const STATUS = { todo: 'To do', doing: 'Doing', done: 'Done', dropped: 'Dropped', open: 'Waiting on you', answered: 'Answered' };
const STOP = new Set('why what how is are the my do does a an to of for in on me which this when did i we who was were it any'.split(' '));
const PER_GROUP = 4;   // rows per kind with every kind shown; one kind on its own (Tab) shows up to LONG
const LONG = 40;
const DOTS = 90;       // stars per kind at most: a bigger kind shares them (its i-th thing lives on star i % 90)
const mac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

/** @typedef {{kind: string, title: string, href?: string, sub?: string, project?: string, status?: string, run?: () => void,
 *   words?: string, group?: string, ico?: string, b?: number, score?: number}} Item */
/** @typedef {{k: string, title: string, sub: string, href: string, project: string, t: string, hay: string, dot: number}} Thing */

const fold = (t) => String(t || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
const esc = (t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const external = (href) => !!href && /^https?:/.test(href) && new URL(href).origin !== location.origin;

/** How well q matches a label (and its extra words): 0 = not at all. Prefix > word start > inside > in order. */
export function rank(q, label, words = '') {
  const t = fold(label), w = fold(words);
  if (!q) return 1;
  if (t.startsWith(q)) return 5;
  if (new RegExp(`(?:^|[^a-z0-9])${esc(q)}`).test(t)) return 4;
  if (t.includes(q)) return 3;
  if (w.split(/\s+/).some((x) => x.startsWith(q))) return 2;
  if (q.length > 1) {  // the letters in order: "bdl" finds Build log
    let i = 0;
    for (const c of t) if (c === q[i]) i++;
    if (i === q.length) return 1;
  }
  return 0;
}

/** A thing's score for these words (folded): every word must be in it (a question: any word); title hits count most. */
export function score(words, any, t, hay) {
  let n = 0, sc = 0;
  for (const w of words) {
    if (!hay.includes(w)) continue;
    n++;
    sc += t.startsWith(w) ? 5 : new RegExp(`(?:^|[^a-z0-9])${esc(w)}`).test(t) ? 4 : t.includes(w) ? 3 : 1;
  }
  return n && (any || n === words.length) ? sc + n : 0;
}

function recents() {
  try { return /** @type {Item[]} */ (JSON.parse(localStorage.getItem(RECENT) || '[]')).slice(0, RECENT_MAX); } catch { return []; }
}
function remember(/** @type {Item} */ it) {
  if (!it.href || it.kind === 'more' || it.kind === 'ask') return;
  const keep = { kind: it.kind, title: it.title, href: it.href, project: it.project, sub: it.kind === 'page' ? it.sub : undefined };
  try { localStorage.setItem(RECENT, JSON.stringify([keep, ...recents().filter((x) => x.href !== it.href)].slice(0, RECENT_MAX))); } catch { /* storage blocked */ }
}

/** @returns {Item[]} */
function pages() {
  const label = Object.fromEntries(GROUPS.map((g) => [g.key, g.label]));
  return PAGES.map((p) => ({ kind: 'page', title: p.label, href: p.href, group: p.group,
    sub: label[p.group] === p.label ? 'Page' : `Page · ${label[p.group]}`, words: `${label[p.group]} ${ALIASES[p.id] || ''}` }));
}

/** @returns {Item[]} */
function actions() {
  const click = (sel) => () => /** @type {HTMLElement | null} */ (document.querySelector(sel))?.click();
  /** @type {Item[]} */
  const out = [];
  if (document.querySelector('.fb-toggle')) out.push({ kind: 'action', title: 'Feedback on this page', sub: 'Draw on the page and say what to change', words: 'draw bug change report pen', run: click('.fb-toggle') });
  return out;
}

/** The deeper searches, last in the list: they always work, even when nothing above matched. @returns {Item[]} */
function deeper(q) {
  const e = encodeURIComponent(q);
  return [
    { kind: 'more', title: `Search tasks for “${q}”`, sub: 'Every task, open and closed', href: `/tasks#/search/${e}`, ico: 'task' },
    { kind: 'more', title: `Search Knowledge for “${q}”`, sub: 'Mail, messages, chats, calls and notes', href: `/knowledge#/?q=${e}`, ico: 'note' },
    { kind: 'more', title: `Ask Labs: ${q}`, sub: 'An answer from your live data', href: `/labs?q=${e}`, ico: 'labs' },
  ];
}

// ------------------------------------------------------------ state

let dlg = /** @type {HTMLDialogElement | null} */ (null);
let input = /** @type {HTMLInputElement} */ (/** @type {unknown} */ (null));
let list = /** @type {HTMLElement} */ (/** @type {unknown} */ (null));
const el = /** @type {Record<string, HTMLElement>} */ ({});
let canvas = /** @type {HTMLCanvasElement} */ (/** @type {unknown} */ (null));
let items = /** @type {Item[]} */ ([]);
let active = 0;
let tab = 'all';     // 'all', or the one kind shown (Tab, or a tap on a kind)
let back = /** @type {Element | null} */ (null);
let failed = '';
let picked = false;  // he moved the highlight himself since the last keystroke
let fresh = false;   // the words or the kind just changed: the rows slide in (not when deeper hits land)
let opened = false;  // he opened something from the box this time (a search that opened nothing is a miss: web/ux.js)
let timer = 0, ctrl = /** @type {AbortController | null} */ (null);
const cache = new Map();  // query -> {at, groups}: fresh for 30 s, so a task filed meanwhile shows up
const FRESH = 30000;
const cached = (q) => { const c = cache.get(q); return c && Date.now() - c.at < FRESH ? c : null; };
const listing = () => !!input.value.trim() || tab !== 'all';

// the brain: everything /api/brain lists, folded once for search; kept a minute between opens
let brain = /** @type {{things: Thing[], kinds: Record<string, number>, byHref: Map<string, number>, at: number} | null} */ (null);
let brainLoad = /** @type {Promise<void> | null} */ (null);
let brainFailed = false;
let asks = /** @type {string[] | null} */ (null);

function loadBrain() {
  if (brain && Date.now() - brain.at < 60000) return Promise.resolve();
  if (brainLoad !== null) return brainLoad;
  brainLoad = (async () => {
    try {
      const r = await fetch('/api/brain', { cache: 'no-store' });
      if (!r.ok) throw new Error(String(r.status));
      const d = await r.json();
      const seen = /** @type {Record<string, number>} */ ({});
      const things = d.items.map(([k, title, sub, href, project]) => {
        seen[k] = (seen[k] ?? -1) + 1;
        const j = seen[k], t = fold(title);
        return { k, title, sub, href, project, t, hay: `${t} ${fold(sub)} ${fold(pname(project))}`, dot: j % Math.min(DOTS, d.kinds[k] || 1) };
      });
      brain = { things, kinds: d.kinds, byHref: new Map(things.map((x, i) => [x.href, i])), at: Date.now() };
      brainFailed = false;
      sky.build();
    } catch {
      brainFailed = !brain;
    } finally {
      brainLoad = null;
    }
    if (dlg?.open) { draw(); sky.query(); }
  })();
  return brainLoad;
}

async function loadAsks() {
  if (asks) return;
  asks = ASK_STARTERS.slice(0, 3);
  try {  // his own saved Labs views first: the questions he asks most
    const r = await fetch('/api/labs/views', { cache: 'no-store' });
    const views = r.ok ? (await r.json()).views || [] : [];
    const mine = views.slice().sort((a, b) => (b.asks || 0) - (a.asks || 0)).map((v) => v.questions?.[0]).filter(Boolean);
    asks = [...new Set([...mine, ...ASK_STARTERS])].slice(0, 3);
  } catch { /* offline: the starters */ }
  if (dlg?.open && !listing()) draw();
}

// ------------------------------------------------------------ the box

function build() {
  input = /** @type {HTMLInputElement} */ (h('input', { type: 'search', class: 'cmdk-input', placeholder: 'Search your second brain… or ask it something',
    'aria-label': 'Search Beacon', role: 'combobox', 'aria-expanded': 'true', 'aria-controls': 'cmdk-list', 'aria-autocomplete': 'list',
    autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false', enterkeyhint: 'go' }));
  list = h('div', { class: 'cmdk-list', id: 'cmdk-list', role: 'listbox', 'aria-label': 'Results' });
  canvas = /** @type {HTMLCanvasElement} */ (h('canvas', { class: 'cmdk-sky', 'aria-hidden': 'true' }));
  el.hint = h('kbd', { class: 'cmdk-kbd', 'aria-hidden': 'true' });
  const close = h('button', { type: 'button', class: 'cmdk-close', onclick: () => dlg?.close() }, 'Cancel');
  el.lobes = h('div', { class: 'cmdk-lobes', role: 'toolbar', 'aria-label': 'Kinds' });
  el.res = h('div', { class: 'cmdk-res' }, list);
  el.pv = h('aside', { class: 'cmdk-pv', 'aria-label': 'Preview' });
  el.chips = h('div', { class: 'cmdk-chips' });
  el.total = h('span', { class: 'cmdk-total' });
  el.foot = h('div', { class: 'cmdk-foot' },
    h('span', { 'aria-hidden': 'true' }, h('kbd', {}, '↑'), h('kbd', {}, '↓'), 'move'), h('span', { 'aria-hidden': 'true' }, h('kbd', {}, '↵'), 'open'),
    h('span', { 'aria-hidden': 'true' }, h('kbd', {}, 'tab'), 'next kind'), h('span', { 'aria-hidden': 'true' }, h('kbd', {}, 'esc'), 'clear'), el.total);
  el.top = h('div', { class: 'cmdk-top' }, h('div', { class: 'cmdk-line' }, h('label', { class: 'cmdk-bar' }, icon(ICON.search), input, el.hint), close), el.lobes);
  el.stage = h('div', { class: 'cmdk-stage' }, canvas, el.top, el.res, el.pv, el.chips, el.foot);
  dlg = /** @type {HTMLDialogElement} */ (h('dialog', { class: 'cmdk', 'aria-label': 'Search' }, el.stage));
  dlg.addEventListener('click', (e) => { if (e.target === dlg) dlg?.close(); });  // a tap on the page behind (the header)
  // Keys typed here are the box's own: the page's shortcuts ("/" to its search, Esc to close its drawer) never see
  // them. ⌘K (Ctrl+K off the Mac) closes the box, as it opened it.
  dlg.addEventListener('keydown', (e) => {
    e.stopPropagation();
    if ((mac ? e.metaKey : e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); dlg?.close(); }
  });
  dlg.addEventListener('cancel', (e) => { if (listing()) { e.preventDefault(); clear(); } });  // Esc: clear first, then close
  dlg.addEventListener('close', () => {
    clearTimeout(timer); ctrl?.abort();
    sky.stop();
    const q = input.value.trim();
    if (q) window.hubUx?.log('search', { q: q.slice(0, 80), opened });
    document.documentElement.classList.remove('cmdk-open');
    if (back instanceof HTMLElement && back.isConnected) back.focus({ preventScroll: true });
  });
  input.addEventListener('input', () => { active = 0; picked = false; tab = 'all'; fresh = true; draw(); fetchSoon(); sky.query(); });
  input.addEventListener('keydown', onKey);
  list.addEventListener('pointermove', (e) => {
    const row = /** @type {HTMLElement} */ (e.target).closest('[role=option]');
    const i = row ? Number(/** @type {HTMLElement} */ (row).dataset.i) : -1;
    if (i >= 0 && i !== active) { picked = true; setActive(i, false); }
  });
  list.addEventListener('click', (e) => {
    const row = /** @type {HTMLElement} */ (e.target).closest('[role=option]');
    if (!row) return;
    e.preventDefault();
    go(items[Number(/** @type {HTMLElement} */ (row).dataset.i)], e.metaKey || e.ctrlKey);
  });
  canvas.addEventListener('pointermove', (e) => sky.hover(e));
  canvas.addEventListener('pointerleave', () => sky.hover(null));
  canvas.addEventListener('click', (e) => sky.click(e));
  new ResizeObserver(() => sky.wake()).observe(el.stage);
  document.body.append(dlg);
}

function clear() {
  input.value = ''; active = 0; picked = false; tab = 'all';
  draw(); sky.query();
  input.focus();
}

/** Tab: the next kind (with matches, when he searches); Shift+Tab the one before. Past the last kind (or Shift+Tab
 *  from all of them) it goes back to all and lets the key through, so focus can leave the box. @param {KeyboardEvent} e */
function nextKind(e) {
  const kinds = input.value.trim() ? shownKinds : KINDS.filter((k) => (brain?.kinds[k] || 0) > 0);
  if (!kinds.length || (tab === 'all' && e.shiftKey)) return;  // nothing to step through: the browser moves focus
  const tabs = ['all', ...kinds];
  const at = tabs.indexOf(tab) + (e.shiftKey ? -1 : 1);
  if (at >= tabs.length) { tab = 'all'; active = 0; picked = false; fresh = true; draw(); sky.query(); return; }  // back to all; focus moves on
  e.preventDefault();
  tab = tabs[Math.max(0, at)];
  active = 0; picked = false; fresh = true; draw(); sky.query();
}

/** @param {KeyboardEvent} e */
function onKey(e) {
  if (e.isComposing) return;
  const move = (d) => {
    e.preventDefault(); picked = true;
    if (items.length) setActive(active < 0 ? (d > 0 ? 0 : items.length - 1) : (active + d + items.length) % items.length, true);
  };
  const down = e.key === 'ArrowDown' || (e.ctrlKey && e.key === 'n'), up = e.key === 'ArrowUp' || (e.ctrlKey && e.key === 'p');
  if (down || up) move(down ? 1 : -1);
  else if (e.key === 'Escape') { e.preventDefault(); if (listing()) clear(); else dlg?.close(); }  // a search field would only clear itself
  else if (e.key === 'Enter') { e.preventDefault(); if (items[active]) go(items[active], e.metaKey || e.ctrlKey); }
  else if (e.key === 'Tab') nextKind(e);
}

function setActive(i, scroll) {
  const old = dlg?.querySelector('[role=option][aria-selected="true"]');
  if (old) old.setAttribute('aria-selected', 'false');
  active = i;
  const row = i >= 0 ? document.getElementById(`cmdk-${i}`) : null;
  if (row) {
    row.setAttribute('aria-selected', 'true');
    input.setAttribute('aria-activedescendant', row.id);
    if (scroll) row.scrollIntoView({ block: 'nearest' });
  } else input.removeAttribute('aria-activedescendant');
  preview();
  sky.highlight(row ? items[i] : null);
}

/** @param {Item} it @param {boolean} newTab */
function go(it, newTab) {
  if (!it) return;
  opened = true;
  if (it.run) { dlg?.close(); it.run(); return; }
  if (!it.href) return;
  remember(it);
  if (newTab || external(it.href)) { window.open(it.href, '_blank', 'noopener'); return; }
  dlg?.close();
  const url = new URL(it.href, location.href);
  if (url.pathname === location.pathname && url.search === location.search && url.hash === location.hash) return;
  location.href = url.href;
}

function fetchSoon() {
  clearTimeout(timer); ctrl?.abort();
  const q = input.value.trim();
  if (!q || cached(q)) return;
  timer = window.setTimeout(async () => {
    ctrl = new AbortController();
    try {
      const r = await fetch(`/api/find?q=${encodeURIComponent(q)}`, { signal: ctrl.signal, cache: 'no-store' });
      if (!r.ok) throw new Error(String(r.status));
      cache.set(q, { ...(await r.json()), at: Date.now() });
      failed = '';
    } catch (e) {
      if (/** @type {Error} */ (e).name === 'AbortError') return;
      failed = q;  // said once, not kept: the next keystroke asks again
    }
    if (input.value.trim() === q) { draw(); sky.query(); }
  }, 120);
}

// ------------------------------------------------------------ search

let shownKinds = /** @type {string[]} */ ([]);
let matched = /** @type {Map<number, number>} */ (new Map());  // brain index -> score, the stars to light
let counts = /** @type {Record<string, number>} */ ({});

/** @param {Record<string, Item[]>} byKind @param {string} k @param {Item} it */
const add = (byKind, k, it) => { if (!byKind[k]) byKind[k] = []; byKind[k].push(it); };
const thing = (x, i, sc) => ({ kind: x.k, title: x.title, sub: x.sub, href: x.href, project: x.project, b: i, score: sc });

/** The brain's things for these words, by kind; an empty box with a kind picked: that kind's newest. */
function brainHits(words, ask, raw) {
  /** @type {Record<string, Item[]>} */
  const byKind = {};
  if (!brain) return byKind;
  brain.things.forEach((x, i) => {
    const sc = words.length ? score(words, ask, x.t, x.hay) : !raw && x.k === tab && (byKind[tab]?.length || 0) < LONG ? 1 : 0;
    if (!sc) return;
    matched.set(i, sc);
    add(byKind, x.k, thing(x, i, sc));
  });
  return byKind;
}

/** The hub's own search adds tasks, decisions and notes that match deeper in their text. */
function deepHits(byKind, raw) {
  for (const g of (raw && cached(raw)?.groups) || []) {
    const have = new Set((byKind[g.kind] || []).map((x) => x.href));
    for (const x of g.hits.filter((y) => !have.has(y.href))) {
      const b = brain?.byHref.get(x.href);
      if (b !== undefined) matched.set(b, 1);
      add(byKind, g.kind, { kind: g.kind, title: shortTitle(x), sub: x.sub || x.status || '', href: x.href, project: x.project, b, score: 0.5 });
    }
  }
}

/** Pages and actions whose names match: the old ⌘K jumps, first. @returns {[string, Item[]][]} */
function jumps(q) {
  const best = (xs) => xs.map((x) => [rank(q, x.title, x.words), x]).filter(([r]) => r > 0)
    .sort((a, b) => Number(b[0]) - Number(a[0])).map(([, x]) => /** @type {Item} */ (x));
  const pg = best(pages()).slice(0, 5), ac = best(actions());
  return /** @type {[string, Item[]][]} */ ([['page', pg], ['action', ac]]).filter(([, xs]) => xs.length);
}

/** Everything that matches the box, as [group, items] in the order shown. An empty box with a kind picked lists
 *  that kind's newest things. @returns {[string, Item[]][]} */
function results(raw) {
  const ask = /\?\s*$/.test(raw);
  const q = fold(raw.replace(/\?+\s*$/, '')).trim();
  const words = q.split(/\s+/).filter((w) => w && !(ask && (STOP.has(w) || w.length < 3)));
  matched = new Map(); counts = {};
  /** @type {[string, Item[]][]} */
  const groups = ask ? [['ask', [{ kind: 'ask', title: raw, sub: 'Labs answers from your live data, with a chart', href: `/labs?q=${encodeURIComponent(raw)}` }]]]
    : [];
  if (q) groups.push(...jumps(q));
  const byKind = brainHits(words, ask, raw);
  deepHits(byKind, raw);
  shownKinds = KINDS.filter((k) => byKind[k]?.length);
  for (const k of shownKinds) {
    byKind[k].sort((a, b) => (b.score || 0) - (a.score || 0));
    counts[k] = raw ? byKind[k].length : brain?.kinds[k] || 0;
  }
  if (tab !== 'all' && raw && !byKind[tab]) tab = 'all';
  if (tab !== 'all') return byKind[tab] ? [/** @type {[string, Item[]]} */ ([tab, byKind[tab].slice(0, LONG)])] : [];
  const order = shownKinds.slice().sort((a, b) => (byKind[b][0].score || 0) - (byKind[a][0].score || 0));
  for (const k of order) groups.push([k, byKind[k].slice(0, PER_GROUP)]);
  if (q) groups.push(['more', deeper(raw)]);
  return groups;
}

/** Bold the matched part of a title (the first word that matches, accents ignored). */
function marked(text, raw) {
  const words = fold(raw.replace(/\?+\s*$/, '')).split(/\s+/).filter((w) => w.length > 1 && !STOP.has(w));
  const t = fold(text);
  for (const w of words) {
    const i = t.indexOf(w);
    if (i >= 0) return [text.slice(0, i), h('mark', {}, text.slice(i, i + w.length)), text.slice(i + w.length)];
  }
  return [text];
}

function rowIcon(/** @type {Item} */ it) {
  if (it.kind === 'page') return GROUPS.find((x) => x.key === it.group)?.icon || ICON.page;
  if (it.kind === 'more') return ICON[it.ico || ''] || ICON.search;
  if (it.kind === 'action') return ICON.pen;
  return ICON[it.kind] || ICON.search;
}

const proj = (p) => h('span', { class: 'cmdk-proj', style: `--pc:${projectColor(p)}` }, pname(p));

function row(/** @type {Item} */ it, i, raw) {
  return h('a', { class: `cmdk-item k-${it.kind}`, id: `cmdk-${i}`, role: 'option', 'aria-selected': String(i === active), 'data-i': i,
    href: it.href || '#', tabindex: '-1', style: `--i:${Math.min(i, 14)}` },
  h('span', { class: 'cmdk-ic' }, icon(rowIcon(it))),
  h('span', { class: 'cmdk-txt' }, h('span', { class: 'cmdk-title' }, ...(it.kind === 'more' || it.kind === 'ask' ? [it.title] : marked(it.title, raw))),
    it.sub ? h('span', { class: 'cmdk-sub' }, STATUS[it.sub] || it.sub) : null),
  it.project ? h('span', { class: 'cmdk-meta' }, proj(it.project)) : null,
  h('span', { class: 'cmdk-ret', 'aria-hidden': 'true' }, '↵'));
}

function lobes() {
  const hasQ = !!input.value.trim();
  const kinds = KINDS.filter((k) => (brain?.kinds[k] || 0) > 0);
  el.lobes.replaceChildren(...kinds.map((k) => {
    const n = hasQ ? counts[k] || 0 : brain?.kinds[k] || 0;
    return h('button', { type: 'button', class: `cmdk-lobe k-${k}${tab === k ? ' on' : ''}${hasQ && !n ? ' off' : ''}`, 'aria-pressed': String(tab === k),
      onclick: () => { tab = tab === k ? 'all' : k; active = 0; picked = false; fresh = true; draw(); sky.query(); input.focus(); } },
    h('i', {}), KIND[k][0], h('b', {}, num(n)));
  }));
  if (!kinds.length && brainFailed) el.lobes.replaceChildren(h('span', { class: 'cmdk-wait' }, 'The brain didn’t load; pages and search still work.'));
}

/** The empty box's suggestions, in the arrow/Enter order: recent things, the pages that live only here (and
 *  feedback on this page), questions to ask. @returns {[string, Item[]][]} */
function suggestions() {
  const rec = recents().slice(0, 4).map((r) => ({ ...r, b: brain?.byHref.get(r.href || '') }));
  /** @type {Item[]} */
  const jump = PAGES.filter((p) => p.hidden).map((p) => ({ kind: 'page', title: p.label, href: p.href, group: p.group, sub: 'Page' }));
  const fb = actions().map((a) => ({ ...a, title: 'Feedback' }));
  const ask = (asks || ASK_STARTERS.slice(0, 3)).map((q) => ({ kind: 'ask', title: q, href: `/labs?q=${encodeURIComponent(q)}` }));
  return [['Recent', rec], ['Go to', [...jump, ...fb]], ['Ask', ask]];
}

/** The empty box: the suggestions as chips that ↑↓ highlight and ↵ opens, like the rows of a search. */
function drawChips(/** @type {[string, Item[]][]} */ groups) {
  let i = 0;
  const chip = (/** @type {Item} */ it) => {
    const n = i++;
    return h('button', { type: 'button', class: `cmdk-chip k-${it.kind}`, id: `cmdk-${n}`, role: 'option', 'aria-selected': String(n === active),
      tabindex: '-1', onclick: () => go(it, false) }, icon(it.kind === 'ask' ? ICON.ask : rowIcon(it)), h('span', {}, it.title));
  };
  el.chips.replaceChildren(...groups.filter(([, xs]) => xs.length).map(([label, xs]) =>
    h('div', { class: 'cmdk-crow', role: 'group', 'aria-label': label }, h('span', { class: 'cmdk-clab', 'aria-hidden': 'true' }, label), ...xs.map(chip))));
}

function draw() {
  const raw = input.value.trim();
  dlg?.classList.toggle('listing', listing());
  el.hint.textContent = raw ? 'esc' : mac ? '⌘K' : 'Ctrl K';
  const groups = listing() ? results(raw) : suggestions();
  if (!listing()) { matched = new Map(); counts = {}; shownKinds = []; }
  lobes();
  el.total.textContent = brain ? `${num(brain.things.length)} things in your second brain` : '';
  const key = (/** @type {Item | undefined} */ x) => x && `${x.kind}|${x.href || x.title}`;
  const was = picked ? key(items[active]) : null;
  items = groups.flatMap(([, xs]) => xs);
  const same = was ? items.findIndex((x) => key(x) === was) : -1;  // results landing above keep his pick where it is
  // an empty box highlights nothing until he moves: ⌘K then ↓↵ reopens the last thing
  active = same >= 0 ? same : picked ? Math.min(active, items.length - 1) : listing() ? 0 : -1;
  if (!listing()) {
    drawChips(groups);
    list.replaceChildren();
    setActive(active, false);
    return;
  }
  let i = 0;
  const kids = groups.map(([k, xs]) => h('div', { class: `cmdk-group k-${k}`, role: 'group', 'aria-label': KIND[k][0] },
    h('div', { class: 'cmdk-head', 'aria-hidden': 'true' }, h('i', {}), KIND[k][0],
      KINDS.includes(k) ? h('b', {}, num(counts[k] || xs.length)) : null),
    ...xs.map((x) => row(x, i++, raw))));
  if (raw) note(kids, raw);
  list.classList.toggle('anim', fresh);
  fresh = false;
  list.replaceChildren(...kids);
  if (list.classList.contains('anim')) list.scrollTop = 0;
  setActive(active, false);
}

/** Where the hub's answer stands, as one line: searching (above the deeper searches), failed, or nothing at all. */
function note(kids, raw) {
  const found = cached(raw);
  const line = (...k) => h('div', { class: 'cmdk-note', role: 'status' }, ...k);
  if (!found && failed !== raw) kids.splice(kids.length - 1, 0, line(h('span', { class: 'cmdk-spin', 'aria-hidden': 'true' }), 'Searching deeper…'));
  else if (!found) kids.splice(kids.length - 1, 0, line('The hub didn’t answer; pages still work.'));
  else if (items.every((x) => x.kind === 'more')) kids.unshift(line(`Nothing matches “${raw}”. End with ? to ask Beacon instead.`));
}

function preview() {
  const it = items[active];
  el.pv.hidden = !it;
  if (!it) { el.pv.replaceChildren(); return; }
  const k = KIND[it.kind] || KIND.page;
  const away = external(it.href);
  el.pv.className = `cmdk-pv k-${it.kind}`;
  el.pv.replaceChildren(
    h('div', { class: 'pv-kind' }, h('span', { class: 'cmdk-ic' }, icon(rowIcon(it))), h('span', {}, it.kind === 'more' ? 'Search' : k[1]),
      it.project ? proj(it.project) : null),
    h('h3', {}, it.title),
    it.sub ? h('p', { class: 'pv-sub' }, STATUS[it.sub] || it.sub) : null,
    h('div', { class: 'pv-act' },
      h('button', { type: 'button', class: 'btn primary', onclick: () => go(it, false) }, away ? `${k[3]} ↗` : k[3]),
      it.href && !away ? h('button', { type: 'button', class: 'btn', onclick: () => go(it, true) }, 'New tab') : null,
      h('span', { class: 'pv-keys', 'aria-hidden': 'true' }, h('kbd', {}, '↵'), 'open')));
}

// ------------------------------------------------------------ the sky: the constellation on a canvas

/** @typedef {{k: string, ox: number, oy: number, ph: number, sp: number, d: number, a: number, s: number, pull: number, x: number, y: number, ap: number}} Star */
const sky = (() => {
  let stars = /** @type {Record<string, Star[]>} */ ({});
  let links = /** @type {[Star, Star, number][]} */ ([]);
  let onStar = /** @type {Map<Star, number[]>} */ (new Map());  // the things each star stands for, newest first
  let lit = /** @type {Set<Star>} */ (new Set());
  let hot = /** @type {{star: Star, text: string} | null} */ (null);
  let hover = /** @type {{star: Star, b: number} | null} */ (null);
  let tops = /** @type {{star: Star, text: string}[]} */ ([]);
  let raf = 0, t0 = 0, cx = 0, cy = 0, placed = false, lastQ = '';
  let ripples = /** @type {{t: number, big: boolean}[]} */ ([]);
  let beams = /** @type {{star: Star, t: number}[]} */ ([]);
  let pulses = /** @type {{l: [Star, Star, number], t: number}[]} */ ([]);
  let col = /** @type {Record<string, string>} */ ({});
  let font = 'Inter, sans-serif';
  // one frame's shared values: the canvas, the room, the oval's size, the clock, what is lit
  let x = /** @type {CanvasRenderingContext2D} */ (/** @type {unknown} */ (null));
  let R = { left: 0, right: 0, top: 0, bottom: 0 };
  let S = 0, now = 0, el0 = 0, calm = false;
  let q = /** @type {Set<Star> | null} */ (null);
  let at = /** @type {Record<string, {x: number, y: number}>} */ ({});

  const ease = (v) => 1 - (1 - Math.max(0, Math.min(1, v))) ** 3;
  const step = (from, to, k) => calm ? to : from + (to - from) * k;
  const each = (f) => { for (const k of KINDS) for (const n of stars[k] || []) f(n); };

  function colours() {
    const cs = getComputedStyle(document.documentElement);
    const v = (n) => cs.getPropertyValue(n).trim();
    col = { core: v('--accent'), white: v('--text'), faint: v('--faint'), panel: v('--overlay'), muted: v('--muted') };
    for (const k of KINDS) col[k] = v(KIND[k][2]);
    font = v('--sans') || font;
  }

  /** A token colour at some opacity, for canvas gradients (the tokens are hex). */
  function alpha(c, a) {
    const m = /^#([0-9a-f]{6})$/i.exec(c);
    if (!m) return c;
    const n = Number.parseInt(m[1], 16);
    return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`;
  }

  function lobe(k) {
    const n = Math.min(DOTS, brain?.kinds[k] || 0);
    return { a: -Math.PI / 2 + (KINDS.indexOf(k) / KINDS.length) * Math.PI * 2 + 0.2, r: 0.05 + 0.011 * Math.sqrt(n || 1) };
  }

  /** Each kind's stars in a seeded cloud (the same sky every time), each held to its two nearest neighbours. */
  function cluster(k, rnd) {
    const g = () => { let u = 0; while (!u) u = rnd(); return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * rnd()); };
    const n = Math.min(DOTS, brain?.kinds[k] || 0), L = lobe(k);
    stars[k] = Array.from({ length: n }, () => {
      const rr = Math.min(0.95, Math.abs(g()) * 0.45 + 0.12), aa = rnd() * Math.PI * 2;
      return { k, ox: Math.cos(aa) * rr * L.r, oy: Math.sin(aa) * rr * L.r, ph: rnd() * 6.28, sp: 0.5 + rnd(), d: rnd(), a: 0, s: 1, pull: 0, x: 0, y: 0, ap: 0 };
    });
    for (const a of stars[k]) {
      const near = stars[k].filter((b) => b !== a).map((b) => /** @type {[Star, number]} */ ([b, (b.ox - a.ox) ** 2 + (b.oy - a.oy) ** 2]))
        .sort((p, r) => p[1] - r[1]).slice(0, 2);
      for (const [b] of near) if (!links.some(([s1, s2]) => s1 === b && s2 === a)) links.push([a, b, 0]);
    }
  }

  function build() {
    if (!brain) return;
    let sd = 11;
    const rnd = () => { sd = (sd * 16807) % 2147483647; return sd / 2147483647; };
    stars = {}; links = []; onStar = new Map();
    for (const k of KINDS) cluster(k, rnd);
    // across kinds: one project's things hold hands (its tasks, decisions, leads, research)
    const byP = /** @type {Record<string, Set<Star>>} */ ({});
    brain.things.forEach((t, i) => {
      const st = stars[t.k]?.[t.dot];
      if (!st) return;
      onStar.set(st, [...(onStar.get(st) || []), i]);
      if (!t.project) return;
      if (!byP[t.project]) byP[t.project] = new Set();
      byP[t.project].add(st);
    });
    for (const set of Object.values(byP)) {
      const ns = [...set].filter((n, i, all) => i === 0 || n.k !== all[i - 1].k).slice(0, 7);
      for (let i = 0; i + 1 < ns.length; i++) links.push([ns[i], ns[i + 1], 1]);
    }
    placed = false;
  }

  /** The oval's size for a room: the clusters reach 0.36 + 0.16 of it sideways and 0.24 + 0.16 up and down (turned
   *  upright on a tall phone), with room for their names. */
  const fit = (w, h, tall) => tall ? Math.min((w - 70) / 0.8, (h - 50) / 1.04) : Math.min((w - 110) / 1.04, (h - 40) / 0.8);

  /** The free part of the box the sky may use: under the kinds, above the chips, beside the result panels. The
   *  preview sits low on the right: the sky goes beside it or above it, whichever leaves it bigger. */
  function room(W, H) {
    const box = el.stage.getBoundingClientRect();
    const r = (e) => { const b = e.getBoundingClientRect(); return { l: b.left - box.left, r: b.right - box.left, t: b.top - box.top, b: b.bottom - box.top }; };
    const top = r(el.lobes).b + 12;
    let bottom = el.foot.offsetParent ? r(el.foot).t - 8 : H - 12, left = 12, right = W - 12;
    if (!listing() && el.chips.offsetParent) bottom = r(el.chips).t - 12;
    if (listing() && W > 760) left = r(el.res).r + 16;
    if (listing() && W > 760 && !el.pv.hidden && el.pv.offsetParent) {
      const pv = r(el.pv);
      if (fit(pv.l - 16 - left, bottom - top, false) >= fit(right - left, pv.t - 16 - top, false)) right = pv.l - 16;
      else bottom = pv.t - 16;
    }
    return { left, right: Math.max(left + 160, right), top, bottom: Math.max(top + 120, bottom) };
  }

  /** A star's strength, size and lean towards the core: bright, big and close when it matches, dim when not. */
  function settle(n, on) {
    const [a, sz, pull] = !q ? [0.78, 1, 0] : on ? [1, 1.9, 0.26] : [0.08, 0.8, 0];
    n.a = step(n.a, a, 0.12); n.s = step(n.s, sz, 0.14); n.pull = step(n.pull, pull, 0.07);
  }

  /** A star's place: out from the core as it appears, wandering a little round its spot. */
  function drift(n, appear) {
    const L = at[n.k], w = calm ? 0 : 3;
    const tx = L.x + n.ox * S + Math.sin(now * 0.0005 * n.sp + n.ph) * w, ty = L.y + n.oy * S + Math.cos(now * 0.0004 * n.sp + n.ph) * w;
    n.x = cx + (tx + (cx - tx) * n.pull - cx) * appear; n.y = cy + (ty + (cy - ty) * n.pull - cy) * appear; n.ap = appear;
  }

  /** Where every star is this frame: flying out from the core, drifting, and leaning in when it matches. */
  function place() {
    const aw = R.right - R.left, ah = R.bottom - R.top, tall = ah > aw * 1.2;
    S = Math.max(100, fit(aw, ah, tall));
    const ox = tall ? 0.24 : 0.36, oy = tall ? 0.36 : 0.24, tcx = R.left + aw / 2, tcy = R.top + ah / 2;
    if (!placed || calm) { cx = tcx; cy = tcy; placed = true; }
    cx += (tcx - cx) * 0.08; cy += (tcy - cy) * 0.08;
    at = {};
    for (const k of KINDS) { const L = lobe(k); at[k] = { x: cx + Math.cos(L.a) * S * ox, y: cy + Math.sin(L.a) * S * oy }; }
    let settling = Math.abs(tcx - cx) > 0.5 || Math.abs(tcy - cy) > 0.5;
    each((n) => {
      const appear = ease((el0 - 150 - n.d * 650) / 1100);
      settle(n, !q || q.has(n));
      drift(n, appear);
      if (appear < 1) settling = true;
    });
    return settling;
  }

  /** The core: a glow that breathes round a white heart, and a trunk out to each cluster. */
  function core() {
    const pulse = calm ? 1 : 1 + Math.sin(now * 0.002) * 0.08;
    const gr = x.createRadialGradient(cx, cy, 0, cx, cy, 90 * pulse);
    gr.addColorStop(0, alpha(col.core, 0.5)); gr.addColorStop(0.35, alpha(col.core, 0.12)); gr.addColorStop(1, alpha(col.core, 0));
    x.globalAlpha = 1; x.fillStyle = gr; x.beginPath(); x.arc(cx, cy, 90 * pulse, 0, 7); x.fill();
    x.fillStyle = col.white; x.beginPath(); x.arc(cx, cy, 3.5, 0, 7); x.fill();
    x.lineWidth = 1;
    const ap = ease((el0 - 100) / 900);
    for (const k of KINDS.filter((kk) => stars[kk]?.length)) {
      const L = at[k];
      x.strokeStyle = col[k]; x.globalAlpha = (q ? 0.08 : 0.16) * ap;
      x.beginPath(); x.moveTo(cx, cy);
      x.quadraticCurveTo((cx + L.x) / 2 + (L.y - cy) * 0.15, (cy + L.y) / 2 - (L.x - cx) * 0.15, cx + (L.x - cx) * ap, cy + (L.y - cy) * ap);
      x.stroke();
    }
  }

  // links and stars go out in batches, one path per colour and strength: hundreds of marks cost one call each
  const batch = /** @type {Map<string, Path2D>} */ (new Map());
  function into(style, al) {
    const key = `${style}|${Math.round(al * 50) / 50}`;
    if (!batch.has(key)) batch.set(key, new Path2D());
    return /** @type {Path2D} */ (batch.get(key));
  }
  function flush(fill) {
    for (const [key, p] of batch) {
      const [style, al] = key.split('|');
      x.globalAlpha = Number(al);
      if (fill) { x.fillStyle = style; x.fill(p); } else { x.strokeStyle = style; x.stroke(p); }
    }
    batch.clear();
  }

  /** A link's strength: bright between two matches, faint beside them, softer across kinds. */
  function strength(on, cross) {
    if (on) return 0.55;
    if (q) return 0.04;
    return cross ? 0.1 : 0.16;
  }

  function linkLines() {
    for (const [a, b, cross] of links) {
      const on = !!(q?.has(a) && q.has(b));
      const al = Math.min(a.ap, b.ap) * strength(on, cross);
      if (al < 0.01) continue;
      const p = into(on ? col.white : col[a.k], al);
      p.moveTo(a.x, a.y); p.lineTo(b.x, b.y);
    }
    flush(false);
  }

  function starDots() {
    each((n) => {
      if (n.ap <= 0) return;
      const r = 2.2 * n.s;
      if (q?.has(n) && n.a > 0.5) {  // a lit star glows
        x.globalAlpha = 0.35 * n.a;
        const g2 = x.createRadialGradient(n.x, n.y, 0, n.x, n.y, r * 5);
        g2.addColorStop(0, col[n.k]); g2.addColorStop(1, alpha(col[n.k], 0));
        x.fillStyle = g2; x.beginPath(); x.arc(n.x, n.y, r * 5, 0, 7); x.fill();
      }
      const p = into(col[n.k], n.a * n.ap);
      p.moveTo(n.x + r, n.y); p.arc(n.x, n.y, r, 0, 7);
    });
    flush(true);
  }

  /** Sparks along the links, beams from the core to new matches, ripples when he opens or types. */
  function motion() {
    if (el0 > 1200 && links.length && pulses.length < (q ? 4 : 14) && Math.random() < 0.3) pulses.push({ l: links[Math.floor(Math.random() * links.length)], t: now });
    pulses = pulses.filter((p) => {
      const v = (now - p.t) / 900, [a, b] = p.l;
      if (v > 1) return false;
      x.globalAlpha = Math.sin(v * Math.PI) * (q ? 0.4 : 0.9); x.fillStyle = col[a.k];
      x.beginPath(); x.arc(a.x + (b.x - a.x) * v, a.y + (b.y - a.y) * v, 2, 0, 7); x.fill();
      return true;
    });
    beams = beams.filter((bm) => {
      const v = (now - bm.t) / 700, e = ease(v), n = bm.star;
      if (v < 0 || v > 1.4) return v < 0;
      x.globalAlpha = (1 - Math.max(0, v - 0.4)) * 0.7; x.strokeStyle = col[n.k]; x.lineWidth = 1.5;
      x.beginPath(); x.moveTo(cx, cy); x.lineTo(cx + (n.x - cx) * e, cy + (n.y - cy) * e); x.stroke(); x.lineWidth = 1;
      return true;
    });
    ripples = ripples.filter((r) => {
      const v = (now - r.t) / (r.big ? 1400 : 900), e = ease(v);
      if (v > 1) return false;
      x.globalAlpha = (1 - v) * 0.5; x.strokeStyle = col.core; x.lineWidth = 2 * (1 - v) + 0.5;
      x.beginPath(); x.ellipse(cx, cy, e * S * (r.big ? 0.5 : 0.3), e * S * (r.big ? 0.34 : 0.2), 0, 0, 7); x.stroke(); x.lineWidth = 1;
      return true;
    });
  }

  /** The kinds' names just outside their clusters (with their match counts while he searches), and the caption. */
  function names() {
    x.font = `600 12px ${font}`; x.textAlign = 'center';
    x.globalAlpha = ease((el0 - 700) / 600) * 0.92;
    for (const k of KINDS.filter((kk) => stars[kk]?.length && (!q || counts[kk]))) {
      const L = lobe(k), P = at[k], sn = Math.sin(L.a);
      x.fillStyle = col[k];
      x.fillText(KIND[k][0] + (q ? ` · ${num(counts[k] || 0)}` : ''),
        P.x + Math.cos(L.a) * L.r * S * 1.12, P.y + sn * L.r * S * 1.08 + (sn > 0.3 ? 12 : sn < -0.3 ? -4 : 4));
    }
    if (q) return;
    x.globalAlpha = ease((el0 - 900) / 700) * 0.8; x.fillStyle = col.faint;
    x.fillText(brain ? `${num(brain.things.length)} things, linked` : brainFailed ? '' : 'Reading your second brain…', cx, cy + 30);
  }

  /** A tag's box, or null when it would leave the room or touch a tag already drawn. */
  function spot(n, w, boxes) {
    const bx = n.x + 10 + w > R.right ? n.x - 10 - w : n.x + 10, by = n.y - 11;
    const inside = bx >= R.left - 8 && bx + w <= R.right + 8 && by >= R.top - 8 && by + 22 <= R.bottom + 8;
    const clear = !boxes.some((o) => bx < o[0] + o[2] && o[0] < bx + w && by < o[1] + 26 && o[1] < by + 26);
    return inside && clear ? [bx, by, w] : null;
  }

  /** One name tag at a star, the highlighted one outlined and ringed. */
  function tag(tg, boxes) {
    const n = tg.star;
    if (n.ap < 0.6) return;
    const txt = tg.text.length > 34 ? `${tg.text.slice(0, 33)}…` : tg.text;
    const box = spot(n, x.measureText(txt).width + 16, boxes);
    if (!box) return;
    boxes.push(box);
    const [bx, by, w] = box;
    x.globalAlpha = tg.hi ? 1 : 0.85; x.fillStyle = alpha(col.panel, tg.hi ? 0.96 : 0.8); x.strokeStyle = col[n.k];
    x.beginPath(); x.roundRect(bx, by, w, 22, 8); x.fill();
    x.fillStyle = tg.hi ? col.white : col.muted; x.fillText(txt, bx + 8, by + 15);
    if (!tg.hi) return;
    x.stroke();
    x.globalAlpha = calm ? 0.9 : 0.8 + Math.sin(now * 0.008) * 0.2; x.lineWidth = 2;
    x.beginPath(); x.arc(n.x, n.y, calm ? 9 : 9 + Math.sin(now * 0.006) * 2, 0, 7); x.stroke(); x.lineWidth = 1;
  }

  /** Name tags on the star under the pointer, the highlighted row's and the best few matches. */
  function tags() {
    x.font = `500 12px ${font}`; x.textAlign = 'left';
    const boxes = /** @type {number[][]} */ ([]);
    const list = [...(hover ? [{ star: hover.star, text: brain?.things[hover.b]?.title || '', hi: true }] : []),
      ...(hot ? [{ ...hot, hi: true }] : []), ...(q ? tops.map((tp) => ({ ...tp, hi: false })) : [])];
    for (const tg of list) tag(tg, boxes);
  }

  function frame(t) {
    raf = 0;
    if (!dlg?.open) return;
    const W = canvas.clientWidth, H = canvas.clientHeight, dpr = window.devicePixelRatio || 1;
    if (!W || !H) return;
    if (canvas.width !== Math.round(W * dpr) || canvas.height !== Math.round(H * dpr)) { canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr); }
    x = /** @type {CanvasRenderingContext2D} */ (canvas.getContext('2d'));
    x.setTransform(dpr, 0, 0, dpr, 0, 0); x.clearRect(0, 0, W, H);
    calm = still(); now = t; el0 = calm ? 1e9 : t - t0; q = listing() ? lit : null;
    R = room(W, H);
    const settling = place();
    core();
    linkLines();
    starDots();
    if (!calm) motion();
    names();
    tags();
    x.globalAlpha = 1;
    if (!calm || settling) raf = requestAnimationFrame(frame);
  }

  function wake() { if (!raf && dlg?.open) raf = requestAnimationFrame(frame); }

  /** The star under the pointer, and the thing it names: the best match while he searches, else the newest. */
  function hoverAt(e) {
    const was = hover;
    hover = null;
    if (e && brain) {
      const b = canvas.getBoundingClientRect(), px = e.clientX - b.left, py = e.clientY - b.top;
      let best = 100, star = /** @type {Star | null} */ (null);
      each((n) => {
        const d = (n.x - px) ** 2 + (n.y - py) ** 2;
        if (n.a >= 0.3 && n.ap >= 0.9 && d < best) { best = d; star = n; }
      });
      const on = star ? onStar.get(star) || [] : [];
      const pick = on.find((i) => matched.has(i)) ?? on[0];
      if (star && pick !== undefined) hover = { star, b: pick };
    }
    canvas.style.cursor = hover ? 'pointer' : '';
    if (was?.star !== hover?.star) wake();
  }

  /** The stars to light for the matches, and tags for the best six things in the list. */
  function light() {
    lit = new Set();
    tops = [];
    if (!brain) return;
    const starOf = (b) => { const t = brain?.things[b]; return t ? stars[t.k]?.[t.dot] : undefined; };
    for (const b of matched.keys()) { const st = starOf(b); if (st) lit.add(st); }
    const seen = new Set();
    for (const it of items.filter((i) => i.b !== undefined)) {
      const st = starOf(it.b);
      if (!st || seen.has(st) || tops.length >= 6) continue;
      seen.add(st); tops.push({ star: st, text: brain.things[/** @type {number} */ (it.b)].title });
    }
  }

  return {
    build,
    wake,
    hover: hoverAt,
    start() { colours(); t0 = performance.now(); placed = false; ripples = [{ t: t0, big: true }]; beams = []; pulses = []; lastQ = ''; hot = null; hover = null; tops = []; wake(); },
    stop() { if (raf) cancelAnimationFrame(raf); raf = 0; },
    /** The box changed: light what matches, beam to it, tag the best few. */
    query() {
      light();
      const key = `${input.value.trim()}|${tab}`;
      if (key !== lastQ && listing()) {
        const t = performance.now();
        ripples.push({ t, big: false });
        beams = [...lit].slice(0, 24).map((star, j) => ({ star, t: t + j * 30 }));
      }
      lastQ = key;
      wake();
    },
    /** The highlighted row's star: ringed and named. */
    highlight(/** @type {Item | null} */ it) {
      const t = brain && it?.b !== undefined ? brain.things[it.b] : null, st = t ? stars[t.k]?.[t.dot] : null;
      hot = t && st ? { star: st, text: t.title } : null;
      wake();
    },
    click(/** @type {MouseEvent} */ e) {
      hoverAt(e);
      if (!hover || !brain) return;
      const t = brain.things[hover.b];
      go({ kind: t.k, title: t.title, href: t.href, project: t.project }, e.metaKey || e.ctrlKey);
    },
  };
})();

/** Open the box (hub.js calls it); with it already open, ⌘K closes it, like everywhere else. */
export function toggle() {
  if (!dlg) build();
  const d = /** @type {HTMLDialogElement} */ (dlg);
  if (d.open) { d.close(); return; }
  back = document.activeElement;
  const top = document.querySelector('.top')?.getBoundingClientRect().bottom || 0;
  d.style.setProperty('--cmdk-top', `${Math.max(0, Math.round(top))}px`);
  input.value = '';
  input.placeholder = matchMedia('(max-width: 760px)').matches ? 'Search or ask anything' : 'Search your second brain… or ask it something';
  active = 0; tab = 'all'; picked = false; opened = false;
  void loadBrain();
  void loadAsks();
  draw();
  document.documentElement.classList.add('cmdk-open');
  d.showModal();
  input.focus();
  sky.start();
  sky.query();
}
